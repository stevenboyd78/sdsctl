"""An in-flight Favorites profile refresh should also deduplicate source discovery."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sds200.favorites_profile_store import FavoritesProfileCompatibility, FavoritesProfileStore
from sds200.favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from tests.test_favorites_profile_preview_http import (
    _CREATION_HEADERS,
    _FIXTURE_ROOT,
    ORIGIN,
    PROFILE_ID,
    _ftp_app,
    _login,
)
from tests.test_favorites_web_assets import _DRAFT_WORKSPACE_HARNESS, _text

_REFRESH = r"""
const assert = require("node:assert/strict");
const input = require("node:readline").createInterface({input: process.stdin});
const replies = new Map();
let serial = 0;
let listed = 0;
let sources = 0;
let releaseList;
const request = (url, options) => new Promise((resolve) => {
  const id = ++serial;
  replies.set(id, resolve);
  process.stdout.write(JSON.stringify({id, url, options}) + "\n");
});
input.on("line", (line) => {
  const packet = JSON.parse(line);
  const resolve = replies.get(packet.id);
  assert.ok(resolve);
  replies.delete(packet.id);
  resolve(packet);
});
global.fetch = async (url, options = {}) => {
  const listNumber = url === PROFILE ? ++listed : 0;
  if (url === FTP) sources += 1;
  const response = await request(url, options);
  if (listNumber === 2) {
    assert.equal(response.status, 200);
    await new Promise((resolve) => { releaseList = resolve; });
  }
  return {
    ok: response.status >= 200 && response.status < 300,
    status: response.status,
    json: async () => response.payload,
  };
};

const refresh = nodes["favorites-profiles-refresh"];
const revision = nodes["favorites-selected-revision"];
const select = nodes["favorites-profile-select"];
const history = nodes["favorites-history-form"];
const historyInput = nodes["favorites-history-revision"];
const configured = nodes["favorites-ftp-import-tools"];
const sourceSelect = nodes["favorites-ftp-import-source"];
const state = () => document.documentElement.dataset.workspaceState;
const readyHistory = () => state() === "preview-ready" && revision.textContent === "Revision 1"
  && document.documentElement.dataset.revisionView === "history";
async function until(condition, message) {
  for (let attempt = 0; attempt < 150; attempt += 1) {
    if (condition()) return;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error(message);
}
async function verify() {
  await until(() => state() === "preview-ready" && revision.textContent === "Revision 2"
    && !configured.hidden && sourceSelect.value === "house-sds200", "Initial preview unavailable");
  historyInput.value = "1";
  history.listeners.submit({preventDefault() {}, submitter: history.querySelector("button")});
  await until(readyHistory, "Historical preview unavailable");
  refresh.focus();
  refresh.listeners.click();
  await until(() => releaseList && sources === 2 && !configured.hidden,
    "Configured source discovery did not complete while the profile list was held");
  assert.equal(state(), "profiles-loading");
  assert.equal(refresh.attributes["aria-disabled"], "true");

  refresh.listeners.click();
  assert.deepEqual({sources, formHidden: configured.hidden}, {sources: 2, formHidden: false},
    "A disabled Refresh started a second discovery and hid the configured scanner form");
  assert.equal(listed, 2, "A disabled Refresh started a second profile read");
  assert.equal(document.activeElement, refresh);

  releaseList();
  await until(() => readyHistory() && refresh.attributes["aria-disabled"] === "false",
    "Profile refresh did not restore the exact historical revision");
  assert.equal(select.disabled, false);
  assert.equal(document.activeElement, refresh);
  refresh.listeners.click();
  await until(() => readyHistory() && sources === 3 && !configured.hidden,
    "The next explicit Refresh did not rediscover profiles and source");
  assert.equal(listed, 3);
  assert.equal(document.activeElement, refresh);
  process.stdout.write(JSON.stringify({receipt: {listed, sources, revision: revision.textContent}})
    + "\n");
}
eval(source);
verify().then(() => input.close(), (error) => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
  input.close();
});
"""


def _browser_routes(client: TestClient) -> tuple[dict, list[tuple[str, int, int | None]]]:
    program = (_DRAFT_WORKSPACE_HARNESS + _REFRESH).replace(
        "__SOURCE__", json.dumps(_text("favorites-profiles.js")),
    )
    wire = []
    receipt = None
    with subprocess.Popen(
        [shutil.which("node"), "--input-type=commonjs", "--eval", program],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as child:
        assert child.stdin is not None and child.stdout is not None and child.stderr is not None
        try:
            for line in child.stdout:
                item = json.loads(line)
                if "receipt" in item:
                    receipt = item["receipt"]
                    continue
                url = "/" + item["url"]
                assert url.startswith("/api/v1/favorites/")
                options = item["options"]
                method = options.get("method", "GET")
                payload = options.get("body")
                if method == "POST":
                    assert url in (
                        "/api/v1/favorites/profile-previews",
                        "/api/v1/favorites/profile-previews/history",
                    )
                else:
                    assert method == "GET"
                result = client.request(
                    method, url, headers=_CREATION_HEADERS | options.get("headers", {}),
                    content=payload,
                )
                revision = json.loads(payload)["profile_revision"] if payload else None
                if revision is not None:
                    assert json.loads(payload)["profile_id"] == PROFILE_ID
                    assert result.status_code == 201
                else:
                    assert result.status_code == 200
                wire.append((url.removeprefix("/api/v1/favorites/"), result.status_code, revision))
                response = {
                    "id": item["id"], "status": result.status_code, "payload": result.json(),
                }
                child.stdin.write(json.dumps(response) + "\n")
                child.stdin.flush()
            assert child.wait(timeout=4) == 0, child.stderr.read()
        finally:
            if child.poll() is None:
                child.kill()
    assert receipt is not None
    return receipt, wire


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
def test_refresh_deduplicates_configured_source_during_profile_list_read(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    newer = hpd.replace(b"Synthetic Channel\t", b"Current Channel\t", 1)
    assert newer != hpd
    earlier = FavoritesStorageSnapshot(catalog, (FavoritesStorageDocument("f_000001.hpd", hpd),))
    latest = FavoritesStorageSnapshot(catalog, (FavoritesStorageDocument("f_000001.hpd", newer),))
    db = tmp_path / "profiles"

    def reject_source(*_args):
        pytest.fail("Refreshing Favorites discovery must not open a scanner connection")

    with FavoritesProfileStore(db, token_factory=lambda: PROFILE_ID) as store:
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS200, earlier)
        store.save_revision(PROFILE_ID, expected_revision=1, snapshot=latest)
        with TestClient(_ftp_app(store, reject_source), base_url=ORIGIN) as client:
            _login(client)
            receipt, wire = _browser_routes(client)

    with FavoritesProfileStore(db) as store:
        assert store.get_profile(PROFILE_ID, revision=1).snapshot == earlier
        assert store.get_profile(PROFILE_ID).snapshot == latest
        assert store.get_profile(PROFILE_ID).summary.revision == 2
    assert [revision for _, _, revision in wire if revision] == [2, 1, 1, 1]
    assert sum(path == "profiles" for path, _, _ in wire) == 3
    assert sum(path == "ftp-import-sources" for path, _, _ in wire) == 3
    normalized = {"browser_fixture": receipt, "preview_revisions": [2, 1, 1, 1]}
    print(json.dumps(normalized, sort_keys=True))
