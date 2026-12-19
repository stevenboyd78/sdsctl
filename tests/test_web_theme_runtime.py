from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import sds200.web_theme_runtime as web_runtime
from sds200.theme_lifecycle import ThemeLifecycleError
from sds200.web_dashboard import create_web_dashboard_app
from sds200.web_theme_runtime import (
    build_web_theme_runtime,
    read_web_theme_stylesheet,
)
from sds200.web_themes import BUILT_IN_WEB_THEME_IDS, WebThemeError


class ForbiddenDaemonClient:
    def __enter__(self) -> ForbiddenDaemonClient:
        raise AssertionError("theme assets must not connect to the daemon")

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: object,
    ) -> None:
        del exception_type, exception, traceback


def _write_web_theme(
    root: Path,
    *,
    identifier: str = "solarized",
    label: str = "Solarized",
    order: int = 15,
    css: str | None = None,
) -> Path:
    package = root / "web" / identifier
    package.mkdir(parents=True)
    manifest = {
        "schema_version": 1,
        "interface": "web",
        "id": identifier,
        "label": label,
        "order": order,
        "stylesheet": "theme.css",
        "color_scheme": "dark",
        "theme_colors": {"light": "#002b36", "dark": "#002b36"},
    }
    (package / "manifest.json").write_text(
        json.dumps(manifest),
        encoding="utf-8",
    )
    (package / "theme.css").write_text(
        css or f':root[data-theme="{identifier}"] {{ --surface: #002b36; }}\n',
        encoding="utf-8",
    )
    return package


def _app(root: Path) -> FastAPI:
    return create_web_dashboard_app(
        ForbiddenDaemonClient,
        managed_theme_root=root,
    )


def test_runtime_defaults_to_exact_built_in_registry() -> None:
    runtime = build_web_theme_runtime()

    assert runtime.registry.identifiers == BUILT_IN_WEB_THEME_IDS
    assert runtime.managed_identifiers == ()
    assert runtime.ignored_managed_entries == 0
    assert all(asset.origin == "built-in" for asset in runtime.assets)


def test_runtime_rejects_implicit_or_relative_managed_roots() -> None:
    with pytest.raises(TypeError, match="pathlib.Path"):
        build_web_theme_runtime("/tmp/themes")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="must be absolute"):
        build_web_theme_runtime(Path("themes"))


def test_absent_managed_root_is_an_ordinary_built_in_startup(tmp_path: Path) -> None:
    runtime = build_web_theme_runtime(tmp_path / "missing")

    assert runtime.registry.identifiers[0] == "system"
    assert runtime.managed_identifiers == ()
    assert runtime.ignored_managed_entries == 0
    assert not (tmp_path / "missing").exists()


def test_runtime_merges_valid_web_theme_in_manifest_order(tmp_path: Path) -> None:
    package = _write_web_theme(tmp_path)

    runtime = build_web_theme_runtime(tmp_path)

    assert runtime.registry.identifiers == (
        "system",
        "lcars",
        "solarized",
        *BUILT_IN_WEB_THEME_IDS[2:],
    )
    assert runtime.managed_identifiers == ("solarized",)
    asset = runtime.require_asset("solarized")
    assert asset.origin == "managed"
    assert asset.managed_root == tmp_path
    assert read_web_theme_stylesheet(asset) == (package / "theme.css").read_bytes()


def test_runtime_rejects_exact_ninth_entry_after_discovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = _write_web_theme(tmp_path)
    real_validate = web_runtime.validate_theme_package
    real_bounded_names = web_runtime._bounded_package_names
    state = {"mutated": False, "bounded": False}

    def mutate_after_validation(source: Path):
        validated = real_validate(source)
        if source == package and not state["mutated"]:
            for index in range(7):
                (package / f"late-{index}.txt").write_text("late", encoding="utf-8")
            state["mutated"] = True
        return validated

    def observe_bounded_names(descriptor: int) -> tuple[str, ...]:
        state["bounded"] = True
        return real_bounded_names(descriptor)

    monkeypatch.setattr(web_runtime, "validate_theme_package", mutate_after_validation)
    monkeypatch.setattr(web_runtime, "_bounded_package_names", observe_bounded_names)

    runtime = build_web_theme_runtime(tmp_path)

    assert state == {"mutated": True, "bounded": True}
    assert runtime.managed_identifiers == ()
    assert runtime.ignored_managed_entries == 1


def test_runtime_translates_bounded_enumeration_failure_to_web_theme_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_web_theme(tmp_path)
    asset = build_web_theme_runtime(tmp_path).require_asset("solarized")

    def fail_bounded_enumeration(_descriptor: int) -> tuple[str, ...]:
        raise ThemeLifecycleError("injected bounded enumeration failure")

    monkeypatch.setattr(
        web_runtime,
        "_bounded_package_names",
        fail_bounded_enumeration,
    )

    with pytest.raises(WebThemeError):
        read_web_theme_stylesheet(asset)


def test_managed_route_returns_404_for_bounded_enumeration_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_web_theme(tmp_path)
    app = _app(tmp_path)
    asset = build_web_theme_runtime(tmp_path).require_asset("solarized")
    assert asset.package_sha256 is not None

    def fail_bounded_enumeration(_descriptor: int) -> tuple[str, ...]:
        raise ThemeLifecycleError("injected bounded enumeration failure")

    monkeypatch.setattr(
        web_runtime,
        "_bounded_package_names",
        fail_bounded_enumeration,
    )
    with TestClient(app) as client:
        response = client.get(
            f"/assets/themes/solarized/theme.css?sdsctl_source={asset.package_sha256}",
            headers={"Accept-Encoding": "gzip"},
        )

    assert response.status_code == 404
    assert response.json() == {"detail": "Theme asset not found."}
    assert "content-encoding" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_runtime_isolates_malformed_and_cross_interface_entries(tmp_path: Path) -> None:
    _write_web_theme(tmp_path)
    malformed = tmp_path / "web" / "broken"
    malformed.mkdir()
    (malformed / "manifest.json").write_text("{}", encoding="utf-8")
    foreign = tmp_path / "home-assistant" / "untrusted"
    foreign.mkdir(parents=True)
    (foreign / "manifest.json").write_text("{}", encoding="utf-8")

    runtime = build_web_theme_runtime(tmp_path)

    assert runtime.managed_identifiers == ("solarized",)
    assert runtime.ignored_managed_entries == 2


def test_runtime_falls_back_to_built_ins_for_symlink_root(tmp_path: Path) -> None:
    real_root = tmp_path / "real"
    _write_web_theme(real_root)
    linked_root = tmp_path / "linked"
    linked_root.symlink_to(real_root, target_is_directory=True)

    runtime = build_web_theme_runtime(linked_root)

    assert runtime.managed_identifiers == ()
    assert runtime.ignored_managed_entries == 1


def test_dashboard_picker_bootstrap_and_route_include_managed_theme(tmp_path: Path) -> None:
    css = ':root[data-theme="solarized"] { color: #93a1a1; }\n'
    _write_web_theme(tmp_path, label="Solarized & Night", css=css)
    app = _app(tmp_path)
    asset = build_web_theme_runtime(tmp_path).require_asset("solarized")
    assert asset.package_sha256 is not None

    with TestClient(app) as client:
        shell = client.get("/")
        bootstrap = client.get("/assets/theme-bootstrap.js")
        stylesheet = client.get("/assets/themes/solarized/theme.css")
        stylesheet_source = client.get(
            f"/assets/themes/solarized/theme.css?sdsctl_source={asset.package_sha256}"
        )
        viewport_stylesheet = client.get("/assets/dashboard-viewport.css")

    assert shell.status_code == 200
    assert '<option value="solarized">Solarized &amp; Night</option>' in shell.text
    managed_link = (
        '<link rel="stylesheet" media="not all" '
        'data-sdsctl-managed-theme="solarized" '
        'data-sdsctl-managed-theme-href="assets/themes/solarized/theme.css">'
    )
    assert managed_link in shell.text
    assert 'data-sdsctl-managed-theme="solarized" href=' not in shell.text
    assert shell.text.index(managed_link) < shell.text.index('href="assets/dashboard-viewport.css"')
    assert shell.text.index('href="assets/dashboard-viewport.css"') < shell.text.index(
        'src="assets/theme-bootstrap.js"'
    )
    assert '"solarized"' in bootstrap.text
    assert '"data-sdsctl-managed-theme"' in bootstrap.text
    assert 'const MANAGED_THEMES = new Set(["solarized"])' in bootstrap.text
    assert "link.setAttribute(" in bootstrap.text
    assert 'link.removeAttribute("href")' in bootstrap.text
    assert bootstrap.text.index('link.addEventListener("error"') < bootstrap.text.index(
        "const storedSelection = readStoredTheme()"
    )
    assert stylesheet.status_code == 200
    assert "content-encoding" not in stylesheet.headers
    assert css not in stylesheet.text
    assert (
        "@layer sdsctl-viewport-contract, sdsctl-shared, sdsctl-managed-theme;"
    ) in stylesheet.text
    assert (
        f'@import url("theme.css?sdsctl_source={asset.package_sha256}") '
        "layer(sdsctl-managed-theme);"
    ) in stylesheet.text
    assert stylesheet_source.status_code == 200
    assert "content-encoding" not in stylesheet_source.headers
    assert stylesheet_source.text == css
    assert stylesheet.headers["content-type"].startswith("text/css")
    assert stylesheet.headers["cache-control"] == "no-store"
    assert stylesheet.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in stylesheet.headers["content-security-policy"]
    assert viewport_stylesheet.status_code == 200
    assert "@layer sdsctl-viewport-contract" in viewport_stylesheet.text
    assert "overflow: hidden !important" in viewport_stylesheet.text


@pytest.mark.parametrize("startup", ["loaded", "timed-out"])
def test_browser_bootstrap_enables_only_selected_managed_theme_and_falls_back(
    tmp_path: Path, startup: str,
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not available")
    _write_web_theme(tmp_path)
    with TestClient(_app(tmp_path)) as client:
        source = client.get("/assets/theme-bootstrap.js").text
    harness = f"""
"use strict";
const listeners = {{}};
const attributes = new Map();
const lifecycle = [];
let timer;
let replacement;
const link = {{
  dataset: {{
    sdsctlManagedTheme: "solarized",
    sdsctlManagedThemeHref: "assets/themes/solarized/theme.css",
  }},
  media: "not all",
  addEventListener: (event, handler) => {{
    listeners[event] = handler;
    lifecycle.push(`listen-${{event}}`);
  }},
  removeEventListener: (event) => {{ delete listeners[event]; }},
  blocking: {{ supports: () => true }},
  setAttribute: (name, value) => {{
    attributes.set(name, value);
    lifecycle.push(`set-${{name}}`);
  }},
  removeAttribute: (name) => {{
    attributes.delete(name);
    lifecycle.push(`remove-${{name}}`);
  }},
  cloneNode: () => ({{
    ...link,
    setAttribute: (name, value) => {{
      attributes.set(name, value);
      lifecycle.push(`replacement-set-${{name}}`);
    }},
  }}),
  replaceWith: (placeholder) => {{ replacement = placeholder; }},
}};
const colorScheme = {{ content: "" }};
const themeColor = {{ content: "" }};
const picker = {{ value: "system" }};
const visibleValue = {{ textContent: "" }};
let pickerAvailable = false;
let stored = "solarized";
let storedPalette = null;
global.document = {{
  readyState: "loading",
  documentElement: {{ dataset: {{}} }},
  addEventListener: (event, handler) => {{ listeners[event] = handler; }},
  querySelectorAll: (selector) =>
    selector === "link[data-sdsctl-managed-theme]" ? [link] : [],
  querySelector: (selector) => {{
    if (selector === 'meta[name="color-scheme"]') return colorScheme;
    if (selector === 'meta[name="theme-color"]') return themeColor;
    if (selector === "#theme-select") return pickerAvailable ? picker : null;
    if (selector === "#theme-select-value") return pickerAvailable ? visibleValue : null;
    return null;
  }},
}};
global.window = {{
  localStorage: {{
    getItem: (key) => key === "sdsctl.web.theme" ? stored : storedPalette,
    setItem: (key, value) => {{
      if (key === "sdsctl.web.theme") stored = value;
      else storedPalette = value;
    }},
  }},
  matchMedia: () => ({{ matches: false, addEventListener: () => {{}} }}),
  setTimeout: (handler, delay) => {{
    if (delay !== 4000) throw new Error("unexpected stylesheet deadline");
    timer = handler;
    return 1;
  }},
  clearTimeout: () => {{ timer = undefined; }},
}};
(async () => {{
  const tick = () => new Promise(setImmediate);
  eval({json.dumps(source)});
  const theme = window.sdsctlTheme;
  if (theme.current() !== "system" || theme.pendingManual() !== "solarized") {{
    throw new Error("startup does not retain System until the saved CSS arrives");
  }}
  if (link.media !== "all" || attributes.get("blocking") !== "render" || !attributes.has("href")) {{
    throw new Error("saved managed theme did not begin render-blocking startup");
  }}
  if (lifecycle.indexOf("listen-error") > lifecycle.indexOf("set-href")) {{
    throw new Error("href activated before error listener");
  }}
  pickerAvailable = true;
  listeners.DOMContentLoaded();
  if (process.argv[1] === "timed-out") {{
    timer();
    await tick();
    if (theme.current() !== "system" || theme.pendingManual() !== null || stored !== "system" ||
        attributes.has("href") || attributes.has("blocking") || replacement?.media !== "not all" ||
        listeners.load !== undefined || listeners.error !== undefined) {{
      throw new Error("startup timeout retained the failed link, listeners or selection");
    }}
    theme.select("solarized");
    if (!lifecycle.includes("replacement-set-href") || attributes.has("blocking")) {{
      throw new Error("manual retry did not use the replacement in normal loading mode");
    }}
    listeners.load();
    await tick();
    if (theme.current() !== "solarized" || stored !== "solarized" || replacement.media !== "all") {{
      throw new Error("retry failed to commit the replacement stylesheet");
    }}
    return;
  }}
  listeners.load();
  await tick();
  if (theme.current() !== "solarized" || document.documentElement.dataset.theme !== "solarized") {{
    throw new Error("startup did not commit the loaded managed theme");
  }}
  if (attributes.has("blocking") || timer !== undefined || theme.pendingManual() !== null) {{
    throw new Error("startup retained the render blocker or deadline after load");
  }}
  if (picker.value !== "solarized" || visibleValue.textContent !== "Solarized") {{
    throw new Error("loaded picker and label diverged");
  }}

  theme.preview("system");
  if (stored !== "solarized" || link.media !== "not all") {{
    throw new Error("preview changed manual theme");
  }}
  theme.preview("solarized");
  if (theme.current() !== "solarized" || link.media !== "all") {{
    throw new Error("loaded theme did not reactivate");
  }}
  if (theme.select("missing") !== "system" || stored !== "system") {{
    throw new Error("invalid-theme repair");
  }}
}})().catch(error => {{ console.error(error); process.exitCode = 1; }});
"""

    completed = subprocess.run(
        [node, "-e", harness, startup],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stderr


def test_browser_bootstrap_persists_system_palette_independently(
    tmp_path: Path,
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not available")
    with TestClient(_app(tmp_path)) as client:
        source = client.get("/assets/theme-bootstrap.js").text
    harness = f"""
"use strict";
const values = new Map([
  ["sdsctl.web.theme", "system"],
  ["sdsctl.web.system-palette", "nord"],
]);
const colorScheme = {{content: ""}};
const themeColor = {{content: ""}};
const themePicker = {{value: "system"}};
const palettePicker = {{value: "auto"}};
const paletteWrapper = {{hidden: true}};
global.document = {{
  documentElement: {{dataset: {{}}}},
  querySelectorAll: () => [],
  querySelector: (selector) => {{
    if (selector === 'meta[name="color-scheme"]') return colorScheme;
    if (selector === 'meta[name="theme-color"]') return themeColor;
    if (selector === "#theme-select") return themePicker;
    if (selector === "#system-palette-select") return palettePicker;
    if (selector === "#system-palette-picker") return paletteWrapper;
    return null;
  }},
}};
global.window = {{
  localStorage: {{
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  }},
  matchMedia: () => ({{matches: false, addEventListener: () => {{}}}}),
}};
eval({json.dumps(source)});
if (window.sdsctlTheme.current() !== "system") throw new Error("theme");
if (window.sdsctlTheme.currentSystemPalette() !== "nord") throw new Error("palette");
if (document.documentElement.dataset.systemPalette !== "nord") throw new Error("dataset");
if (palettePicker.value !== "nord" || paletteWrapper.hidden) throw new Error("picker");
if (colorScheme.content !== "dark") throw new Error("dark metadata");
if (window.sdsctlTheme.systemPaletteChoices.length !== 22) throw new Error("choices");
window.sdsctlTheme.selectSystemPalette("rose-pine-dawn");
if (values.get("sdsctl.web.system-palette") !== "rose-pine-dawn") throw new Error("stored");
if (colorScheme.content !== "light") throw new Error("light metadata");
window.sdsctlTheme.select("lcars");
if (!paletteWrapper.hidden) throw new Error("non-System exposure");
window.sdsctlTheme.select("system");
if (paletteWrapper.hidden || palettePicker.value !== "rose-pine-dawn") throw new Error("return");
window.sdsctlTheme.selectSystemPalette("missing");
if (window.sdsctlTheme.currentSystemPalette() !== "auto") throw new Error("repair");
"""

    completed = subprocess.run(
        [node, "-e", harness],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stderr


def test_browser_bootstrap_repairs_stored_managed_theme_with_missing_link(
    tmp_path: Path,
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not available")
    _write_web_theme(tmp_path)
    with TestClient(_app(tmp_path)) as client:
        source = client.get("/assets/theme-bootstrap.js").text
    harness = f"""
"use strict";
const colorScheme = {{ content: "" }};
const themeColor = {{ content: "" }};
let stored = "solarized";
global.document = {{
  documentElement: {{ dataset: {{}} }},
  querySelectorAll: () => [],
  querySelector: (selector) => {{
    if (selector === 'meta[name="color-scheme"]') return colorScheme;
    if (selector === 'meta[name="theme-color"]') return themeColor;
    return null;
  }},
}};
global.window = {{
  localStorage: {{
    getItem: () => stored,
    setItem: (_key, value) => {{ stored = value; }},
  }},
  matchMedia: () => ({{ matches: false, addEventListener: () => {{}} }}),
}};
eval({json.dumps(source)});
if (window.sdsctlTheme.current() !== "system") throw new Error("missing link fallback");
if (document.documentElement.dataset.theme !== "system") throw new Error("dataset");
if (stored !== "system") throw new Error("stored selection not repaired");
"""

    completed = subprocess.run(
        [node, "-e", harness],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stderr


def test_managed_stylesheet_cannot_escape_shared_viewport_cascade(
    tmp_path: Path,
) -> None:
    css = """
@layer sdsctl-viewport-contract {
  html, body { height: auto !important; overflow: auto !important; }
}
:root[data-theme="solarized"] .workspace-shell {
  display: block !important;
  height: 200vh !important;
  overflow: auto !important;
}
@media (forced-colors: active) {
  :root[data-theme="solarized"] button {
    forced-color-adjust: none !important;
    color: #fff !important;
    background: #fff !important;
    -webkit-text-fill-color: #fff !important;
    transition: color 2s !important;
  }
}
"""
    _write_web_theme(tmp_path, css=css)
    asset = build_web_theme_runtime(tmp_path).require_asset("solarized")
    assert asset.package_sha256 is not None

    with TestClient(_app(tmp_path)) as client:
        shell = client.get("/")
        shared = client.get("/assets/dashboard.css")
        managed = client.get("/assets/themes/solarized/theme.css")
        managed_source = client.get(
            f"/assets/themes/solarized/theme.css?sdsctl_source={asset.package_sha256}"
        )
        viewport = client.get("/assets/dashboard-viewport.css")

    assert '@import url("dashboard.css?sdsctl_source=1") layer(sdsctl-shared)' in (shared.text)
    assert css not in managed.text
    assert "layer(sdsctl-managed-theme)" in managed.text
    assert managed_source.text == css
    assert (
        "@layer sdsctl-viewport-contract, sdsctl-shared, sdsctl-managed-theme;"
    ) in viewport.text
    for protected in (
        "height: 100dvh !important",
        "padding-block-start: var(--viewport-edge-inset) !important",
        "overflow: hidden !important",
        "grid-template-rows: auto minmax(0, 1fr) auto !important",
        "display: none !important",
        "height: auto !important",
        "overflow: visible !important",
        "forced-color-adjust: auto !important",
        "-webkit-text-fill-color: currentColor !important",
        "color: ButtonText !important",
        "background: ButtonFace !important",
        "color: FieldText !important",
        "background: Field !important",
        "color: HighlightText !important",
        "background: Highlight !important",
        "transition: none !important",
        "grid-template-columns: minmax(0, 0.82fr) minmax(0, 1.18fr) !important",
        "grid-template-rows: auto auto !important",
        "grid-column: 1 / -1 !important",
        "justify-self: stretch !important",
        "clip: rect(0, 0, 0, 0) !important",
        "font-size: min(1.2rem, 5vw) !important",
        "white-space: nowrap !important",
    ):
        assert protected in viewport.text
    assert shell.text.index('data-sdsctl-managed-theme="solarized"') < (
        shell.text.index('href="assets/dashboard-viewport.css"')
    )


def test_layer_source_routes_require_exact_internal_tokens(tmp_path: Path) -> None:
    _write_web_theme(tmp_path)

    with TestClient(_app(tmp_path)) as client:
        invalid_shared = client.get("/assets/dashboard.css?sdsctl_source=invalid")
        built_in_source = client.get("/assets/themes/system/theme.css?sdsctl_source=1")
        invalid_managed = client.get("/assets/themes/solarized/theme.css?sdsctl_source=invalid")

    assert invalid_shared.status_code == 404
    assert invalid_shared.json() == {"detail": "Stylesheet source not found."}
    for response in (built_in_source, invalid_managed):
        assert response.status_code == 404
        assert response.json() == {"detail": "Theme asset not found."}
        assert response.headers["x-content-type-options"] == "nosniff"


def test_dashboard_does_not_live_discover_new_package(tmp_path: Path) -> None:
    app = _app(tmp_path)
    _write_web_theme(tmp_path)

    with TestClient(app) as client:
        shell = client.get("/")
        stylesheet = client.get("/assets/themes/solarized/theme.css")

    assert '<option value="solarized">' not in shell.text
    assert stylesheet.status_code == 404
    assert stylesheet.json() == {"detail": "Theme not found."}


@pytest.mark.parametrize("target", ["manifest.json", "other.css", "theme.js"])
def test_managed_route_rejects_every_undeclared_asset(
    tmp_path: Path,
    target: str,
) -> None:
    _write_web_theme(tmp_path)
    app = _app(tmp_path)

    with TestClient(app) as client:
        response = client.get(f"/assets/themes/solarized/{target}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Theme asset not found."}
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("filename", ["manifest.json", "theme.css"])
def test_managed_route_fails_closed_after_file_mutation(
    tmp_path: Path,
    filename: str,
) -> None:
    package = _write_web_theme(tmp_path)
    app = _app(tmp_path)
    with (package / filename).open("ab") as stream:
        stream.write(b"\nchanged")

    with TestClient(app) as client:
        response = client.get("/assets/themes/solarized/theme.css")

    assert response.status_code == 404
    assert response.json() == {"detail": "Theme asset not found."}


def test_managed_route_fails_closed_after_package_removal(tmp_path: Path) -> None:
    package = _write_web_theme(tmp_path)
    app = _app(tmp_path)
    for child in package.iterdir():
        child.unlink()
    package.rmdir()

    with TestClient(app) as client:
        response = client.get("/assets/themes/solarized/theme.css")

    assert response.status_code == 404


def test_managed_route_fails_closed_after_same_content_replacement(tmp_path: Path) -> None:
    package = _write_web_theme(tmp_path)
    manifest = (package / "manifest.json").read_bytes()
    stylesheet = (package / "theme.css").read_bytes()
    app = _app(tmp_path)
    saved = tmp_path / "web" / "saved"
    package.rename(saved)
    package.mkdir()
    (package / "manifest.json").write_bytes(manifest)
    (package / "theme.css").write_bytes(stylesheet)

    with TestClient(app) as client:
        response = client.get("/assets/themes/solarized/theme.css")

    assert response.status_code == 404


def test_managed_route_fails_closed_after_symlink_substitution(tmp_path: Path) -> None:
    package = _write_web_theme(tmp_path)
    app = _app(tmp_path)
    stylesheet = package / "theme.css"
    replacement = tmp_path / "replacement.css"
    replacement.write_text("body { display: none; }", encoding="utf-8")
    stylesheet.unlink()
    stylesheet.symlink_to(replacement)

    with TestClient(app) as client:
        response = client.get("/assets/themes/solarized/theme.css")

    assert response.status_code == 404


def test_managed_route_fails_closed_after_directory_symlink_substitution(
    tmp_path: Path,
) -> None:
    package = _write_web_theme(tmp_path)
    app = _app(tmp_path)
    replacement = tmp_path / "replacement"
    package.rename(replacement)
    package.symlink_to(replacement, target_is_directory=True)

    with TestClient(app) as client:
        response = client.get("/assets/themes/solarized/theme.css")

    assert response.status_code == 404


def test_managed_route_fails_closed_after_undeclared_file_appears(tmp_path: Path) -> None:
    package = _write_web_theme(tmp_path)
    app = _app(tmp_path)
    (package / "surprise.css").write_text("body {}", encoding="utf-8")

    with TestClient(app) as client:
        response = client.get("/assets/themes/solarized/theme.css")

    assert response.status_code == 404


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO creation is not available")
def test_managed_route_rejects_special_file_without_blocking(tmp_path: Path) -> None:
    package = _write_web_theme(tmp_path)
    app = _app(tmp_path)
    stylesheet = package / "theme.css"
    stylesheet.unlink()
    os.mkfifo(stylesheet)

    with TestClient(app) as client:
        response = client.get("/assets/themes/solarized/theme.css")

    assert response.status_code == 404
