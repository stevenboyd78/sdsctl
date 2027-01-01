from __future__ import annotations

import json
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
let historicalName = "Portable";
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
      ...(historical ? {{profile: profile(selected.profile_id, historicalName, "sds100",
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
  const assertUnloadedHistoryMetrics = (revision) => {{
    if (nodes["favorites-metric-revision"].textContent !== revision
        || nodes["favorites-metric-documents"].textContent !== "—"
        || nodes["favorites-metric-storage"].textContent !== "—") {{
      throw new Error("unloaded historical revision showed another revision's metrics");
    }}
  }};
  historyRevision.value = "3";
  historyForm.listeners.submit({{preventDefault() {{}}}});
  assertUnloadedHistoryMetrics("3 of 5");
  await nextTurn();
  if (document.documentElement.dataset.revisionView !== "history"
      || nodes["favorites-metric-revision"].textContent !== "3 of 5"
      || nodes["favorites-metric-documents"].textContent !== "4"
      || nodes["favorites-metric-storage"].textContent !== "6.0 KiB") {{
    throw new Error("could not open the exact historical revision 3");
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
  historyRevision.value = "3";
  openHistory();
  await nextTurn();
  if (document.documentElement.dataset.workspaceState !== "preview-unavailable"
      || document.documentElement.dataset.revisionView !== "history") {{
    throw new Error("ordinary historical failure changed the selected revision");
  }}
  assertUnloadedHistoryMetrics("3 of 6");
  choose("0");
  await nextTurn();
  if (document.documentElement.dataset.workspaceState !== "preview-unavailable"
      || !signIn.hidden) {{
    throw new Error("ordinary preview failure changed the retry state");
  }}

  previewError = 0;
  const supplementaryLetters = "𐐀".repeat(75);
  const currentName = "Now: " + supplementaryLetters;
  historicalName = "Then " + supplementaryLetters;
  summaries = [profile("profile_identifier_000001", currentName, "sds100", 6)];
  refresh.listeners.click();
  await nextTurn();
  if (document.documentElement.dataset.workspaceState !== "preview-ready"
      || nodes["favorites-selected-name"].textContent !== currentName) {{
    throw new Error("current profile name did not keep all 80 Unicode code points");
  }}
  historyRevision.value = "3";
  openHistory();
  await nextTurn();
  if (document.documentElement.dataset.workspaceState !== "preview-ready"
      || nodes["favorites-selected-name"].textContent !== historicalName) {{
    throw new Error("historical profile name did not keep all 80 Unicode code points");
  }}

  summaries = [profile("profile_identifier_000001", currentName + "A", "sds100", 6)];
  refresh.listeners.click();
  await nextTurn();
  if (document.documentElement.dataset.workspaceState !== "profiles-unavailable") {{
    throw new Error("invalid profile name with 81 Unicode code points was accepted");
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


_DRAFT_WORKSPACE_HARNESS = r"""
const source = __SOURCE__;
const DRAFT = "api/v1/favorites/profile-drafts";
const PROFILE = "api/v1/favorites/profiles";
const PREVIEW = "api/v1/favorites/profile-previews";
const FTP = "api/v1/favorites/ftp-import-sources";
const WORKSPACE = "workspace_draft_identifier_000001";

class FakeElement {
  constructor(tagName = "div") {
    this.tagName = tagName.toUpperCase();
    this.children = [];
    this.dataset = {};
    this.attributes = {};
    this.disabled = false;
    this.hidden = false;
    this.listeners = {};
    this.textContent = "";
    this.value = "";
    this.className = "";
    this.elements = [];
    this.options = [];
    this.type = "";
    this.open = false;
  }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  append(...children) {
    for (const child of children) {
      if (child instanceof FakeFragment) this.children.push(...child.children);
      else this.children.push(child);
    }
  }
  replaceChildren(...children) {
    this.children = [];
    this.append(...children);
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  querySelector(selector) {
    if (selector === "button") {
      this.formButton ??= new FakeElement("button");
      return this.formButton;
    }
    const matches = (element) => element instanceof FakeElement && (
      selector === ".edit-entry" ? element.className.split(" ").includes("edit-entry")
        : selector === "summary" ? element.tagName === "SUMMARY" : false
    );
    const visit = (children) => {
      for (const child of children) {
        if (matches(child)) return child;
        if (child instanceof FakeElement) {
          const nested = visit(child.children);
          if (nested !== null) return nested;
        }
      }
      return null;
    };
    return visit(this.children);
  }
  focus() { document.activeElement = this; }
  scrollIntoView() {}
  before() {}
  remove() {}
  reset() { this.value = ""; }
  select() {}
}
class FakeFragment extends FakeElement {}
class FakeOption extends FakeElement {
  constructor(text = "", value = "") {
    super("option");
    this.textContent = text;
    this.value = value;
  }
}
class FakeSelect extends FakeElement {
  constructor() { super("select"); }
  reindex() {
    const options = [];
    const visit = (children) => children.forEach((child) => {
      if (child instanceof FakeOption) options.push(child);
      else if (child instanceof FakeElement) visit(child.children);
    });
    visit(this.children);
    this.options = options;
  }
  append(...children) { super.append(...children); this.reindex(); }
  replaceChildren(...children) { super.replaceChildren(...children); this.reindex(); }
}
class FakeInput extends FakeElement { constructor() { super("input"); } }
global.HTMLElement = FakeElement;
global.HTMLSelectElement = FakeSelect;
global.HTMLInputElement = FakeInput;
global.Option = FakeOption;

const selectIds = new Set([
  "favorites-profile-select", "favorites-compatibility-filter",
  "favorites-import-model", "favorites-ftp-import-source", "favorites-entry-operation",
  "favorites-channel-avoid", "favorites-channel-attenuation", "favorites-channel-delay",
  "favorites-channel-priority", "favorites-channel-audio-option",
  "favorites-channel-modulation", "favorites-channel-volume-offset",
  "favorites-channel-alert-tone", "favorites-channel-alert-volume",
  "favorites-channel-alert-color", "favorites-channel-alert-pattern",
  "favorites-channel-service-type", "favorites-channel-number-tag",
  "favorites-channel-tdma-slot", "favorites-copy-source",
  "favorites-new-channel-service-type",
]);
const inputIds = new Set([
  "favorites-history-revision", "favorites-hierarchy-search", "favorites-import-files",
  "favorites-import-name", "favorites-ftp-import-name", "favorites-entry-name",
  "favorites-channel-value",
]);
const baseIds = [
  "favorites-profile-select", "favorites-compatibility-filter", "favorites-profiles-refresh",
  "favorites-sign-in", "favorites-revision-history", "favorites-history-form",
  "favorites-history-revision", "favorites-history-current", "favorites-history-range",
  "favorites-profile-count", "favorites-source-state", "favorites-selection-state",
  "favorites-selection-message", "favorites-selected-name", "favorites-selected-revision",
  "favorites-hierarchy", "favorites-hierarchy-search", "favorites-hierarchy-results",
  "favorites-metric-compatibility", "favorites-metric-documents", "favorites-metric-revision",
  "favorites-metric-storage",
];
const editNames = [
  "edit-tools", "open-draft", "undo-draft", "reload-draft", "edit-status",
  "export-tools", "export-revision", "export-status",
  "usb-transfer-tools", "usb-transfer", "usb-transfer-pair", "usb-transfer-status",
  "import-tools", "import-form", "import-files", "import-name", "import-model",
  "import-help", "import-status",
  "ftp-import-tools", "ftp-import-form", "ftp-import-source", "ftp-import-name",
  "ftp-import-status", "ftp-compare-tools", "ftp-compare-source", "ftp-compare-revision",
  "ftp-compare-status", "entry-form", "edit-entry", "entry-name", "cancel-entry",
  "entry-operation", "entry-operation-field", "entry-name-field", "entry-apply",
  "review-state", "review-summary", "channel-value", "channel-value-field",
  "channel-value-label", "channel-value-help", "channel-avoid", "channel-avoid-field",
  "channel-attenuation", "channel-attenuation-field", "channel-delay", "channel-delay-field",
  "channel-delay-help", "channel-priority", "channel-priority-field", "channel-audio-option",
  "channel-audio-option-field", "channel-modulation", "channel-modulation-field",
  "channel-volume-offset", "channel-volume-offset-field", "channel-alert-tone",
  "channel-alert-tone-field", "channel-alert-volume", "channel-alert-volume-field",
  "channel-alert-color", "channel-alert-color-field", "channel-alert-pattern",
  "channel-alert-pattern-field", "channel-service-type", "channel-service-type-field",
  "channel-number-tag", "channel-number-tag-field", "channel-tdma-slot",
  "channel-tdma-slot-field", "copy-source", "copy-source-field",
  "new-channel-service-type", "new-channel-service-type-field", "review-help",
  "review-reasons", "review-draft", "save-draft", "save-status", "discard-draft",
];
const ids = [...baseIds, ...editNames.map((name) => `favorites-${name}`)];
const nodes = Object.fromEntries(ids.map((id) => [id,
  selectIds.has(id) ? new FakeSelect() : inputIds.has(id) ? new FakeInput() : new FakeElement(),
]));
nodes["favorites-sign-in"].hidden = true;
nodes["favorites-sign-in"].textContent = "Sign in again";
nodes["favorites-compatibility-filter"].value = "all";
nodes["favorites-entry-operation"].append(new FakeOption("Rename", "rename"));
nodes["favorites-entry-operation"].value = "rename";

const body = new FakeElement("body");
body.dataset.profileEditing = "true";
global.document = {
  activeElement: body,
  body,
  hasFocus: () => true,
  documentElement: {dataset: {}},
  querySelector: (selector) => nodes[selector.slice(1)] ?? null,
  getElementById: (id) => nodes[id] ?? null,
  createElement: (tag) => tag === "select" ? new FakeSelect()
    : tag === "input" ? new FakeInput() : tag === "option" ? new FakeOption()
      : new FakeElement(tag),
  createDocumentFragment: () => new FakeFragment(),
  createTextNode: (value) => value,
};

const profile = {
  profile_id: "profile_identifier_000000000001",
  name: "Portable",
  compatibility: "sds200",
  revision: 1,
  revision_count: 1,
  document_count: 1,
  snapshot_bytes: 2048,
  snapshot_sha256: "a".repeat(64),
  created_at_ns: 100,
  updated_at_ns: 200,
};
const summary = (readOnly, revision, dirty) => ({
  workspace_id: readOnly ? "workspace_preview_identifier_000001" : WORKSPACE,
  source_label: profile.profile_id,
  source_revision: 1,
  read_only: readOnly,
  revision,
  dirty,
  undo_count: dirty ? 1 : 0,
  mutation_count: dirty ? 1 : 0,
  document_count: 1,
  record_count: 4,
  snapshot_bytes: 2048,
  diagnostic_count: 0,
  error_count: 0,
  created_at: 1,
  idle_expires_at: 2,
  absolute_expires_at: 3,
});
const previewNode = {
  node_id: "node_identifier_000000000001",
  parent_node_id: null,
  kind: "favorites_list",
  name: "Portable Favorites",
  child_count: 0,
  operations: {rename: false, duplicate: false, delete: false},
};
const requests = [];
const nextTurn = () => new Promise((resolve) => setImmediate(resolve));
const settle = async () => { for (let index = 0; index < 8; index += 1) await nextTurn(); };
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
@pytest.mark.parametrize("scenario", (
    "complete", "damaged", "missing_digest", "wrong_attachment", "forbidden", "expired",
    "obsolete_complete", "obsolete_expired", "initial", "sds200", "shared", "earlier",
    "preview_only", "no_crypto",
))
def test_operator_usb_transfer_download_is_bound_to_the_exact_current_sds100_pair(
    scenario: str,
) -> None:
    source = _text("favorites-profiles.js")
    shell = _text("favorites-workspace.html")
    assert 'id="favorites-usb-transfer-tools" hidden' in shell
    assert "sdsctl favorites preview-transfer" in shell
    script = _DRAFT_WORKSPACE_HARNESS + r"""
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const scenario = __SCENARIO__;
const TRANSFER = "api/v1/favorites/profile-transfer-exports";
profile.compatibility = ["sds200", "shared"].includes(scenario) ? scenario : "sds100";
profile.revision = profile.revision_count = scenario === "initial" ? 1 : 4;
if (scenario === "preview_only") body.dataset.profileEditing = "false";
const archive = new Blob([Buffer.from("PK\x03\x04synthetic bounded transfer")]);
const attachments = [];
let resolveDownload = null;
const crypto = {subtle: {
  async digest(name, bytes) {
    assert.equal(name, "SHA-256");
    return Uint8Array.from(createHash("sha256").update(Buffer.from(bytes)).digest()).buffer;
  },
  }};
Object.defineProperty(globalThis, "crypto", {value: scenario === "no_crypto" ? undefined : crypto});
URL.createObjectURL = (blob) => {
  assert.equal(blob, archive);
  return "blob:transfer-test";
};
URL.revokeObjectURL = () => {};
const createElement = document.createElement;
document.createElement = (tag) => {
  const element = createElement(tag);
  if (tag === "a") element.click = () => attachments.push(element.download);
  return element;
};
global.fetch = async (url, options = {}) => {
  requests.push({url, options});
  if (url === PROFILE) return {ok: true, status: 200, json: async () => ({
    protocol: "sdsctl.favorites-profiles", version: 1, profiles: [profile],
  })};
  if (url === FTP) return {ok: false, status: 404};
  if (url === TRANSFER) return new Promise((resolve) => { resolveDownload = resolve; });
  if (url === PREVIEW) {
    const selected = JSON.parse(options.body).profile_revision;
    const preview = {...summary(true, 0, false), source_revision: selected};
    return {ok: true, status: 201, json: async () => ({
      protocol: "sdsctl.favorites-profile-preview", version: 1, preview,
    })};
  }
  if (url.endsWith("/revisions/0/nodes")) return {ok: true, status: 200, json: async () => ({
    protocol: "sdsctl.favorites-profile-preview", version: 1,
    workspace_id: "workspace_preview_identifier_000001", revision: 0, nodes: [previewNode],
  })};
  throw new Error(`Unexpected route: ${url}`);
};
eval(source);

async function openEarlier() {
  nodes["favorites-history-revision"].value = "3";
  nodes["favorites-history-form"].listeners.submit({preventDefault() {}});
  await settle();
  assert.equal(document.documentElement.dataset.revisionView, "history");
}
async function verify() {
  await settle();
  const button = nodes["favorites-usb-transfer"];
  const group = nodes["favorites-usb-transfer-tools"];
  const status = nodes["favorites-usb-transfer-status"];
  const signIn = nodes["favorites-sign-in"];
  assert.equal(document.documentElement.dataset.workspaceState, "preview-ready");
  if (scenario === "preview_only") {
    assert.equal(typeof button.listeners.click, "undefined");
    assert.equal(resolveDownload, null);
    return;
  }
  assert.equal(typeof button.listeners.click, "function");
  if (scenario === "earlier") await openEarlier();
  if (["earlier", "sds200", "shared", "initial"].includes(scenario)) {
    assert.equal(group.hidden, true);
    assert.equal(button.disabled, true);
    button.listeners.click();
    assert.equal(resolveDownload, null);
    return;
  }

  assert.equal(group.hidden, false);
  assert.equal(button.disabled, false);
  assert.equal(
    nodes["favorites-usb-transfer-pair"].textContent, "Revision 3 to current revision 4.",
  );
  button.focus();
  button.listeners.click();
  if (scenario === "no_crypto") {
    assert.match(status.textContent, /HTTPS/);
    assert.equal(resolveDownload, null);
    return;
  }
  assert.equal(button.disabled, true);
  button.listeners.click();
  const initialRequest = requests.filter(({url}) => url === TRANSFER);
  assert.equal(initialRequest.length, 1);
  const traffic = initialRequest[0].options;
  assert.deepEqual(JSON.parse(traffic.body), {
    profile_id: profile.profile_id, baseline_revision: 3, intended_revision: 4,
  });
  assert.equal(traffic.method, "POST");
  assert.equal(traffic.credentials, "same-origin");
  assert.equal(traffic.redirect, "error");
  assert.equal(traffic.cache, "no-store");
  assert.equal(traffic.headers["X-SDSCTL-Favorites-Preview"], "1");
  body.focus(); // Disabling the action can blur its original button.
  if (scenario.startsWith("obsolete_")) await openEarlier();
  const responseDigest = scenario === "damaged" ? "1".repeat(64) :
    createHash("sha256").update(Buffer.from(await archive.arrayBuffer())).digest("hex");
  const statusCode = scenario.endsWith("expired") ? 401 : scenario === "forbidden" ? 403 : 200;
  resolveDownload({
    status: statusCode, ok: statusCode === 200,
    json: async () => ({detail: "Operator transfer access expired."}),
    headers: new Headers({
      "Content-Type": "application/zip",
      "Content-Disposition": scenario === "wrong_attachment"
        ? 'attachment; filename="favorites-sds100-r2-to-r3.zip"'
        : 'attachment; filename="favorites-sds100-r3-to-r4.zip"',
      ...(scenario === "missing_digest"
        ? {} : {"X-SDSCTL-Favorites-Transfer-SHA256": responseDigest}),
    }),
    blob: async () => archive,
  });
  await settle();
  if (scenario === "complete") {
    assert.deepEqual(attachments, [`favorites-sds100-r3-to-r4-${profile.profile_id}.zip`]);
    assert.match(status.textContent, /Preview it against the target/);
    assert.equal(document.activeElement, button);
    return;
  }
  assert.deepEqual(attachments, []);
  if (scenario.startsWith("obsolete_")) {
    assert.equal(group.hidden, true);
    assert.equal(document.documentElement.dataset.revisionView, "history");
    assert.equal(signIn.hidden, true);
  } else if (scenario === "expired") {
    assert.equal(document.documentElement.dataset.workspaceState, "profiles-login-required");
    assert.equal(document.activeElement, signIn);
  } else if (scenario === "forbidden") {
    assert.equal(document.documentElement.dataset.workspaceState, "preview-ready");
    assert.equal(status.textContent, "Operator transfer access expired.");
    assert.equal(document.activeElement, button);
  } else {
    assert.match(status.textContent, scenario === "damaged" ? /incomplete or damaged/ : /invalid/);
    assert.equal(button.disabled, false);
    assert.equal(document.activeElement, button);
  }
}
verify().catch((error) => { console.error(error); process.exitCode = 1; });
"""
    script = script.replace("__SOURCE__", json.dumps(source)).replace(
        "__SCENARIO__", json.dumps(scenario),
    )
    result = subprocess.run(
        ["node", "--input-type=commonjs", "--eval", script],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
@pytest.mark.parametrize("read_fails", [True, False], ids=["local-read", "response-lost"])
def test_copied_folder_import_reports_where_confirmation_stopped(read_fails: bool) -> None:
    harness = _DRAFT_WORKSPACE_HARNESS + r"""
const readFails = __READ_FAILS__;
const IMPORT = "api/v1/favorites/profile-imports";
const reads = [];
global.FileReader = class {
  readAsDataURL(file) {
    reads.push(file.name);
    queueMicrotask(() => {
      if (readFails && file.name.endsWith(".hpd")) {
        this.onerror();
      } else {
        this.result = "data:application/octet-stream;base64," + file.content;
        this.onload();
      }
    });
  }
};
global.fetch = async (url, options = {}) => {
  requests.push({url, options});
  if (url === IMPORT) throw new Error("response unavailable");
  if (url === PROFILE) return {ok: true, status: 200, json: async () => ({
    protocol: "sdsctl.favorites-profiles", version: 1, profiles: [profile],
  })};
  if (url === FTP) return {ok: false, status: 404};
  if (url === PREVIEW) return {ok: true, status: 201, json: async () => ({
    protocol: "sdsctl.favorites-profile-preview", version: 1,
    preview: summary(true, 0, false),
  })};
  if (url.endsWith("/revisions/0/nodes")) return {ok: true, status: 200, json: async () => ({
    protocol: "sdsctl.favorites-profile-preview", version: 1,
    workspace_id: "workspace_preview_identifier_000001", revision: 0, nodes: [previewNode],
  })};
  throw new Error(`unexpected endpoint ${url}`);
};
eval(source);

async function verify() {
  await settle();
  const form = nodes["favorites-import-form"];
  const fileInput = nodes["favorites-import-files"];
  const nameInput = nodes["favorites-import-name"];
  const modelInput = nodes["favorites-import-model"];
  const notice = nodes["favorites-import-status"];
  const files = [
    {name: "f_list.cfg", size: 1, content: "YQ=="},
    {name: "f_000001.hpd", size: 1, content: "Yg=="},
  ];
  form.elements = [fileInput, nameInput, modelInput];
  form.contains = (element) => form.elements.includes(element);
  fileInput.files = files;
  nameInput.value = "Synthetic copy";
  modelInput.value = "sds100";
  fileInput.focus();
  const submitted = form.listeners.submit({preventDefault() {}});
  if (!form.elements.every((field) => field.disabled)) throw new Error("import is not pending");
  body.focus(); // The disabled input loses focus while the import is pending.
  await submitted;
  await settle();
  if (JSON.stringify(reads) !== JSON.stringify(files.map(({name}) => name))) {
    throw new Error("unexpected local file reads");
  }
  const posts = requests.filter(({url}) => url === IMPORT);
  if (posts.length !== (readFails ? 0 : 1)
      || requests.filter(({url}) => url === PROFILE).length !== 1) {
    throw new Error("a failed import retried or refreshed unexpectedly");
  }
  if (posts.length) {
    const submitted = JSON.parse(posts[0].options.body);
    const uploads = files.map(({name, content}) => ({filename: name, content}));
    if (submitted.name !== nameInput.value || submitted.compatibility !== modelInput.value
        || JSON.stringify(submitted.files) !== JSON.stringify(uploads)) {
      throw new Error("the original import was changed");
    }
  }
  if (nodes["favorites-selected-name"].textContent !== "Portable"
      || fileInput.files !== files || nameInput.value !== "Synthetic copy"
      || modelInput.value !== "sds100" || form.elements.some((field) => field.disabled)
      || document.activeElement !== notice) {
    throw new Error("failed import lost the selected profile, form values or keyboard focus");
  }
  const expected = readFails
    ? "A selected Favorites file could not be read. Choose the folder again and retry."
    : "Could not confirm the import. Refresh profiles before retrying.";
  if (notice.textContent !== expected) throw new Error(`import notice: ${notice.textContent}`);
}
verify().catch((error) => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
"""
    harness = harness.replace("__SOURCE__", repr(_text("favorites-profiles.js"))).replace(
        "__READ_FAILS__", "true" if read_fails else "false",
    )
    result = subprocess.run(
        ["node", "--input-type=commonjs", "--eval", harness],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
@pytest.mark.parametrize(
    ("scenario", "failure_status"),
    [
        pytest.param("save", 401, id="active-save-session-expired"),
        pytest.param("save", 404, id="active-save-draft-missing"),
        pytest.param("open", 401, id="open-session-expired"),
        pytest.param("open", 403, id="open-forbidden"),
        pytest.param("open", 404, id="open-profile-missing"),
        pytest.param("open", 503, id="open-service-unavailable"),
        pytest.param("export", 401, id="export-session-expired"),
        pytest.param("export", 503, id="export-service-unavailable"),
        pytest.param("compare", 200, id="compare-restores-focus"),
        pytest.param("compare", 401, id="compare-session-expired"),
        pytest.param("compare-moved", 401, id="compare-expiry-preserves-moved-focus"),
        pytest.param("compare", 403, id="compare-forbidden-keeps-preview"),
        pytest.param("compare", 503, id="compare-error-restores-focus"),
        pytest.param("compare-moved", 200, id="compare-preserves-moved-focus"),
    ],
)
def test_favorites_profile_actions_preserve_recovery_and_focus(
    scenario: str,
    failure_status: int,
) -> None:
    source = _text("favorites-profiles.js")
    harness = _DRAFT_WORKSPACE_HARNESS + r"""
const scenario = __SCENARIO__;
const failureStatus = __FAILURE_STATUS__;
const EXPORT = "api/v1/favorites/profile-exports";
const COMPARE = "api/v1/favorites/ftp-profile-comparisons";
const sourceLabel = "desk-sds200";
const comparing = scenario.startsWith("compare");
const TOKEN = "confirmation_token_identifier_0000000000000001";
let draftFailureSeen = false;
let openFailureSeen = false;
let resolveComparison;
global.fetch = async (url, options = {}) => {
  requests.push({url, options});
  if (url === PROFILE) {
    if (draftFailureSeen && failureStatus === 401) {
      return {ok: false, status: 401, json: async () => ({detail: "Authentication is required."})};
    }
    return {ok: true, status: 200, json: async () => ({
      protocol: "sdsctl.favorites-profiles", version: 1, profiles: [profile],
    })};
  }
  if (url === FTP) {
    return comparing ? {ok: true, status: 200, json: async () => ({
      sources: [{label: sourceLabel, compatibility: "sds200"}],
    })} : {ok: false, status: 404};
  }
  if (url === COMPARE) return new Promise((resolve) => { resolveComparison = resolve; });
  if (url === EXPORT) return {ok: false, status: failureStatus, json: async () => ({
    detail: failureStatus === 401 ? "Authentication is required."
      : `Export failed ${failureStatus}.`,
  })};
  if (url === PREVIEW) return {ok: true, status: 201, json: async () => ({
    protocol: "sdsctl.favorites-profile-preview", version: 1,
    preview: summary(true, 0, false),
  })};
  if (url.endsWith("/revisions/0/nodes")) return {ok: true, status: 200, json: async () => ({
    protocol: "sdsctl.favorites-profile-preview", version: 1,
    workspace_id: "workspace_preview_identifier_000001", revision: 0,
    nodes: [previewNode],
  })};
  if (url === DRAFT) {
    if (scenario === "open" && !openFailureSeen) {
      openFailureSeen = true;
      return {ok: false, status: failureStatus, json: async () => ({
        detail: `Open draft failed ${failureStatus}.`,
      })};
    }
    return {ok: true, status: 200, json: async () => ({
      draft: summary(false, 1, true),
      nodes: [previewNode],
      channel_service_types: {"1": "Law Dispatch"},
    })};
  }
  if (url === `${DRAFT}/${WORKSPACE}/review`) return {ok: true, status: 200, json: async () => ({
    review: {
      workspace_id: WORKSPACE, revision: 1, blocked: false,
      confirmation_token: TOKEN,
      edits: [{
        operation: "rename", kind: "conventional_channel",
        parents: ["Portable", "System", "Department"],
        before: "Dispatch", after: "Primary Dispatch",
      }],
    },
  })};
  if (url === `${DRAFT}/${WORKSPACE}/save`) {
    draftFailureSeen = true;
    return {
      ok: false,
      status: failureStatus,
      json: async () => ({detail: failureStatus === 401
        ? "Authentication is required." : "Favorites draft is unavailable."}),
    };
  }
  throw new Error(`unexpected endpoint ${url}`);
};

eval(source);

async function verifyComparison() {
  const button = nodes["favorites-ftp-compare-revision"];
  const message = nodes["favorites-ftp-compare-status"];
  document.hasFocus = () => true;
  if (button.disabled || nodes["favorites-ftp-compare-tools"].hidden) {
    throw new Error("comparison was unavailable");
  }
  button.focus();
  button.listeners.click();
  if (!button.disabled || !resolveComparison) throw new Error("comparison was not pending");
  body.focus(); // The browser blurs the disabled button while the request runs.
  const movedTo = nodes[failureStatus === 401
    ? "favorites-profiles-refresh" : "favorites-hierarchy-search"];
  if (scenario === "compare-moved") movedTo.focus();

  const ok = failureStatus === 200;
  resolveComparison({
    ok,
    status: failureStatus,
    json: async () => ({
      source_label: sourceLabel, profile_id: profile.profile_id, profile_revision: 1,
      exact_match: true, catalog_changed: false, added_files: 0, changed_files: 0,
      scanner_only_files: 0,
    }),
  });
  await settle();
  const results = requests.filter(({url}) => url === COMPARE);
  if (results.length !== 1) throw new Error(`comparison request count ${results.length}`);
  const request = JSON.parse(results[0].options.body);
  if (request.profile_id !== profile.profile_id || request.profile_revision !== 1
      || request.source_label !== sourceLabel) {
    throw new Error("comparison lost the selected saved revision");
  }

  const signIn = nodes["favorites-sign-in"];
  if (failureStatus === 401) {
    if (document.documentElement.dataset.workspaceState !== "profiles-login-required"
        || nodes["favorites-selection-state"].textContent !== "Sign in required"
        || nodes["favorites-selected-name"].textContent !== "Profile summary"
        || nodes["favorites-metric-revision"].textContent !== "—"
        || !button.disabled || !nodes["favorites-ftp-compare-tools"].hidden
        || signIn.hidden || message.textContent !== "") {
      throw new Error("expired comparison did not use the existing sign-in state");
    }
    const target = scenario === "compare-moved" ? movedTo : signIn;
    if (document.activeElement !== target) {
      throw new Error("expired comparison did not preserve expected keyboard focus");
    }
    if (requests.filter(({url}) => url === PROFILE).length !== 1) {
      throw new Error("expired comparison unexpectedly reloaded the profile list");
    }
    return;
  }
  const expectedMessage = ok ? "Revision 1 exactly matches desk-sds200."
    : failureStatus === 403 ? "Sign in as an operator to compare Favorites."
    : "The Favorites reader is temporarily unavailable.";
  if (button.disabled || message.textContent !== expectedMessage) {
    throw new Error("comparison did not report the result or re-enable the action");
  }
  if (document.documentElement.dataset.workspaceState !== "preview-ready" || !signIn.hidden) {
    throw new Error("ordinary comparison outcome changed profile recovery");
  }
  const expectedFocus = scenario === "compare-moved" ? movedTo : button;
  if (document.activeElement !== expectedFocus) {
    throw new Error("comparison did not preserve expected keyboard focus");
  }
}

async function verify() {
  await settle();
  if (comparing) {
    await verifyComparison();
    return;
  }
  if (document.documentElement.dataset.workspaceState !== "preview-ready") {
    throw new Error("initial profile preview did not load");
  }
  const edit = Object.fromEntries(editNames.map((name) => [name, nodes[`favorites-${name}`]]));
  if (edit["open-draft"].disabled) throw new Error("profile was not editable");
  if (scenario === "export") {
    edit["export-revision"].focus();
    edit["export-revision"].listeners.click();
    document.activeElement = body; // The browser blurs the disabled button while the request runs.
    await settle();
    const exports = requests.filter(({url}) => url === EXPORT);
    if (exports.length !== 1) throw new Error(`export request count ${exports.length}`);
    const exportBody = JSON.parse(exports[0].options.body);
    if (exportBody.profile_id !== profile.profile_id || exportBody.profile_revision !== 1) {
      throw new Error("export request lost its exact saved revision");
    }
    if (failureStatus === 401) {
      if (document.documentElement.dataset.workspaceState !== "profiles-login-required"
          || nodes["favorites-selection-state"].textContent !== "Sign in required"
          || nodes["favorites-source-state"].textContent !== "Sign in to view saved profiles."
          || nodes["favorites-selected-name"].textContent !== "Profile summary"
          || nodes["favorites-metric-revision"].textContent !== "—"
          || nodes["favorites-sign-in"].hidden || !edit["export-revision"].disabled
          || document.activeElement !== nodes["favorites-sign-in"]
          || edit["export-status"].textContent !== "Authentication is required.") {
        throw new Error("expired export did not use the existing sign-in state");
      }
    } else if (document.documentElement.dataset.workspaceState !== "preview-ready"
        || nodes["favorites-selected-name"].textContent !== "Portable"
        || !nodes["favorites-sign-in"].hidden || edit["export-revision"].disabled
        || edit["export-status"].textContent !== `Export failed ${failureStatus}.`) {
      throw new Error("ordinary export failure changed profile recovery");
    } else if (document.activeElement !== edit["export-revision"]) {
      throw new Error("ordinary export failure lost keyboard focus");
    }
    return;
  }
  edit["open-draft"].listeners.click();
  await settle();
  if (scenario === "open") {
    const opens = requests.filter(({url}) => url === DRAFT);
    if (opens.length !== 1) throw new Error(`open request count ${opens.length}`);
    if (requests.filter(({url}) => url === PROFILE).length !== 1) {
      throw new Error("failed open unexpectedly reloaded the profile list");
    }
    const openBody = JSON.parse(opens[0].options.body);
    if (openBody.profile_id !== profile.profile_id || openBody.profile_revision !== 1) {
      throw new Error("open request lost its exact saved revision");
    }
    if (requests.some(({url}) => url.startsWith(`${DRAFT}/`))) {
      throw new Error("failed open requested another draft endpoint");
    }
    if (requests.some(({options}) => options.body?.includes(TOKEN))) {
      throw new Error("open failure sent or retained a confirmation token");
    }
    if (!edit["save-draft"].hidden || !edit["review-draft"].hidden
        || !edit["discard-draft"].hidden || !edit["reload-draft"].hidden
        || !edit["undo-draft"].hidden || !edit["entry-form"].hidden
        || !edit["review-summary"].hidden || edit["review-state"].textContent !== "Not reviewed") {
      throw new Error("failed open created local draft or confirmation state");
    }
    if (edit["open-draft"].hidden) throw new Error("edit profile control stayed hidden");
    if (failureStatus === 401) {
      if (document.documentElement.dataset.workspaceState !== "profiles-login-required"
          || nodes["favorites-selection-state"].textContent !== "Sign in required"
          || nodes["favorites-source-state"].textContent !== "Sign in to view saved profiles."
          || nodes["favorites-selected-name"].textContent !== "Profile summary"
          || nodes["favorites-metric-revision"].textContent !== "—"
          || nodes["favorites-sign-in"].hidden || !edit["open-draft"].disabled
          || document.activeElement !== nodes["favorites-sign-in"]
          || edit["edit-status"].textContent !== "") {
        throw new Error("expired open did not use the existing sign-in state");
      }
    } else if (document.documentElement.dataset.workspaceState !== "preview-ready"
        || nodes["favorites-selected-name"].textContent !== "Portable"
        || !nodes["favorites-sign-in"].hidden || edit["open-draft"].disabled
        || edit["edit-status"].textContent !== `Open draft failed ${failureStatus}.`) {
      throw new Error("ordinary open failure changed profile recovery");
    }
    return;
  }
  if (edit["review-draft"].hidden || edit["review-draft"].disabled) {
    throw new Error("dirty draft was not ready for review");
  }
  edit["review-draft"].listeners.click();
  await settle();
  if (edit["save-draft"].hidden || edit["save-draft"].disabled) {
    throw new Error("reviewed draft was not ready to save");
  }
  edit["save-draft"].listeners.click();
  await settle();

  const saves = requests.filter(({url}) => url === `${DRAFT}/${WORKSPACE}/save`);
  if (saves.length !== 1) throw new Error(`save request count ${saves.length}`);
  const saveBody = JSON.parse(saves[0].options.body);
  if (saveBody.confirmation_token !== TOKEN || saveBody.revision !== 1) {
    throw new Error("save request lost its exact review authority");
  }
  const tokenRequests = requests.filter(({options}) => options.body?.includes(TOKEN));
  if (tokenRequests.length !== 1 || tokenRequests[0] !== saves[0]) {
    throw new Error("confirmation token was retained or replayed");
  }
  if (!edit["save-draft"].hidden || !edit["review-draft"].hidden
      || !edit["discard-draft"].hidden || !edit["entry-form"].hidden
      || !edit["review-summary"].hidden || edit["review-state"].textContent !== "Not reviewed") {
    throw new Error("failed draft retained local edit or confirmation state");
  }
  if (edit["open-draft"].hidden) throw new Error("edit profile control stayed hidden");

  const expected = failureStatus === 401
    ? "This draft cannot be resumed after session expiry. Sign in again, reopen the saved "
      + "profile, and check its current revision before making more changes."
    : "The draft is unavailable. Check the current profile revision.";
  if (edit["edit-status"].textContent !== expected) throw new Error("draft recovery message");
  if (failureStatus === 401) {
    if (document.documentElement.dataset.workspaceState !== "profiles-login-required"
        || nodes["favorites-sign-in"].hidden || !edit["open-draft"].disabled) {
      throw new Error("expired draft did not expose sign-in and disable editing");
    }
  } else if (document.documentElement.dataset.workspaceState !== "preview-ready"
      || !nodes["favorites-sign-in"].hidden || edit["open-draft"].disabled) {
    throw new Error("missing draft did not preserve ordinary profile recovery");
  }
}
verify().catch((error) => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
"""
    harness = (
        harness.replace("__SOURCE__", repr(source))
        .replace("__SCENARIO__", repr(scenario))
        .replace("__FAILURE_STATUS__", str(failure_status))
    )
    result = subprocess.run(
        ["node", "--input-type=commonjs", "--eval", harness],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
@pytest.mark.parametrize("view_change", ["history", "filter", "none"])
def test_configured_import_respects_view_selection_during_read(view_change: str) -> None:
    harness = _DRAFT_WORKSPACE_HARNESS + r"""
const viewChange = __VIEW_CHANGE__;
const old = {...profile, name: "Original", compatibility: "sds100", revision: 2, revision_count: 2};
const added = {...profile, name: "New copy", profile_id: "profile_identifier_000000000002"};
const imports = "api/v1/favorites/ftp-profile-imports";
const good = (payload, status = 200) => ({ok: true, status, json: async () => payload});
const protocol = "sdsctl.favorites-profile-preview";
const save = "house-sds200";
let finishImport;
let imported = false;
global.fetch = async (url, options = {}) => {
  requests.push({url, options});
  if (url === PROFILE) return good({
    protocol: "sdsctl.favorites-profiles", version: 1, profiles: imported ? [old, added] : [old],
  });
  if (url === FTP) return good({sources: [{label: save, compatibility: "sds200"}]});
  if (url === imports) return new Promise(resolve => {
    finishImport = () => { imported = true; resolve(good(added, 201)); };
  });
  if (url === PREVIEW || url === PREVIEW + "/history") {
    const {profile_id, profile_revision} = JSON.parse(options.body);
    const preview = {
      ...summary(true, 0, false), source_label: profile_id, source_revision: profile_revision,
    };
    const history = url.endsWith("/history")
      ? {profile: {...old, revision: 1, revision_count: 1}} : {};
    return good({protocol, version: 1, preview, ...history}, 201);
  }
  if (url.endsWith("/revisions/0/nodes")) return good({
    protocol, version: 1, workspace_id: summary(true, 0, false).workspace_id,
    revision: 0, nodes: [previewNode],
  });
  throw new Error(`unexpected endpoint ${url}`);
};
eval(source);

async function verify() {
  await settle();
  const model = nodes["favorites-compatibility-filter"];
  const status = nodes["favorites-ftp-import-status"];
  nodes["favorites-ftp-import-name"].value = added.name;
  const importAction = nodes["favorites-ftp-import-form"].listeners.submit({preventDefault() {}});
  await settle();
  if (!finishImport || model.disabled) throw new Error("Expected browsing during the read");
  if (viewChange !== "none") {
    model.value = "sds100";
    model.listeners.change();
  }
  if (viewChange === "history") {
    nodes["favorites-history-revision"].value = "1";
    nodes["favorites-history-form"].listeners.submit({preventDefault() {}});
    await settle();
  }
  finishImport();
  await importAction;
  await settle();
  const expected = {
    history: ["Original", "Revision 1", "sds100"],
    filter: ["Original", "Revision 2", "sds100"],
    none: ["New copy", "Revision 1", "all"],
  };
  const final = [nodes["favorites-selected-name"].textContent,
    nodes["favorites-selected-revision"].textContent, model.value];
  if (JSON.stringify(final) !== JSON.stringify(expected[viewChange])) {
    const actual = JSON.stringify(final);
    throw new Error(`Configured import replaced the newer Favorites view: ${actual}`);
  }
  if (status.textContent !== "Imported New copy as revision 1."
      || requests.filter(({url}) => url === imports).length !== 1) {
    throw new Error("Expected one successful, confirmed scanner import");
  }
}
verify().catch(error => { console.error(error.stack || error.message); process.exitCode = 1; });
"""
    harness = harness.replace("__SOURCE__", repr(_text("favorites-profiles.js")))
    harness = harness.replace("__VIEW_CHANGE__", repr(view_change))
    result = subprocess.run(
        ["node", "--input-type=commonjs", "--eval", harness],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
@pytest.mark.parametrize("discovery", ["cached", "pending-headers", "pending-body"])
def test_configured_source_retires_when_profile_preview_requires_sign_in(discovery: str) -> None:
    harness = _DRAFT_WORKSPACE_HARNESS + r"""
const discovery = __DISCOVERY__;
const first = {...profile, name: "Scanner A"};
const second = {...profile, name: "Scanner B", profile_id: "profile_identifier_000000000002"};
const current = {...second, revision: 2, revision_count: 2};
const protocol = "sdsctl.favorites-profile-preview";
const good = (payload, status = 200) => ({ok: true, status, json: async () => payload});
const configured = label => ({sources: [{label, compatibility: "sds200"}]});
const form = nodes["favorites-ftp-import-form"];
const sourcePicker = nodes["favorites-ftp-import-source"];
form.elements = [sourcePicker, nodes["favorites-ftp-import-name"]];
const list = nodes["favorites-profile-select"];
const refresh = nodes["favorites-profiles-refresh"];
const signIn = nodes["favorites-sign-in"];
const tools = nodes["favorites-ftp-import-tools"];
let authenticated = true;
let recovered = false;
let completeOldRead;
let oldSignal;
let sourceReads = 0;
let unexpected;
global.fetch = async (url, options = {}) => {
  requests.push({url, options});
  if (url === PROFILE) return good({
    protocol: "sdsctl.favorites-profiles", version: 1,
    profiles: recovered ? [current, first] : [first, second],
  });
  if (url === FTP) {
    sourceReads += 1;
    if (sourceReads === 2) return good(configured("current-sds200"));
    oldSignal = options.signal;
    if (discovery === "pending-headers") return new Promise(resolve => {
      completeOldRead = () => resolve(good(configured("retired-sds200")));
    });
    if (discovery === "pending-body") return {
      ok: true,
      json: () => new Promise(resolve => {
        completeOldRead = () => resolve(configured("retired-sds200"));
      }),
    };
    return good(configured("retired-sds200"));
  }
  if (url === PREVIEW) {
    if (!authenticated) return {ok: false, status: 401};
    const {profile_id, profile_revision} = JSON.parse(options.body);
    return good({protocol, version: 1, preview: {
      ...summary(true, 0, false), source_label: profile_id, source_revision: profile_revision,
    }}, 201);
  }
  if (url === `${PREVIEW}/${summary(true, 0, false).workspace_id}/revisions/0/nodes`) {
    return good({
      protocol, version: 1, workspace_id: summary(true, 0, false).workspace_id,
      revision: 0, nodes: [previewNode],
    });
  }
  unexpected = url;
  throw new Error(`Unexpected Favorites route ${url}`);
};
eval(source);

async function verify() {
  await settle();
  if (nodes["favorites-selected-name"].textContent !== first.name
      || sourceReads !== 1
      || (discovery === "cached" ? tools.hidden || sourcePicker.value !== "retired-sds200"
        : !tools.hidden || typeof completeOldRead !== "function")) {
    throw new Error("Synthetic source and profile did not reach the expected starting state");
  }

  // Another tab changes the shared session before this tab opens Scanner B.
  authenticated = false;
  list.value = "1";
  list.listeners.change();
  await settle();
  const state = document.documentElement.dataset.workspaceState;
  if (state !== "profiles-login-required" || signIn.hidden) {
    throw new Error("Expected the authoritative profile preview to require sign-in");
  }
  if (!tools.hidden || sourcePicker.options.length !== 0
      || form.elements.some(element => !element.disabled)) {
    throw new Error("Profile expiry retained the retired configured source");
  }

  authenticated = true;
  recovered = true;
  refresh.listeners.click();
  await settle();
  if (sourceReads !== 2 || tools.hidden || sourcePicker.value !== "current-sds200") {
    throw new Error("The retired discovery blocked a fresh configured-source read");
  }
  if (completeOldRead) {
    if (!oldSignal?.aborted) throw new Error("Obsolete source discovery was not cancelled");
    completeOldRead();
    await settle();
  }
  if (tools.hidden || sourcePicker.value !== "current-sds200" || sourcePicker.options.length !== 1
      || sourcePicker.options[0].value !== "current-sds200"
      || form.elements.some(element => element.disabled)) {
    throw new Error("An obsolete discovery replaced the freshly authorized configured source");
  }
  const previews = requests.filter(({url}) => url === PREVIEW)
    .map(({options}) => JSON.parse(options.body));
  const expectedPreviews = [
    {profile_id: first.profile_id, profile_revision: 1},
    {profile_id: second.profile_id, profile_revision: 1},
    {profile_id: current.profile_id, profile_revision: 2},
  ];
  if (!signIn.hidden || list.value !== "0"
      || nodes["favorites-selected-name"].textContent !== current.name
      || nodes["favorites-selected-revision"].textContent !== "Revision 2"
      || JSON.stringify(previews) !== JSON.stringify(expectedPreviews)
      || requests.filter(({url}) => url === PROFILE).length !== 2 || unexpected) {
    throw new Error("Reauthentication did not open the selected profile’s current revision");
  }
}
verify().catch(error => { console.error(error.stack || error.message); process.exitCode = 1; });
"""
    harness = harness.replace("__SOURCE__", repr(_text("favorites-profiles.js"))).replace(
        "__DISCOVERY__", repr(discovery),
    )
    result = subprocess.run(
        ["node", "--input-type=commonjs", "--eval", harness],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
@pytest.mark.parametrize(
    ("list_status", "move_focus"),
    [
        pytest.param(401, False, id="expired-after-save"),
        pytest.param(401, True, id="expiry-preserves-moved-focus"),
        pytest.param(503, False, id="unavailable-after-save"),
    ],
)
def test_confirmed_copied_import_guides_next_profile_read(
    list_status: int,
    move_focus: bool,
) -> None:
    harness = _DRAFT_WORKSPACE_HARNESS + r"""
const IMPORT = "api/v1/favorites/profile-imports";
const listStatus = __STATUS__;
const moveFocus = __MOVE_FOCUS__;
const imported = {...profile, profile_id: "profile_identifier_000000000002",
  name: "Synthetic restored copy", compatibility: "sds100"};
let saved = false;
let releaseList;
let faults = 0;
global.FileReader = class {
  readAsDataURL(file) {
    this.result = "data:application/octet-stream;base64," + file.content;
    queueMicrotask(() => this.onload());
  }
};
global.fetch = async (url, options = {}) => {
  requests.push({url, options});
  if (url === IMPORT) {
    if (saved) throw new Error("confirmed copy was submitted again");
    saved = true;
    return {ok: true, status: 201, json: async () => imported};
  }
  if (url === PROFILE) {
    if (saved && faults === 0) {
      faults += 1;
      return new Promise((resolve) => { releaseList = resolve; });
    }
    return {ok: true, status: 200, json: async () => ({
      protocol: "sdsctl.favorites-profiles", version: 1,
      profiles: saved ? [profile, imported] : [profile],
    })};
  }
  if (url === FTP) return {ok: false, status: 404};
  if (url === PREVIEW) return {ok: true, status: 201, json: async () => ({
    protocol: "sdsctl.favorites-profile-preview", version: 1,
    preview: {...summary(true, 0, false), source_label: JSON.parse(options.body).profile_id},
  })};
  if (url.endsWith("/revisions/0/nodes")) return {ok: true, status: 200, json: async () => ({
    protocol: "sdsctl.favorites-profile-preview", version: 1,
    workspace_id: "workspace_preview_identifier_000001", revision: 0, nodes: [previewNode],
  })};
  throw new Error(`unexpected endpoint ${url}`);
};
eval(source);

async function verify() {
  await settle();
  const form = nodes["favorites-import-form"];
  const input = nodes["favorites-import-files"];
  const notice = nodes["favorites-import-status"];
  const signIn = nodes["favorites-sign-in"];
  const refresh = nodes["favorites-profiles-refresh"];
  const movedTo = new FakeSelect();
  nodes["favorites-appearance-select"] = movedTo;
  input.files = [{name: "f_list.cfg", size: 1, content: "YQ=="}];
  nodes["favorites-import-name"].value = imported.name;
  nodes["favorites-import-model"].value = imported.compatibility;
  form.elements = [input];
  form.contains = (node) => node === input;
  input.focus();
  const submitted = form.listeners.submit({preventDefault() {}});
  await settle();
  if (!saved || !releaseList || !input.disabled) throw new Error("automatic refresh was not held");
  (moveFocus ? movedTo : body).focus();
  releaseList({ok: false, status: listStatus});
  await submitted;
  const expired = listStatus === 401;
  const expected = `Imported ${imported.name} as revision 1. `
    + (expired ? "Sign in again to view it." : "Refresh profiles to locate it.");
  if (notice.textContent !== expected) throw new Error(`import notice: ${notice.textContent}`);
  const recoveryFocus = expired ? signIn : notice;
  const expectedFocus = moveFocus ? movedTo : recoveryFocus;
  if (signIn.hidden === expired || document.activeElement !== expectedFocus) {
    throw new Error("sign-in or keyboard recovery did not match the read result");
  }
  refresh.listeners.click();
  await settle();
  if (nodes["favorites-selected-name"].textContent !== imported.name
      || nodes["favorites-selected-revision"].textContent !== "Revision 1"
      || !signIn.hidden || requests.filter(({url}) => url === IMPORT).length !== 1) {
    throw new Error("successful manual refresh did not open the one confirmed copy");
  }
}
verify().catch((error) => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
"""
    harness = (
        harness.replace("__SOURCE__", repr(_text("favorites-profiles.js")))
        .replace("__STATUS__", str(list_status))
        .replace("__MOVE_FOCUS__", "true" if move_focus else "false")
    )
    result = subprocess.run(
        ["node", "--input-type=commonjs", "--eval", harness],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
@pytest.mark.parametrize(
    ("operation", "pending_query"),
    [
        pytest.param("create-channel", "Weather", id="create-newer-query"),
        pytest.param("create-channel", None, id="create-unchanged-query"),
        pytest.param("rename", "Weather", id="rename-newer-query"),
        pytest.param("rename", None, id="rename-unchanged-query"),
        pytest.param("rename", "Updated", id="rename-query-matches-new-label"),
        pytest.param("rename", "Library", id="rename-query-still-empty-with-appearance-focus"),
    ],
)
def test_draft_entry_only_preserves_a_search_changed_while_pending(
    operation: str,
    pending_query: str | None,
) -> None:
    harness = _DRAFT_WORKSPACE_HARNESS + r"""
const pendingQuery = __PENDING_QUERY__;
const changeSearch = pendingQuery !== null;
const operation = __OPERATION__;
const creating = operation === "create-channel";
const system = {
  ...previewNode,
  node_id: "node_identifier_000000000002",
  parent_node_id: previewNode.node_id,
  kind: "conventional_system",
  name: "Local System",
  child_count: 2,
};
const dispatch = {
  ...previewNode,
  node_id: "node_identifier_000000000003",
  parent_node_id: system.node_id,
  kind: "conventional_department",
  name: "Dispatch Department",
  can_create_channel: true,
  operations: {...previewNode.operations, rename: true},
};
const weather = {...dispatch, node_id: "node_identifier_000000000004", name: "Weather Department"};
const channel = {
  ...previewNode,
  node_id: "node_identifier_000000000005",
  parent_node_id: dispatch.node_id,
  kind: "conventional_channel",
  name: "New Dispatch",
};
const editedName = creating ? channel.name : "Updated Dispatch Department";
const draftPayload = (dirty) => ({
  draft: summary(false, dirty ? 1 : 0, dirty),
  nodes: [{...previewNode, list_file: "f_000001.hpd", child_count: 1}, system,
    {...dispatch,
      name: dirty && !creating ? editedName : dispatch.name,
      child_count: dirty && creating ? 1 : 0,
    }, weather, ...(dirty && creating ? [channel] : [])],
  channel_service_types: {"1": "Law Dispatch"},
});
const mutate = `${DRAFT}/${WORKSPACE}/${operation}`;
const success = (payload) => ({ok: true, status: 200, json: async () => payload});
let completeMutation;
global.fetch = async (url, options = {}) => {
  requests.push({url, options});
  if (url === PROFILE) {
    return success({protocol: "sdsctl.favorites-profiles", version: 1, profiles: [profile]});
  }
  if (url === FTP) return {ok: false, status: 404};
  if (url === PREVIEW) {
    return {...success({protocol: "sdsctl.favorites-profile-preview", version: 1,
      preview: summary(true, 0, false)}), status: 201};
  }
  if (url.endsWith("/revisions/0/nodes")) return success({
    protocol: "sdsctl.favorites-profile-preview", version: 1,
    workspace_id: summary(true, 0, false).workspace_id, revision: 0, nodes: [previewNode],
  });
  if (url === DRAFT) return success(draftPayload(false));
  if (url === mutate) {
    return new Promise((resolve) => {
      completeMutation = () => resolve(success(draftPayload(true)));
    });
  }
  throw new Error(`unexpected endpoint ${url}`);
};

const appearance = new FakeSelect();
nodes["favorites-appearance-select"] = appearance;
eval(source);
const hierarchy = nodes["favorites-hierarchy"];
const search = nodes["favorites-hierarchy-search"];
const matches = nodes["favorites-hierarchy-results"];
const noMatchNotice = () => hierarchy.children.find(
  (item) => item.children.includes("No matching names"),
);
const edit = Object.fromEntries(editNames.map((name) => [name, nodes[`favorites-${name}`]]));
const rowFor = (name) => hierarchy.children.find((row) =>
  row.querySelector(".edit-entry")?.attributes["aria-label"]?.startsWith(`Edit ${name}`));
const setSearch = (value) => {
  search.value = value;
  search.listeners.input();
};

async function verify() {
  await settle();
  edit["open-draft"].listeners.click();
  await settle();
  rowFor(dispatch.name).querySelector(".edit-entry").listeners.click();
  if (edit["entry-operation"].value !== "create-channel") {
    throw new Error("Create was not available");
  }
  if (creating) {
    edit["channel-value"].value = "155.125001";
    edit["new-channel-service-type"].value = "1";
    edit["new-channel-service-type"].listeners.change();
  } else {
    edit["entry-operation"].value = operation;
    edit["entry-operation"].listeners.change();
  }
  edit["entry-name"].value = editedName;
  setSearch("Dispatch");
  if (edit["entry-apply"].disabled || !rowFor(weather.name).hidden) {
    throw new Error("Draft entry setup");
  }
  edit["entry-apply"].focus();
  edit["entry-form"].listeners.submit({preventDefault() {}});
  await settle();
  if (!completeMutation || search.disabled || !edit["entry-apply"].disabled
      || !edit["review-draft"].disabled) {
    throw new Error("Expected editable search during a pending draft change");
  }
  for (const department of [dispatch, weather]) {
    if (!rowFor(department.name).querySelector(".edit-entry").disabled) {
      throw new Error("Hierarchy Edit must be disabled during pending Create");
    }
  }
  const matchesRenamedLabel = pendingQuery === "Updated";
  const queryStaysEmpty = pendingQuery === "Library";
  const noMatchBefore = matchesRenamedLabel || queryStaysEmpty;
  if (changeSearch) {
    search.focus();
    setSearch(pendingQuery);
  }
  if (queryStaysEmpty) appearance.focus();
  if (rowFor(dispatch.name).hidden !== changeSearch
      || rowFor(weather.name).hidden !== (pendingQuery !== "Weather")
      || matches.textContent !== (noMatchBefore ? "0 matches" : "1 match")
      || noMatchNotice().hidden === noMatchBefore) {
    throw new Error("Search did not filter while the draft change was pending");
  }
  completeMutation();
  await settle();
  const expectedSearch = pendingQuery ?? "";
  if (search.value !== expectedSearch) {
    throw new Error(changeSearch
      ? `${operation} completion cleared a newer hierarchy search`
      : `${operation} completion retained an unchanged hierarchy search`);
  }
  const updatedDispatch = rowFor(creating ? dispatch.name : editedName);
  if (updatedDispatch.hidden !== (pendingQuery === "Weather" || queryStaysEmpty)
      || rowFor(weather.name).hidden !== (matchesRenamedLabel || queryStaysEmpty)
      || matches.textContent !== (queryStaysEmpty ? "0 matches" : changeSearch ? "1 match" : "")
      || noMatchNotice().hidden === queryStaysEmpty) {
    throw new Error("The draft change did not render the expected hierarchy filter");
  }
  if (changeSearch && document.activeElement !== (queryStaysEmpty ? appearance : search)) {
    throw new Error("The draft change moved deliberately chosen hierarchy search focus");
  }
  if (queryStaysEmpty) {
    const requestCount = requests.length;
    setSearch("");
    if (updatedDispatch.hidden || rowFor(weather.name).hidden || !noMatchNotice().hidden
        || matches.textContent !== "" || requests.length !== requestCount) {
      throw new Error("Clearing the query did not reveal the renamed row without a request");
    }
  }
  if (edit["review-draft"].disabled || !edit["entry-form"].hidden) {
    throw new Error("The draft change did not finish");
  }
  for (const row of [updatedDispatch, rowFor(weather.name)]) {
    if (row.querySelector(".edit-entry").disabled) {
      throw new Error("Hierarchy Edit must be enabled after Create");
    }
  }
  const writes = requests.filter(({options}) => options.method === "POST").map(({url}) => url);
  if (JSON.stringify(writes) !== JSON.stringify([PREVIEW, DRAFT, mutate])) {
    throw new Error("The draft change unexpectedly sent another request");
  }
  const sent = JSON.parse(requests.find(({url}) => url === mutate).options.body);
  if (sent.revision !== 0 || sent.node_id !== dispatch.node_id || sent.name !== editedName) {
    throw new Error("Search changed the pending draft destination or name");
  }
  if (creating ? (sent.value !== "155.125001" || sent.service_type !== "1")
      : Object.hasOwn(sent, "value") || Object.hasOwn(sent, "service_type")) {
    throw new Error("Search changed which fields the draft request submitted");
  }
}
verify().catch((error) => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
"""
    harness = (
        harness.replace("__SOURCE__", repr(_text("favorites-profiles.js")))
        .replace("__PENDING_QUERY__", repr(pending_query) if pending_query is not None else "null")
        .replace("__OPERATION__", repr(operation))
    )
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
