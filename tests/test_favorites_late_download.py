"""Check that an older ZIP denial cannot undo a newer authenticated Favorites view."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from sds200.favorites_profile_store import FavoritesProfileCompatibility, FavoritesProfileStore
from sds200.favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from sds200.web_dashboard import create_web_dashboard_app
from tests.test_favorites_profile_preview_http import (
    _CREATION_HEADERS,
    _EXPORT_PATH,
    _FIXTURE_ROOT,
    ORIGIN,
    PROFILE_ID,
    _authentication,
    _login,
)
from tests.test_favorites_web_assets import _DRAFT_WORKSPACE_HARNESS, _text

_LATE_DOWNLOAD = r"""
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const input = require("node:readline").createInterface({input: process.stdin});
const waiting = new Map();
let serial = 0;
let deliverDenial;
let deliverPreview;
let holdingReplacementPreview = false;
const delayedPreview = __DELAYED_PREVIEW__;
const request = (fields) => new Promise((resolve) => {
  const id = ++serial;
  waiting.set(id, resolve);
  process.stdout.write(JSON.stringify({id, ...fields}) + "\n");
});
input.on("line", (line) => {
  const item = JSON.parse(line);
  const resolve = waiting.get(item.id);
  assert.ok(resolve);
  waiting.delete(item.id);
  resolve(item);
});
const offers = [];
let archiveHash;
URL.createObjectURL = (blob) => {
  archiveHash = createHash("sha256").update(blob).digest("hex");
  return "blob:synthetic-favorites";
};
URL.revokeObjectURL = () => {};
FakeElement.prototype.click = function () {
  assert.equal(this.tagName, "A");
  offers.push({filename: this.download, sha256: archiveHash});
};
global.fetch = async (url, options = {}) => {
  const reply = await request({url, options});
  if (url === "api/v1/favorites/profile-exports" && reply.status === 401) {
    await new Promise((resolve) => { deliverDenial = resolve; });
  }
  if (holdingReplacementPreview && url === PREVIEW && options.method === "POST") {
    assert.equal(reply.status, 201);
    await new Promise((resolve) => { deliverPreview = resolve; });
  }
  return {
    ok: reply.status >= 200 && reply.status < 300,
    status: reply.status,
    headers: new Headers(reply.headers),
    json: async () => reply.payload,
    blob: async () => Buffer.from(reply.blob, "base64"),
  };
};
const selected = nodes["favorites-selected-revision"];
const notice = nodes["favorites-export-status"];
const saveZip = nodes["favorites-export-revision"];
const earlier = nodes["favorites-history-revision"];
const history = nodes["favorites-history-form"];
const current = nodes["favorites-history-current"];
const search = nodes["favorites-hierarchy-search"];
const signIn = nodes["favorites-sign-in"];
const state = () => document.documentElement.dataset.workspaceState;

async function until(predicate, message) {
  for (let attempts = 0; attempts < 150; attempts += 1) {
    if (predicate()) return;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error(message);
}
async function verify() {
  await until(() => state() === "preview-ready" && selected.textContent === "Revision 2",
    "Initial current preview did not load");
  earlier.value = "1";
  history.listeners.submit({preventDefault() {}, submitter: history.querySelector("button")});
  await until(() => state() === "preview-ready" && selected.textContent === "Revision 1",
    "Historical preview did not load");
  saveZip.focus();
  saveZip.listeners.click();
  body.focus();
  await until(() => deliverDenial && saveZip.disabled, "Expected an outstanding ZIP denial");

  await request({control: "sign-in-again"});
  holdingReplacementPreview = delayedPreview;
  current.focus();
  current.listeners.click();
  if (delayedPreview) {
    await until(() => deliverPreview && state() === "preview-loading",
      "Authenticated replacement preview was not pending");
  } else {
    await until(() => state() === "preview-ready" && selected.textContent === "Revision 2",
      "Freshly authenticated current preview did not load");
  }
  search.focus();
  deliverDenial();
  await until(() => !notice.textContent.startsWith("Preparing"), "Late result did not settle");
  assert.equal(state(), delayedPreview ? "preview-loading" : "preview-ready",
    "Earlier ZIP denial cleared the newer preview");
  assert.equal(signIn.hidden, true);
  assert.equal(document.activeElement, search, "Earlier ZIP denial stole Search focus");
  if (delayedPreview) {
    holdingReplacementPreview = false;
    deliverPreview();
    await until(() => state() === "preview-ready" && selected.textContent === "Revision 2",
      "Pending authenticated preview did not finish after the earlier denial");
  }
  assert.equal(nodes["favorites-profile-select"].disabled, false);
  assert.equal(selected.textContent, "Revision 2");
  assert.equal(signIn.hidden, true);
  assert.equal(document.activeElement, search, "Earlier ZIP denial stole Search focus");
  assert.equal(saveZip.disabled, false);
  assert.equal(notice.textContent, "Could not download Portable, revision 1.");
  assert.equal(offers.length, 0, "Navigation or the late denial retried the ZIP automatically");

  saveZip.focus();
  saveZip.listeners.click();
  body.focus();
  await until(() => offers.length === 1 && !saveZip.disabled, "Explicit ZIP did not finish");
  assert.equal(document.activeElement, saveZip);
  assert.equal(selected.textContent, "Revision 2");
  assert.equal(offers[0].filename, "favorites-Portable-sds100-r2-profile_identifier_000001.zip");
  const receipt = {visible_revision: selected.textContent, delayedPreview, offers};
  process.stdout.write(JSON.stringify({receipt}) + "\n");
}
eval(source);
verify().then(() => input.close(), (error) => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
  input.close();
});
"""


def _exercise_client(
    client: TestClient, catalog: bytes, current: bytes, delayed_preview: bool,
) -> tuple[dict, list[dict]]:
    program = (
        (_DRAFT_WORKSPACE_HARNESS + _LATE_DOWNLOAD)
        .replace("__SOURCE__", json.dumps(_text("favorites-profiles.js")))
        .replace("__DELAYED_PREVIEW__", json.dumps(delayed_preview))
    )
    exports: list[dict] = []
    receipt = None
    with subprocess.Popen(
        [shutil.which("node"), "--input-type=commonjs", "--eval", program],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as child:
        assert child.stdin is not None and child.stdout is not None and child.stderr is not None
        try:
            for line in child.stdout:
                packet = json.loads(line)
                if "receipt" in packet:
                    receipt = packet["receipt"]
                    continue
                if packet.get("control") == "sign-in-again":
                    assert [item["status"] for item in exports] == [401]
                    _login(client)
                    response = {"id": packet["id"], "status": 204}
                else:
                    options = packet["options"]
                    url = "/" + packet["url"]
                    assert url.startswith("/api/v1/favorites/")
                    assert not url.endswith((
                        "/save", "/profile-imports", "/create-channel",
                    ))
                    contents = options.get("body")
                    if url == _EXPORT_PATH and not exports:
                        client.cookies.clear()
                    result = client.request(
                        options.get("method", "GET"), url,
                        headers=_CREATION_HEADERS | options.get("headers", {}), content=contents,
                    )
                    response = {"id": packet["id"], "status": result.status_code,
                                "headers": dict(result.headers)}
                    if url == _EXPORT_PATH:
                        revision = 2 if exports else 1
                        assert json.loads(contents) == {
                            "profile_id": PROFILE_ID, "profile_revision": revision,
                        }
                        status = 200 if revision == 2 else 401
                        assert result.status_code == status
                        exports.append({"revision": revision, "status": status})
                    if result.headers.get("content-type") == "application/zip":
                        assert url == _EXPORT_PATH
                        with ZipFile(io.BytesIO(result.content)) as archive:
                            assert archive.read("favorites_lists/f_list.cfg") == catalog
                            assert archive.read("favorites_lists/f_000001.hpd") == current
                        response["blob"] = base64.b64encode(result.content).decode()
                        exports[-1]["sha256"] = hashlib.sha256(result.content).hexdigest()
                    else:
                        response["payload"] = result.json() if result.content else None
                child.stdin.write(json.dumps(response) + "\n")
                child.stdin.flush()
            assert child.wait(timeout=4) == 0, child.stderr.read()
        finally:
            if child.poll() is None:
                child.kill()
    assert receipt is not None
    return receipt, exports


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
@pytest.mark.parametrize(
    "delayed_preview", [False, True], ids=["preview-open", "preview-in-flight"],
)
def test_historical_zip_denial_preserves_a_new_authenticated_view(
    tmp_path: Path, delayed_preview: bool,
) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    newer = hpd.replace(b"Synthetic Channel\t", b"Current Channel\t", 1)
    assert newer != hpd
    historical = FavoritesStorageSnapshot(catalog, (FavoritesStorageDocument("f_000001.hpd", hpd),))
    latest = FavoritesStorageSnapshot(catalog, (FavoritesStorageDocument("f_000001.hpd", newer),))
    db = tmp_path / "profiles"
    with FavoritesProfileStore(db, token_factory=lambda: PROFILE_ID) as store:
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, historical)
        store.save_revision(PROFILE_ID, expected_revision=1, snapshot=latest)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Saved Favorites ZIP must not contact the daemon"),
            lan_authentication=_authentication(), favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client)
            result, wire = _exercise_client(client, catalog, newer, delayed_preview)

    with FavoritesProfileStore(db) as store:
        assert store.get_profile(PROFILE_ID).summary.revision == 2
        assert store.get_profile(PROFILE_ID).snapshot == latest
        assert store.get_profile(PROFILE_ID, revision=1).snapshot == historical
    assert [item["status"] for item in wire] == [401, 200]
    assert result["offers"][0]["sha256"] == wire[-1]["sha256"]
    print(json.dumps({"browser_fixture": result, "requests": wire}, sort_keys=True))
