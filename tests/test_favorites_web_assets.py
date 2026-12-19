from __future__ import annotations

import shutil
import subprocess

import pytest

from sds200.favorites_web_assets import (
    FAVORITES_WEB_ASSET_NAMES,
    read_favorites_web_asset,
)


def _text(name: str) -> str:
    return read_favorites_web_asset(name).decode("utf-8")


def test_asset_loader_is_exact_and_path_free() -> None:
    assert FAVORITES_WEB_ASSET_NAMES == (
        "favorites-appearance.js",
        "favorites-profiles.js",
        "favorites-workspace.css",
        "favorites-workspace.html",
    )
    assert all(read_favorites_web_asset(name) for name in FAVORITES_WEB_ASSET_NAMES)
    for unavailable in ("../dashboard.html", "/tmp/favorites", "dashboard.html", ""):
        with pytest.raises(ValueError, match="unavailable"):
            read_favorites_web_asset(unavailable)
    with pytest.raises(ValueError, match="unavailable"):
        read_favorites_web_asset(1)  # type: ignore[arg-type]


def test_shell_applies_appearance_before_styles_and_exposes_no_write_authority() -> None:
    source = _text("favorites-workspace.html")
    assert '<link rel="icon" href="favicon.svg" type="image/svg+xml">' in source

    assert '<meta name="color-scheme" content="light dark">' in source
    assert source.index('src="favorites-appearance.js"') < source.index(
        'href="favorites-workspace.css"'
    )
    assert '<option value="auto">Auto</option>' in source
    assert '<option value="light">Light</option>' in source
    assert '<option value="dark">Dark</option>' in source
    assert 'body data-workspace-state="profiles-loading"' in source
    assert 'src="favorites-profiles.js" defer' in source
    assert 'id="favorites-profiles-refresh" aria-disabled="true"' in source
    assert '<a id="favorites-sign-in" href="auth/login" hidden>Sign in again</a>' in source
    assert ">Refresh profiles</button>" in source
    assert '<label for="favorites-compatibility-filter">Scanner compatibility</label>' in source
    assert 'aria-controls="favorites-profile-select" autocomplete="off" disabled' in source
    assert '<label for="favorites-hierarchy-search">Find a name</label>' in source
    assert 'aria-controls="favorites-hierarchy" disabled' in source
    assert 'src="assets/' not in source
    assert 'href="assets/' not in source
    assert 'src="/assets/' not in source
    assert 'href="/assets/' not in source
    assert "Read-only profile previews" in source
    assert "cannot contact a scanner, execute a write, or retain a draft" in source
    assert "filesystem path, raw Favorites bytes, credential, or confirmation token" in source
    assert 'data-profile-editing="true"' not in source
    assert "hidden disabled>Review changes</button>" in source
    assert "hidden disabled>Discard draft</button>" in source
    assert "hidden disabled>Save new revision</button>" in source
    assert 'aria-labelledby="favorites-selected-name"' in source
    assert 'aria-labelledby="editor-heading"' not in source
    assert '<form id="favorites-entry-form" hidden>' in source
    assert '<div id="favorites-entry-operation-field" hidden>' in source
    assert "action=" not in source
    assert "password" not in source.casefold()
    assert "confirmation_token" not in source


def test_profile_runtime_is_same_origin_and_uses_safe_dom_updates() -> None:
    source = _text("favorites-profiles.js")

    assert 'PROFILE_ENDPOINT = "api/v1/favorites/profiles"' in source
    assert 'PREVIEW_ENDPOINT = "api/v1/favorites/profile-previews"' in source
    assert 'credentials: "same-origin"' in source
    assert 'cache: "no-store"' in source
    assert "fetch(PROFILE_ENDPOINT" in source
    assert 'fetch(historical ? `${PREVIEW_ENDPOINT}/history` : PREVIEW_ENDPOINT' in source
    assert 'document.body?.dataset.profileEditing === "true"' in source
    assert 'method: "POST"' in source
    assert '"X-SDSCTL-Favorites-Preview": "1"' in source
    assert "profile_revision: savedRevision ?? profile.revision" in source
    assert "textContent" in source
    assert "innerHTML" not in source
    assert "localStorage" not in source
    assert "sessionStorage" not in source
    assert "WebSocket" not in source
    assert "EventSource" not in source
    for mutation in ("PUT", "PATCH", "DELETE"):
        assert mutation not in source


def test_configured_scanner_import_has_its_own_optional_form() -> None:
    markup = _text("favorites-workspace.html")
    source = _text("favorites-profiles.js")
    assert '<details id="favorites-import-tools" class="revision-history" hidden>' in markup
    assert '<details id="favorites-ftp-import-tools" class="revision-history" hidden>' in markup
    assert '<label for="favorites-ftp-import-source">Configured source</label>' in markup
    assert '<label for="favorites-ftp-import-name">New profile name</label>' in markup
    assert '<button type="submit" disabled>Import from scanner</button>' in markup
    assert 'FTP_SOURCES_ENDPOINT = "api/v1/favorites/ftp-import-sources"' in source
    assert 'FTP_IMPORT_ENDPOINT = "api/v1/favorites/ftp-profile-imports"' in source
    assert 'edit["import-form"].addEventListener("submit", importProfile)' in source
    assert 'edit["ftp-import-form"].addEventListener("submit", importFtpProfile)' in source
    assert "JSON.stringify({source_label: label, name})" in source


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
@pytest.mark.parametrize("obsolete_status", [201, 401, 409])
def test_profile_runtime_loads_and_keeps_the_latest_selection(obsolete_status: int) -> None:
    source = _text("favorites-profiles.js")
    harness = f"""
const source = {source!r};
class FakeElement {{
  constructor() {{
    this.children = [];
    this.dataset = {{}};
    this.attributes = {{}};
    this.disabled = false;
    this.hidden = false;
    this.listeners = {{}};
    this.textContent = "";
    this.value = "";
  }}
  addEventListener(name, callback) {{ this.listeners[name] = callback; }}
  append(...children) {{ this.children.push(...children); }}
  replaceChildren(...children) {{
    this.children = children.flatMap((child) => child instanceof FakeFragment
      ? child.children : [child]);
  }}
  setAttribute(name, value) {{ this.attributes[name] = value; }}
}}
class FakeSelect extends FakeElement {{}}
class FakeInput extends FakeElement {{}}
class FakeFragment extends FakeElement {{}}
global.HTMLSelectElement = FakeSelect;
global.HTMLInputElement = FakeInput;
global.HTMLElement = FakeElement;
const picker = new FakeSelect();
const compatibilityFilter = new FakeSelect();
compatibilityFilter.value = "all";
const refresh = new FakeElement();
const signIn = new FakeElement();
signIn.hidden = true;
const historyForm = new FakeElement();
const historyRevision = new FakeInput();
const historyCurrent = new FakeElement();
const search = new FakeInput();
const hierarchy = new FakeElement();
const results = new FakeElement();
const nodes = {{
  "favorites-profile-select": picker,
  "favorites-compatibility-filter": compatibilityFilter,
  "favorites-profiles-refresh": refresh,
  "favorites-sign-in": signIn,
  "favorites-revision-history": new FakeElement(),
  "favorites-history-form": historyForm,
  "favorites-history-revision": historyRevision,
  "favorites-history-current": historyCurrent,
  "favorites-history-range": new FakeElement(),
  "favorites-profile-count": new FakeElement(),
  "favorites-source-state": new FakeElement(),
  "favorites-selection-state": new FakeElement(),
  "favorites-selection-message": new FakeElement(),
  "favorites-selected-name": new FakeElement(),
  "favorites-selected-revision": new FakeElement(),
  "favorites-hierarchy": hierarchy,
  "favorites-hierarchy-search": search,
  "favorites-hierarchy-results": results,
  "favorites-metric-compatibility": new FakeElement(),
  "favorites-metric-documents": new FakeElement(),
  "favorites-metric-revision": new FakeElement(),
  "favorites-metric-storage": new FakeElement(),
}};
global.document = {{
  documentElement: {{dataset: {{}}}},
  querySelector: (selector) => nodes[selector.slice(1)] ?? null,
  createElement: () => new FakeElement(),
  createDocumentFragment: () => new FakeFragment(),
  createTextNode: (value) => value,
}};
const profile = (id, name, compatibility, revision) => ({{
  profile_id: id,
  name,
  compatibility,
  revision,
  revision_count: revision,
  document_count: revision + 1,
  snapshot_bytes: revision * 2048,
  snapshot_sha256: "a".repeat(64),
  created_at_ns: 1795806760892377000,
  updated_at_ns: 1795806760892378000,
}});
const requests = [];
let summaries = [
  profile("profile_identifier_000001", "Portable", "sds100", 1),
  profile("profile_identifier_000002", "Base", "sds200", 2),
  profile("profile_identifier_000003", "Travel", "shared", 3),
];
let refreshResponse = null;
let refreshError = 0;
let previewError = 0;
let navigationError = 0;
let settleObsoletePreview;
const obsoletePreview = new Promise((resolve) => {{ settleObsoletePreview = resolve; }});
global.fetch = async (url, options) => {{
  requests.push({{url, options}});
  if (url === "api/v1/favorites/profiles") {{
    await refreshResponse;
    if (refreshError) return {{ok: false, status: refreshError}};
    return {{
      ok: true, status: 200, json: async () => ({{
        protocol: "sdsctl.favorites-profiles", version: 1, profiles: summaries,
      }}),
    }};
  }}
  if (url === "api/v1/favorites/profile-previews" || url.endsWith("/profile-previews/history")) {{
    const selected = JSON.parse(options.body);
    const historical = url.endsWith("/history");
    if (!historical && selected.profile_revision === 2) {{
      await obsoletePreview;
      if ({obsolete_status} !== 201) return {{ok: false, status: {obsolete_status}}};
    }}
    if (previewError) return {{ok: false, status: previewError}};
    return {{ok: true, status: 201, json: async () => ({{
      protocol: "sdsctl.favorites-profile-preview", version: 1,
      ...(historical ? {{profile: profile(selected.profile_id, "Portable", "sds100",
        selected.profile_revision)}} : {{}}),
      preview: {{
        workspace_id: `workspace_preview_identifier_00000${{selected.profile_revision}}`,
        source_label: selected.profile_id,
        source_revision: selected.profile_revision,
        read_only: true,
        revision: 0,
        dirty: false,
        undo_count: 0,
        mutation_count: 0,
        document_count: selected.profile_revision + 1,
        record_count: 4,
        snapshot_bytes: selected.profile_revision * 2048,
        diagnostic_count: 0,
        error_count: 0,
        created_at: 1,
        idle_expires_at: 2,
        absolute_expires_at: 3,
      }},
    }})}};
  }}
  if (url.includes("/revisions/0/nodes") && navigationError) {{
    return {{ok: false, status: navigationError}};
  }}
  if (url.includes("/revisions/0/nodes")) return {{
    ok: true, status: 200, json: async () => ({{
      protocol: "sdsctl.favorites-profile-preview", version: 1,
      workspace_id: url.split("/")[4], revision: 0,
      nodes: [{{
        node_id: "node_identifier_000000000001",
        parent_node_id: null,
        kind: "favorites_list",
        name: "Portable Favorites",
        child_count: 1,
        operations: {{rename: false, duplicate: false, delete: false}},
      }}, {{
        node_id: "node_identifier_000000000002",
        parent_node_id: "node_identifier_000000000001",
        kind: "conventional_system",
        name: "Metro",
        child_count: 2,
        operations: {{rename: false, duplicate: false, delete: false}},
      }}, {{
        node_id: "node_identifier_000000000003",
        parent_node_id: "node_identifier_000000000002",
        kind: "conventional_channel",
        name: "Dispatch",
        child_count: 0,
        operations: {{rename: false, duplicate: false, delete: false}},
      }}, {{
        node_id: "node_identifier_000000000004",
        parent_node_id: "node_identifier_000000000002",
        kind: "conventional_channel",
        name: "Weather",
        child_count: 0,
        operations: {{rename: false, duplicate: false, delete: false}},
      }}],
    }}),
  }};
  throw new Error("unexpected endpoint");
}};
eval(source);
const nextTurn = () => new Promise((resolve) => setImmediate(resolve));
const choose = (value) => {{
  picker.value = value;
  picker.listeners.change();
}};
const filterProfiles = (model) => {{
  compatibilityFilter.value = model;
  compatibilityFilter.listeners.change();
}};
const profileLabels = () => picker.children.map((option) => option.textContent);
const searchFor = (value) => {{
  search.value = value;
  search.listeners.input();
}};
const visibleRows = () => hierarchy.children.filter((row) => !row.hidden);
const visibleNames = () => visibleRows()
  .map((row) => row.children.find((label) => !label.hidden).children[1].textContent);
const toggle = (button) => button.listeners.click();
const previewRevisions = () => requests
  .filter((request) => request.options.method === "POST")
  .map((request) => JSON.parse(request.options.body).profile_revision);

async function verify() {{
  await nextTurn();
  if (requests[0].url !== "api/v1/favorites/profiles") throw new Error("endpoint");
  if (requests[0].options.credentials !== "same-origin") throw new Error("credentials");
  if (requests[0].options.cache !== "no-store") throw new Error("cache");
  if (requests[1].options.method !== "POST") throw new Error("preview method");
  if (requests[1].options.headers["X-SDSCTL-Favorites-Preview"] !== "1") {{
    throw new Error("csrf header");
  }}
  if (picker.disabled || picker.children.length !== 3) throw new Error("picker");
  if (nodes["favorites-profile-count"].textContent !== "3") throw new Error("count");
  if (Number.isSafeInteger(1795806760892377000)) throw new Error("timestamp fixture");
  if (nodes["favorites-selected-name"].textContent !== "Portable") throw new Error("first");
  if (nodes["favorites-metric-compatibility"].textContent !== "SDS100") {{
    throw new Error("compatibility");
  }}
  if (document.documentElement.dataset.workspaceState !== "preview-ready") throw new Error("state");
  if (search.disabled || visibleNames().join() !== "Portable Favorites,Metro,Dispatch,Weather") {{
    throw new Error("hierarchy is unavailable before search");
  }}
  const initialRequests = requests.length;
  const [favoritesRow, systemRow] = visibleRows();
  const favoritesGroup = favoritesRow.children[1];
  const systemGroup = systemRow.children[1];
  if (favoritesGroup.type !== "button" || systemGroup.attributes["aria-expanded"] !== "true") {{
    throw new Error("expandable rows lack their initial disclosure state");
  }}
  toggle(systemGroup);
  if (systemGroup.attributes["aria-expanded"] !== "false"
      || visibleNames().join() !== "Portable Favorites,Metro") {{
    throw new Error("collapsing a branch did not hide its descendants");
  }}
  searchFor("  DISPatCH  ");
  if (visibleNames().join() !== "Portable Favorites,Metro,Dispatch"
      || results.textContent !== "1 match" || !systemGroup.hidden || !favoritesGroup.hidden) {{
    throw new Error("search did not reveal a match and both parents inside collapsed groups");
  }}
  searchFor("");
  if (systemGroup.hidden || systemGroup.attributes["aria-expanded"] !== "false"
      || visibleNames().join() !== "Portable Favorites,Metro") {{
    throw new Error("clearing search changed the disclosure state");
  }}
  toggle(favoritesGroup);
  if (visibleNames().join() !== "Portable Favorites") throw new Error("nested rows stayed visible");
  toggle(favoritesGroup);
  if (visibleNames().join() !== "Portable Favorites,Metro") {{
    throw new Error("reopening a parent expanded a separately collapsed branch");
  }}
  toggle(systemGroup);
  searchFor("no match");
  if (visibleRows().length !== 1 || visibleRows()[0].children[1] !== "No matching names"
      || results.textContent !== "0 matches") {{
    throw new Error("search did not report an empty result");
  }}
  searchFor("");
  if (visibleNames().join() !== "Portable Favorites,Metro,Dispatch,Weather"
      || results.textContent !== "" || requests.length !== initialRequests) {{
    throw new Error("clearing search must restore the hierarchy without requests");
  }}
  searchFor("weather");
  filterProfiles("sds100");
  if (compatibilityFilter.disabled || profileLabels().join() !== "Portable — SDS100,Travel — SHARED"
      || nodes["favorites-profile-count"].textContent !== "2"
      || nodes["favorites-selected-name"].textContent !== "Portable"
      || search.value !== "weather" || requests.length !== initialRequests) {{
    throw new Error("model filter did not retain the compatible preview and its search");
  }}
  filterProfiles("sds200");
  if (profileLabels().join() !== "Base — SDS200,Travel — SHARED"
      || nodes["favorites-selected-name"].textContent !== "Base") {{
    throw new Error("model filter did not open the first compatible profile");
  }}
  if (!search.disabled || search.value !== "" || results.textContent !== "") {{
    throw new Error("profile selection retained the previous filter");
  }}
  await nextTurn();
  filterProfiles("all");
  choose("0");
  choose("2");
  await nextTurn();
  if (previewRevisions().join() !== "1,2") throw new Error("overlapping preview creation");
  if (nodes["favorites-selected-name"].textContent !== "Travel") throw new Error("queued name");
  if (document.documentElement.dataset.workspaceState !== "preview-loading") {{
    throw new Error("queued state");
  }}
  settleObsoletePreview();
  await nextTurn();
  if (previewRevisions().join() !== "1,2,3") throw new Error("superseded selection was sent");
  const navigation = requests.filter((request) => request.url.endsWith("/nodes"));
  if (navigation.length !== 2
      || !navigation[1].url.includes("workspace_preview_identifier_000003")) {{
    throw new Error("stale hierarchy requested");
  }}
  if (nodes["favorites-selected-name"].textContent !== "Travel") throw new Error("latest name");
  if (nodes["favorites-metric-revision"].textContent !== "3 of 3") throw new Error("revision");
  if (document.documentElement.dataset.workspaceState !== "preview-ready" || !signIn.hidden) {{
    throw new Error("latest state");
  }}
  const sharedRequests = requests.length;
  filterProfiles("sds200");
  if (picker.value !== "1" || nodes["favorites-selected-name"].textContent !== "Travel"
      || requests.length !== sharedRequests) {{
    throw new Error("shared profile was not retained by the other model filter");
  }}
  summaries = [
    profile("profile_identifier_000002", "Base", "sds200", 2),
    profile("profile_identifier_000003", "Travel", "shared", 4),
  ];
  let finishRefresh;
  refreshResponse = new Promise((resolve) => {{ finishRefresh = resolve; }});
  toggle(visibleRows()[0].children[1]);
  searchFor("dispatch");
  refresh.listeners.click();
  refresh.listeners.click();
  await nextTurn();
  if (requests.filter((request) => request.url.endsWith("/profiles")).length !== 2) {{
    throw new Error("overlapping profile list requests");
  }}
  if (!picker.disabled || !compatibilityFilter.disabled
      || refresh.attributes["aria-disabled"] !== "true") {{
    throw new Error("refresh did not report loading");
  }}
  if (hierarchy.children.length !== 1 || !search.disabled || search.value !== ""
      || document.documentElement.dataset.workspaceState !== "profiles-loading") {{
    throw new Error("refresh retained the old hierarchy");
  }}
  finishRefresh();
  await nextTurn();
  if (picker.value !== "1" || nodes["favorites-selected-name"].textContent !== "Travel"
      || compatibilityFilter.value !== "sds200" || compatibilityFilter.disabled) {{
    throw new Error("refresh lost selection after reordering");
  }}
  if (previewRevisions().at(-1) !== 4
      || nodes["favorites-selected-revision"].textContent !== "Revision 4"
      || search.disabled || visibleNames().length !== 4
      || document.documentElement.dataset.workspaceState !== "preview-ready") {{
    throw new Error("refresh did not open the latest revision");
  }}
  if (refresh.attributes["aria-disabled"] !== "false") throw new Error("refresh stayed disabled");
  refreshError = 503;
  refresh.listeners.click();
  await nextTurn();
  if (document.documentElement.dataset.workspaceState !== "profiles-unavailable"
      || nodes["favorites-metric-revision"].textContent !== "—"
      || refresh.attributes["aria-disabled"] !== "false" || !signIn.hidden) {{
    throw new Error("failed refresh did not clear stale data or allow retry");
  }}
  refreshError = 401;
  refresh.listeners.click();
  await nextTurn();
  if (document.documentElement.dataset.workspaceState !== "profiles-login-required"
      || nodes["favorites-selection-state"].textContent !== "Sign in required"
      || nodes["favorites-metric-revision"].textContent !== "—"
      || !picker.disabled || !search.disabled || signIn.hidden) {{
    throw new Error("expired session did not clear stale data and offer sign-in");
  }}
  refreshError = 0;
  refresh.listeners.click();
  await nextTurn();
  if (nodes["favorites-selected-revision"].textContent !== "Revision 4"
      || document.documentElement.dataset.workspaceState !== "preview-ready" || !signIn.hidden) {{
    throw new Error("refresh could not recover after a failed request");
  }}
  summaries = [profile("profile_identifier_000001", "Portable", "sds100", 5)];
  const previewsBeforeNoMatch = previewRevisions().length;
  refresh.listeners.click();
  await nextTurn();
  if (!picker.disabled || compatibilityFilter.disabled
      || document.documentElement.dataset.workspaceState !== "profiles-no-match"
      || nodes["favorites-profile-count"].textContent !== "0"
      || nodes["favorites-selected-revision"].textContent !== "Revision —"
      || nodes["favorites-metric-compatibility"].textContent !== "—"
      || hierarchy.children[0].children[1] !== "No hierarchy available"
      || !search.disabled || previewRevisions().length !== previewsBeforeNoMatch) {{
    throw new Error("no matches left stale data or requested an incompatible preview");
  }}
  const listRequests = requests.filter((request) => request.url.endsWith("/profiles")).length;
  filterProfiles("all");
  await nextTurn();
  if (picker.disabled || picker.value !== "0"
      || nodes["favorites-selected-name"].textContent !== "Portable"
      || nodes["favorites-selected-revision"].textContent !== "Revision 5"
      || requests.filter((request) => request.url.endsWith("/profiles")).length !== listRequests) {{
    throw new Error("clearing the filter did not recover from the current summaries");
  }}
  historyRevision.value = "3";
  historyForm.listeners.submit({{preventDefault() {{}}}});
  await nextTurn();
  if (document.documentElement.dataset.revisionView !== "history"
      || nodes["favorites-metric-revision"].textContent !== "3 of 5") {{
    throw new Error("could not open historical revision 3");
  }}
  summaries = [profile("profile_identifier_000001", "Portable", "sds100", 6)];
  refresh.listeners.click();
  await nextTurn();
  const refreshedPreview = requests.filter((request) => request.options.method === "POST").at(-1);
  if (refreshedPreview.url !== "api/v1/favorites/profile-previews/history"
      || JSON.parse(refreshedPreview.options.body).profile_revision !== 3
      || document.documentElement.dataset.revisionView !== "history"
      || nodes["favorites-metric-revision"].textContent !== "3 of 6") {{
    throw new Error("refresh replaced the selected earlier revision");
  }}
  historyCurrent.listeners.click();
  await nextTurn();
  if (document.documentElement.dataset.revisionView === "history"
      || nodes["favorites-metric-revision"].textContent !== "6 of 6") {{
    throw new Error("Back to current did not reopen the latest revision");
  }}
  historyRevision.value = "3";
  const openHistory = () => historyForm.listeners.submit({{preventDefault() {{}}}});
  for (const [label, setError, open] of [
    ["current revision", (code) => {{ previewError = code; }}, () => choose("0")],
    ["historical revision", (code) => {{ previewError = code; }}, openHistory],
    ["hierarchy", (code) => {{ navigationError = code; }}, () => choose("0")],
  ]) {{
    setError(401);
    open();
    await nextTurn();
    if (document.documentElement.dataset.workspaceState !== "profiles-login-required"
        || document.documentElement.dataset.revisionView === "history"
        || nodes["favorites-selection-state"].textContent !== "Sign in required"
        || nodes["favorites-selected-name"].textContent !== "Profile summary"
        || nodes["favorites-metric-revision"].textContent !== "—"
        || picker.children.length !== 1 || !picker.disabled
        || !compatibilityFilter.disabled || !search.disabled || signIn.hidden) {{
      throw new Error(label + " kept stale data or did not offer sign-in");
    }}
    setError(0);
    refresh.listeners.click();
    await nextTurn();
    if (document.documentElement.dataset.workspaceState !== "preview-ready" || !signIn.hidden) {{
      throw new Error(label + " did not recover after Refresh");
    }}
  }}
  previewError = 503;
  choose("0");
  await nextTurn();
  if (document.documentElement.dataset.workspaceState !== "preview-unavailable"
      || !signIn.hidden) {{
    throw new Error("ordinary preview failure changed the retry state");
  }}
}}
verify().catch((error) => {{
  console.error(error.message);
  process.exitCode = 1;
}});
"""
    result = subprocess.run(
        ["node", "--input-type=commonjs", "--eval", harness],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_styles_use_semantic_light_dark_and_accessibility_contracts() -> None:
    source = _text("favorites-workspace.css")

    assert ':root[data-favorites-palette="dark"]' in source
    for token in (
        "--background:",
        "--surface:",
        "--text:",
        "--muted:",
        "--border:",
        "--accent:",
        "--focus:",
        "--success:",
        "--warning:",
        "--danger:",
    ):
        assert source.count(token) >= 2
    assert ":focus-visible" in source
    assert "@media (prefers-reduced-motion: reduce)" in source
    assert "@media (forced-colors: active)" in source
    assert "@media (max-width: 48rem)" in source
    assert '.state-badge[data-state="unavailable"]' in source
    assert '.state-badge[data-state="clean"]' in source


def test_appearance_runtime_is_bounded_and_does_not_fetch() -> None:
    source = _text("favorites-appearance.js")

    assert 'STORAGE_KEY = "sdsctl.favorites.appearance"' in source
    assert 'Object.freeze(["auto", "light", "dark"])' in source
    assert 'matchMedia("(prefers-color-scheme: dark)")' in source
    assert 'colorQuery.addEventListener("change"' in source
    assert "window.sdsctlFavoritesAppearance = Object.freeze" in source
    assert "fetch(" not in source
    assert "XMLHttpRequest" not in source
    assert "WebSocket" not in source
    assert "EventSource" not in source
    assert "sessionStorage" not in source
    assert source.count("localStorage") == 2


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
def test_appearance_runtime_tracks_auto_and_explicit_modes() -> None:
    source = _text("favorites-appearance.js")
    harness = f"""
const source = {source!r};
let stored = null;
let dark = false;
let mediaListener = null;
let frame = null;
let keyboardFocus = true;
let pickerBounds = {{top: 525, bottom: 607}};
const pickerStyle = {{outlineWidth: "6px", outlineOffset: "5px"}};
const scrolls = [];
const pickerListeners = {{}};
class FakeSelect {{}}
global.HTMLSelectElement = FakeSelect;
const picker = new FakeSelect();
picker.value = "";
picker.addEventListener = (name, callback) => {{ pickerListeners[name] = callback; }};
picker.matches = (selector) => selector === ":focus-visible" && keyboardFocus;
picker.getBoundingClientRect = () => pickerBounds;
picker.scrollIntoView = (options) => scrolls.push(options);
const themeColor = {{
  content: "",
  setAttribute: (name, value) => {{ if (name === "content") themeColor.content = value; }},
}};
global.document = {{
  activeElement: picker,
  documentElement: {{dataset: {{}}, style: {{}}, clientHeight: 568}},
  readyState: "complete",
  querySelector: (selector) => selector === "#favorites-appearance-select" ? picker : themeColor,
  addEventListener: () => {{}},
}};
global.window = {{
  requestAnimationFrame: (callback) => {{ frame = callback; }},
  getComputedStyle: () => pickerStyle,
  localStorage: {{
    getItem: (key) => key === "sdsctl.favorites.appearance" ? stored : null,
    setItem: (key, value) => {{
      if (key !== "sdsctl.favorites.appearance") throw new Error("foreign storage key");
      stored = value;
    }},
  }},
  matchMedia: () => ({{
    get matches() {{ return dark; }},
    addEventListener: (name, callback) => {{
      if (name === "change") mediaListener = callback;
    }},
  }}),
}};
eval(source);
const api = window.sdsctlFavoritesAppearance;
if (api.current() !== "auto" || api.effective() !== "light") throw new Error("auto light");
if (document.documentElement.dataset.favoritesPalette !== "light") throw new Error("light data");
dark = true;
mediaListener();
if (api.effective() !== "dark") throw new Error("auto dark");
if (themeColor.content !== "#10151d") throw new Error("dark theme color");
if (api.select("light") !== "light" || stored !== "light") throw new Error("light select");
dark = true;
mediaListener();
if (api.effective() !== "light") throw new Error("explicit light changed");
picker.value = "dark";
pickerListeners.change();
if (api.current() !== "dark" || stored !== "dark") throw new Error("picker dark");
if (api.select("invalid") !== "auto" || stored !== "auto") throw new Error("normalize");
pickerListeners.focus();
frame();
if (scrolls.length !== 1 || scrolls[0].block !== "center") throw new Error("clipped focus");
pickerBounds = {{top: 475, bottom: 557}};
pickerListeners.focus();
frame();
if (scrolls.length !== 1) throw new Error("picker already visible");
pickerBounds = {{top: 484, bottom: 566}};
pickerListeners.focus();
frame();
if (scrolls.length !== 2 || scrolls[1].block !== "center") throw new Error("clipped focus outline");
pickerStyle.outlineWidth = "0px";
pickerListeners.focus();
frame();
if (scrolls.length !== 2) throw new Error("picker visible without outline");
pickerBounds = {{top: 525, bottom: 607}};
keyboardFocus = false;
pickerListeners.focus();
frame();
if (scrolls.length !== 2) throw new Error("pointer focus");
keyboardFocus = true;
pickerListeners.focus();
document.activeElement = null;
frame();
if (scrolls.length !== 2) throw new Error("focus already moved");
"""
    subprocess.run(
        ["node", "--input-type=commonjs", "--eval", harness],
        check=True,
        capture_output=True,
        text=True,
    )
