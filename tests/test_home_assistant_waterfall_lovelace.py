from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from sds200.exceptions import SDS200Error
from sds200.home_assistant_lovelace import (
    HOME_ASSISTANT_LOVELACE_WATERFALL_CARD_FILENAME,
    HOME_ASSISTANT_LOVELACE_WATERFALL_CARD_RESOURCE_URL,
    install_home_assistant_lovelace_waterfall_card,
)
from sds200.home_assistant_themes import (
    built_in_home_assistant_theme_registry,
    read_built_in_home_assistant_theme_module,
)


def waterfall_target(tmp_path: Path) -> Path:
    return (
        tmp_path
        / "homeassistant"
        / "www"
        / "sds200"
        / HOME_ASSISTANT_LOVELACE_WATERFALL_CARD_FILENAME
    )


def waterfall_card_text() -> str:
    theme = built_in_home_assistant_theme_registry().require("waterfall")
    return read_built_in_home_assistant_theme_module(theme).decode("utf-8")


def run_waterfall_card_javascript(body: str) -> object:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for waterfall-card runtime validation.")

    harness = f"""
global.HTMLElement = class {{}};
global.CustomEvent = class {{}};
global.customElements = {{get: () => null, define: () => undefined}};
global.location = {{origin: "http://homeassistant.test", protocol: "http:"}};
global.document = {{cookie: ""}};
global.window = {{
  customCards: [],
  setInterval: () => 1,
  clearInterval: () => undefined,
  setTimeout,
  clearTimeout,
  requestAnimationFrame: (callback) => callback(),
  devicePixelRatio: 1,
}};
{waterfall_card_text()}
{body}
"""
    completed = subprocess.run(
        [node, "-e", harness],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_waterfall_card_resource_url_uses_home_assistant_local_path() -> None:
    assert (
        "/local/sds200/sds200-waterfall-card.js?v="
        + hashlib.sha256(waterfall_card_text().encode()).hexdigest()
    ) == HOME_ASSISTANT_LOVELACE_WATERFALL_CARD_RESOURCE_URL


def test_waterfall_card_packaged_asset_is_importable() -> None:
    text = waterfall_card_text()

    assert 'const SDS200_WATERFALL_CARD_TYPE = "sds200-waterfall-card";' in text
    assert 'const SDS200_WATERFALL_CARD_TAG = "sds200-waterfall-card";' in text
    assert "window.customCards" in text
    assert "customElements.define" in text
    assert 'name: "SDS200 Waterfall"' in text


def test_waterfall_canvas_refreshes_for_visible_effective_pixel_ratio_changes() -> None:
    result = run_waterfall_card_javascript(
        """
const card = Object.create(Sds200WaterfallCard.prototype);
card._config = requireWaterfallCardConfig({palette: "amber"});
card._intersecting = true;
card._paintedPixelRatio = 1;
let paints = 0;
card._schedulePaint = () => paints++;
const check = () => {
  const previous = paints;
  card._refreshCanvasAppearance();
  return paints > previous;
};

window.devicePixelRatio = 2;
const explicitPalette = check();
card._paintedPixelRatio = 2;
window.devicePixelRatio = 3;
const aboveRatioCap = check();
window.devicePixelRatio = 1.25;
document.hidden = true;
const hidden = check();
document.hidden = false;
card._intersecting = false;
const outsideViewport = check();
card._intersecting = true;
const visibleAgain = check();

card._paintedPixelRatio = 1.25;
card._config = requireWaterfallCardConfig({palette: "theme"});
card._paintedPalette = {background: "#000000"};
card._palette = () => ({background: "#ffffff"});
const themeColorChanged = check();
console.log(JSON.stringify({
  explicitPalette, aboveRatioCap, hidden, outsideViewport, visibleAgain, themeColorChanged,
}));
"""
    )
    assert result == {
        "explicitPalette": True,
        "aboveRatioCap": False,
        "hidden": False,
        "outsideViewport": False,
        "visibleAgain": True,
        "themeColorChanged": True,
    }


def test_waterfall_card_configuration_is_bounded_and_transport_free() -> None:
    result = run_waterfall_card_javascript(
        """
const accepted = requireWaterfallCardConfig({
  title: "  Dispatch  ",
  density: "tall",
  palette: "green",
  history: 240,
  history_mode: "duration",
  history_seconds: 60,
  show_scale: false,
  show_telemetry: true,
  show_pointer: true,
  start_paused: true,
  grid_options: {rows: "auto", columns: "full"},
});
const defaults = requireWaterfallCardConfig({});
const stub = Sds200WaterfallCard.getStubConfig();
const serializedHistories = ["60", "120", "240"].map(
  (history) => requireWaterfallCardConfig({history}).history,
);
const rejected = [];
for (const config of [
  {endpoint: "http://scanner.test"},
  {density: "fullscreen"},
  {palette: "custom"},
  {history: 1000000},
  {history: "60.0"},
  {history: " 60"},
  {history_mode: "minutes"},
  {history_seconds: 3600},
  {show_pointer: "yes"},
  {show_scale: "yes"},
]) {
  try {
    requireWaterfallCardConfig(config);
  } catch (error) {
    rejected.push(error.message);
  }
}
process.stdout.write(JSON.stringify({
  accepted,
  defaults,
  stub,
  serializedHistories,
  rejected,
}));
"""
    )

    assert result["accepted"] == {
        "title": "Dispatch",
        "density": "tall",
        "palette": "green",
        "history": 240,
        "history_mode": "duration",
        "history_seconds": 60,
        "show_scale": False,
        "show_telemetry": True,
        "show_pointer": True,
        "start_paused": True,
    }
    assert result["serializedHistories"] == [60, 120, 240]
    assert result["defaults"]["history_mode"] == "frames"
    assert result["defaults"]["history"] == 120
    assert result["defaults"]["history_seconds"] == 30
    assert result["defaults"]["show_pointer"] is False
    assert result["stub"]["history_mode"] == "duration"
    assert result["stub"]["history_seconds"] == 30
    assert result["stub"]["show_pointer"] is False
    assert len(result["rejected"]) == 10
    assert "not supported" in result["rejected"][0]
    assert 'history "60.0" is not supported' in result["rejected"][4]
    assert 'history " 60" is not supported' in result["rejected"][5]


def test_waterfall_frequency_context_tracks_visible_samples() -> None:
    result = run_waterfall_card_javascript(
        """
const card = Object.create(Sds200WaterfallCard.prototype);
card._lastSequence = null;
card._checkpoint = {};
card._history = [];
card._latestFrame = null;
card._paused = true;
card._config = {show_pointer: true};
card._historyPolicy = waterfallHistoryPolicy("frames", 120);
card._pointerRatio = 1;
card._frameTimes = [];
card._renderTelemetry = () => undefined;
card._schedulePaint = () => undefined;
card._scaleLower = {textContent: ""};
card._scaleCenter = {textContent: ""};
card._scaleUpper = {textContent: ""};
card._pointerReadout = {textContent: ""};

const initial = {
  lower_frequency: "9450000",
  center_frequency: "9490000",
  upper_frequency: "9520000",
  marker_frequency: "9490000",
  marker_position: "120",
};
const retuned = {
  lower_frequency: "8540000",
  center_frequency: "8550000",
  upper_frequency: "8560000",
  marker_frequency: "8550000",
  marker_position: "50",
};
const markerMoved = {...retuned, marker_frequency: "8555000", marker_position: "179"};
const invalid = {...retuned, lower_frequency: "broken"};
const records = [];
const displayedStatus = () => card._visibleWaterfallStatus
  ? card._visibleWaterfallStatus()
  : card._checkpoint.waterfall_status;
const snapshot = (status) => ({
  state: "running",
  gwf_poll_failures: 0,
  waterfall_status: status,
});
function publish(kind, payload) {
  card._applyRecord({
    protocol: SDS200_WATERFALL_PROTOCOL,
    version: SDS200_WATERFALL_VERSION,
    sequence: (card._lastSequence ?? 0) + 1,
    observed_at: "2026-01-02T03:04:05Z",
    kind,
    payload,
  });
  records.push({
    history: card._history.length,
    scale: card._scaleUpper.textContent,
    pointer: card._pointerReadout.textContent,
    marker: displayedStatus()?.marker_position ?? null,
    live: card._checkpoint.waterfall_status?.upper_frequency ?? null,
    loss: card._queueLoss ?? null,
  });
}
function frame(status, responses_dropped = 0) {
  publish("waterfall.gwf", {
    session: snapshot(status),
    values: Array(240).fill("ff"),
    responses_dropped,
    overflows: 0,
    source_received_at: "2026-01-02T03:04:05Z",
  });
}

publish("session.checkpoint", snapshot(initial));
card._paused = false;
frame(initial);
card._paused = true;
frame(retuned, 7);
card._paused = false;
publish("session.transition", {snapshot: snapshot(retuned)});
frame(retuned);
frame(markerMoved);
frame(invalid);
frame(undefined);
frame(retuned);

card._resetLiveState();
records.push({
  history: card._history.length,
  scale: card._scaleUpper.textContent,
  pointer: card._pointerReadout.textContent,
  marker: displayedStatus()?.marker_position ?? null,
  live: card._checkpoint.waterfall_status?.upper_frequency ?? null,
  loss: card._queueLoss,
});
process.stdout.write(JSON.stringify(records));
"""
    )

    unavailable = "Frequency pointer unavailable."
    assert result == [
        {
            "history": 0,
            "scale": "9520000",
            "pointer": "Frequency pointer: 952.0000 MHz",
            "marker": "120",
            "live": "9520000",
            "loss": None,
        },
        {
            "history": 1,
            "scale": "9520000",
            "pointer": "Frequency pointer: 952.0000 MHz",
            "marker": "120",
            "live": "9520000",
            "loss": 0,
        },
        {
            "history": 1,
            "scale": "9520000",
            "pointer": "Frequency pointer: 952.0000 MHz",
            "marker": "120",
            "live": "8560000",
            "loss": 7,
        },
        {
            "history": 1,
            "scale": "9520000",
            "pointer": "Frequency pointer: 952.0000 MHz",
            "marker": "120",
            "live": "8560000",
            "loss": 7,
        },
        {
            "history": 1,
            "scale": "8560000",
            "pointer": "Frequency pointer: 856.0000 MHz",
            "marker": "50",
            "live": "8560000",
            "loss": 0,
        },
        {
            "history": 2,
            "scale": "8560000",
            "pointer": "Frequency pointer: 856.0000 MHz",
            "marker": "179",
            "live": "8560000",
            "loss": 0,
        },
        {
            "history": 1,
            "scale": "Unavailable",
            "pointer": unavailable,
            "marker": "50",
            "live": "8560000",
            "loss": 0,
        },
        {
            "history": 2,
            "scale": "Unavailable",
            "pointer": unavailable,
            "marker": None,
            "live": None,
            "loss": 0,
        },
        {
            "history": 1,
            "scale": "8560000",
            "pointer": "Frequency pointer: 856.0000 MHz",
            "marker": "50",
            "live": "8560000",
            "loss": 0,
        },
        {
            "history": 0,
            "scale": "Unavailable",
            "pointer": unavailable,
            "marker": None,
            "live": None,
            "loss": 0,
        },
    ]


def test_waterfall_sizing_tracks_layout_and_auto_row_configuration() -> None:
    result = run_waterfall_card_javascript(
        """
const card = Object.create(Sds200WaterfallCard.prototype);
card._card = {dataset: {}};
card._history = [];
card._render = () => card._updateSizing();
card._schedulePaint = () => {};
const sizing = [];
const remember = () => sizing.push(card._card.dataset.sizing);
card.setConfig({}); remember();
card.layout = "grid"; remember();
card.setConfig({grid_options: {rows: "auto", columns: "full"}}); remember();
card.setConfig({grid_options: {rows: 4}}); remember();
card.layout = "masonry"; remember();
card.setConfig({density: "tall"}); remember();
card.layout = "grid"; remember();
card.layout = undefined; remember();
process.stdout.write(JSON.stringify({sizing, options: card.getGridOptions()}));
"""
    )

    assert result["sizing"] == [
        "density", "grid", "density", "grid",
        "density", "density", "grid", "density",
    ]
    assert result["options"] == {
        "rows": 9, "columns": 12, "min_rows": 4, "min_columns": 3,
    }


def test_waterfall_history_and_pointer_models_are_bounded() -> None:
    result = run_waterfall_card_javascript(
        """
const framePolicy = waterfallHistoryPolicy("frames", "120");
const durationPolicy = waterfallHistoryPolicy("duration", "30");
const history = [
  {values: [0.1], receivedAt: 1000},
  {values: [0.2], receivedAt: 15000},
  {values: [0.3], receivedAt: 31000},
];
const retained = pruneWaterfallHistory(history, durationPolicy, 40000);
const rows = waterfallHistoryRows(history, durationPolicy, 300, 40000);
const pointer = waterfallPointerFrequency({
  lower_frequency: "945000",
  center_frequency: "949000",
  upper_frequency: "952000",
  marker_frequency: "949000",
  marker_position: "120",
}, 0.5);
const rejected = [];
for (const [mode, value] of [["duration", 3600], ["frames", 1], ["other", 30]]) {
  try {
    waterfallHistoryPolicy(mode, value);
  } catch (error) {
    rejected.push(error.message);
  }
}
process.stdout.write(JSON.stringify({
  framePolicy,
  durationPolicy,
  retained: retained.map((entry) => entry.receivedAt),
  rows: rows.map((row) => ({y: row.y, height: row.height})),
  pointer,
  missingPointer: waterfallPointerFrequency({}, 0.5),
  rejected,
}));
"""
    )

    assert result["framePolicy"] == {
        "mode": "frames",
        "frames": 120,
        "seconds": None,
    }
    assert result["durationPolicy"] == {
        "mode": "duration",
        "frames": 240,
        "seconds": 30,
    }
    assert result["retained"] == [15000, 31000]
    assert result["rows"][0]["y"] < result["rows"][1]["y"]
    assert all(row["height"] >= 1 for row in result["rows"])
    assert result["pointer"]["label"] == "94.8500 MHz"
    assert result["missingPointer"] is None
    assert result["rejected"] == [
        "Waterfall duration history is invalid.",
        "Waterfall frame history is invalid.",
        "Waterfall history mode is invalid.",
    ]


def test_waterfall_card_reuses_every_system_web_palette() -> None:
    expected = {
        item["id"]: [
            item[field]
            for field in (
                "background",
                "surface",
                "panel",
                "foreground",
                "foreground-muted",
                "border",
                "primary",
                "secondary",
                "warning",
                "error",
                "success",
                "accent",
            )
        ]
        for item in json.loads(
            Path("src/sds200/web_assets/system-palettes.json").read_text(
                encoding="utf-8"
            )
        )
    }
    result = run_waterfall_card_javascript(
        """
const properties = new Map();
const style = {
  removeProperty: (name) => properties.delete(name),
  setProperty: (name, value) => properties.set(name, value),
};
applyWaterfallSystemPalette({style}, "nord");
const card = Object.create(Sds200WaterfallCard.prototype);
card._config = requireWaterfallCardConfig({palette: "nord"});
process.stdout.write(JSON.stringify({
  palettes: SDS200_WATERFALL_SYSTEM_PALETTES,
  options: SDS200_WATERFALL_PALETTES.map(({value}) => value),
  config: card._config,
  properties: Object.fromEntries(properties),
  canvas: card._palette(),
}));
"""
    )

    assert result["palettes"] == expected
    assert result["options"] == [
        "theme",
        "cyan",
        "green",
        "amber",
        "monochrome",
        *expected,
    ]
    assert result["config"]["palette"] == "nord"
    assert result["properties"]["--sds200-waterfall-surface"] == "#3B4252"
    assert result["canvas"] == {
        "background": "#2E3440",
        "grid": "#88C0D0",
        "spectrum": "#88C0D0",
        "marker": "#B48EAD",
        "history": "#81A1C1",
        "pointer": "#D8DEE9",
    }


def test_waterfall_card_normalizes_exact_hexadecimal_frames() -> None:
    result = run_waterfall_card_javascript(
        """
const source = Array.from({length: 240}, (_, index) =>
  index.toString(16).padStart(2, "0")
);
const frame = normalizeWaterfallFrame(source);
let invalid = null;
try {
  normalizeWaterfallFrame([...source.slice(0, 239), "not-hex"]);
} catch (error) {
  invalid = error.message;
}
process.stdout.write(JSON.stringify({
  length: frame.length,
  first: frame[0],
  last: frame[239],
  invalid,
}));
"""
    )

    assert result == {
        "length": 240,
        "first": 0,
        "last": 1,
        "invalid": "Waterfall frame contains an invalid hexadecimal value.",
    }


def test_waterfall_card_parses_ingress_safe_server_sent_events() -> None:
    result = run_waterfall_card_javascript(
        """
const parser = Sds200WaterfallCard.prototype._payloadLine;
const target = {};
const accepted = [
  parser.call(target, "id: 42", SDS200_WATERFALL_SSE_MEDIA_TYPE),
  parser.call(target, ": keepalive", SDS200_WATERFALL_SSE_MEDIA_TYPE),
  parser.call(target, "", SDS200_WATERFALL_SSE_MEDIA_TYPE),
  parser.call(target, "data: {\\\"sequence\\\":42}", SDS200_WATERFALL_SSE_MEDIA_TYPE),
  parser.call(target, "{\\\"sequence\\\":42}", SDS200_WATERFALL_NDJSON_MEDIA_TYPE),
];
const rejected = [];
for (const [line, mediaType] of [
  ["event: waterfall", SDS200_WATERFALL_SSE_MEDIA_TYPE],
  ["", SDS200_WATERFALL_NDJSON_MEDIA_TYPE],
  ["data: {}", "application/json"],
]) {
  try {
    parser.call(target, line, mediaType);
  } catch (error) {
    rejected.push(error.message);
  }
}
process.stdout.write(JSON.stringify({accepted, rejected}));
"""
    )

    assert result == {
        "accepted": [None, None, None, '{"sequence":42}', '{"sequence":42}'],
        "rejected": [
            "Waterfall event field is unsupported.",
            "Waterfall record size is invalid.",
            "Waterfall stream returned an unsupported format.",
        ],
    }


def test_waterfall_card_expires_stale_frame_rate_samples() -> None:
    result = run_waterfall_card_javascript(
        """
const card = Object.create(Sds200WaterfallCard.prototype);
const now = performance.now();
card._checkpoint = {state: "running"};
card._frameTimes = [now - 7000, now - 6000];
card._lastFrameAt = null;
card._queueLoss = 0;
card._overflows = 0;
card._lastSequence = null;
card._telemetryValues = Object.fromEntries(
  ["session", "rate", "age", "loss", "sequence"].map(
    (key) => [key, {textContent: ""}],
  ),
);
card._renderTelemetry();
process.stdout.write(JSON.stringify({
  retainedSamples: card._frameTimes.length,
  rate: card._telemetryValues.rate.textContent,
}));
"""
    )

    assert result == {"retainedSamples": 0, "rate": "0.0 fps"}


def test_waterfall_card_applies_live_session_frequency_range() -> None:
    result = run_waterfall_card_javascript(
        """
const card = Object.create(Sds200WaterfallCard.prototype);
card._lastSequence = 1;
card._checkpoint = {};
card._history = [];
card._latestFrame = null;
card._paused = true;
card._config = {history: 120};
card._queueLoss = 0;
card._overflows = 0;
card._frameTimes = [];
card._lastFrameAt = null;
card._transitions = 0;
card._renderTelemetry = () => undefined;
card._scaleLower = {textContent: ""};
card._scaleCenter = {textContent: ""};
card._scaleUpper = {textContent: ""};
const status = {
  lower_frequency: "9450000",
  center_frequency: "9490000",
  upper_frequency: "9520000",
  marker_frequency: "9490000",
  marker_position: "120",
};
card._applyRecord({
  protocol: SDS200_WATERFALL_PROTOCOL,
  version: SDS200_WATERFALL_VERSION,
  sequence: 2,
  observed_at: new Date().toISOString(),
  kind: "waterfall.gwf",
  payload: {
    values: Array.from({length: 240}, (_, index) => index.toString(16)),
    responses_dropped: 0,
    overflows: 0,
    source_received_at: new Date().toISOString(),
    session: {
      state: "running",
      gwf_poll_failures: 0,
      waterfall_status_revision: 2,
      waterfall_status: status,
    },
  },
});
process.stdout.write(JSON.stringify({
  revision: card._checkpoint.waterfall_status_revision,
  lower: card._scaleLower.textContent,
  center: card._scaleCenter.textContent,
  upper: card._scaleUpper.textContent,
}));
"""
    )

    assert result == {
        "revision": 2,
        "lower": "9450000",
        "center": "9490000",
        "upper": "9520000",
    }


def test_waterfall_card_discovers_only_sds200_app_panels() -> None:
    result = run_waterfall_card_javascript(
        """
const slugs = sds200PanelSlugs({panels: {
  production: {
    component_name: "app",
    title: "sds200",
    config: {addon: "6fc0784f_sds200"},
  },
  local: {
    component_name: "app",
    title: "sds200 Milestone 29.1",
    config: {addon: "local_sds200_29_1"},
  },
  unrelated: {
    component_name: "app",
    title: "Terminal",
    config: {addon: "core_ssh"},
  },
  dashboard: {
    component_name: "lovelace",
    title: "sds200",
    config: {addon: "not_an_app"},
  },
}});
process.stdout.write(JSON.stringify(slugs));
"""
    )

    assert result == ["6fc0784f_sds200", "local_sds200_29_1"]


def test_waterfall_card_resolves_one_running_authenticated_ingress_app() -> None:
    result = run_waterfall_card_javascript(
        """
(async () => {
  const calls = [];
  const api = {callWS: async (request) => {
    calls.push(request);
    return {
      state: "started",
      ingress: true,
      ingress_url: "/api/hassio_ingress/valid_ingress_key/",
    };
  }};
  const ui = {panels: {sds200: {
    component_name: "app",
    title: "sds200",
    config: {addon: "6fc0784f_sds200"},
  }}};
  const url = await resolveSds200IngressUrl(api, ui);
  process.stdout.write(JSON.stringify({url, calls}));
})().catch((error) => {
  process.stderr.write(error.stack);
  process.exitCode = 1;
});
"""
    )

    assert result["url"] == (
        "http://homeassistant.test/api/hassio_ingress/"
        "valid_ingress_key/api/v1/waterfall"
    )
    assert result["calls"] == [
        {
            "type": "supervisor/api",
            "endpoint": "/addons/6fc0784f_sds200/info",
            "method": "get",
        }
    ]


def test_waterfall_card_fails_closed_for_ambiguous_running_apps() -> None:
    result = run_waterfall_card_javascript(
        """
(async () => {
  const api = {callWS: async (request) => ({
    state: "started",
    ingress: true,
    ingress_url: request.endpoint.includes("local")
      ? "/api/hassio_ingress/local_key_123456/"
      : "/api/hassio_ingress/repository_key/",
  })};
  const ui = {panels: {
    repository: {
      component_name: "app",
      title: "sds200",
      config: {addon: "6fc0784f_sds200"},
    },
    local: {
      component_name: "app",
      title: "sds200 Milestone 29.1",
      config: {addon: "local_sds200_29_1"},
    },
  }};
  let message = null;
  try {
    await resolveSds200IngressUrl(api, ui);
  } catch (error) {
    message = error.message;
  }
  process.stdout.write(JSON.stringify(message));
})().catch((error) => {
  process.stderr.write(error.stack);
  process.exitCode = 1;
});
"""
    )

    assert result == "More than one sds200 Home Assistant App is running."


def test_waterfall_card_shares_ingress_authentication_across_card_leases() -> None:
    result = run_waterfall_card_javascript(
        """
(async () => {
  let sessions = 0;
  let cleared = 0;
  window.setInterval = () => 19;
  window.clearInterval = () => {cleared += 1;};
  const api = {callWS: async (request) => {
    if (request.endpoint === "/ingress/session") {
      sessions += 1;
      return {session: "valid_session_value_1234"};
    }
    return {};
  }};
  const first = await sds200WaterfallIngressSession.acquire(api);
  const second = await sds200WaterfallIngressSession.acquire(api);
  first();
  const leasesAfterFirst = sds200WaterfallIngressSession._leases;
  second();
  process.stdout.write(JSON.stringify({
    sessions,
    leasesAfterFirst,
    leases: sds200WaterfallIngressSession._leases,
    cleared,
    cookie: document.cookie.startsWith("ingress_session="),
  }));
})().catch((error) => {
  process.stderr.write(error.stack);
  process.exitCode = 1;
});
"""
    )

    assert result == {
        "sessions": 1,
        "leasesAfterFirst": 1,
        "leases": 0,
        "cleared": 1,
        "cookie": True,
    }


def test_waterfall_card_distinguishes_app_setup_from_stream_failures() -> None:
    result = run_waterfall_card_javascript(
        """
(async () => {
  class TestCard extends Sds200WaterfallCard {
    attachShadow() {}
    _build() {
      this._status = {dataset: {}};
      this._telemetryValues = {session: {}, rate: {}, age: {}, loss: {}, sequence: {}};
      this._scaleLower = {};
      this._scaleCenter = {};
      this._scaleUpper = {};
    }
    _schedulePaint() {}
  }
  const app = {component_name: "app", config: {addon: "sds200"}};
  const outcomes = {};
  for (const scenario of [
    "auth", "missing", "stopped", "401", "403", "503", "format", "malformed",
  ]) {
    const card = new TestCard();
    let fetches = 0;
    let retryDelay = null;
    window.setTimeout = (callback, delay) => {
      if (delay === 2000) {
        retryDelay = delay;
        return 31;
      }
      return setTimeout(callback, delay);
    };
    card._connected = true;
    card._intersecting = true;
    card._ui = {panels: scenario === "missing" ? {} : {app}};
    card._api = {callWS: async ({endpoint}) => {
      if (endpoint === "/ingress/session") {
        if (scenario === "auth") throw new Error("Private Supervisor error detail.");
        return {session: "valid_session_value_1234"};
      }
      return {
        state: scenario === "stopped" ? "stopped" : "started",
        ingress: true,
        ingress_url: "/api/hassio_ingress/valid_ingress_key/",
      };
    }};
    global.fetch = async () => {
      fetches++;
      const status = Number(scenario);
      if (Number.isInteger(status)) return new Response(null, {status});
      return new Response("not JSON\\n", {
        headers: {"content-type": scenario === "format" ? "text/html" : "application/x-ndjson"},
      });
    };
    await card._startStream();
    outcomes[scenario] = [
      card._status.dataset.state, card._status.textContent, fetches, retryDelay,
      sds200WaterfallIngressSession._leases,
    ];
  }
  process.stdout.write(JSON.stringify(outcomes));
})().catch((error) => {
  process.stderr.write(error.stack);
  process.exitCode = 1;
});
"""
    )

    messages = {
        "auth": "Home Assistant App authentication is unavailable.",
        "missing": "No sds200 Home Assistant App panel is available.",
        "stopped": "Start the sds200 Home Assistant App to view scanner data.",
        "401": "Home Assistant App authentication expired.",
        "403": "Home Assistant App authentication expired.",
        "503": "Waterfall stream is unavailable.",
        "format": "Waterfall stream returned an unsupported format.",
        "malformed": "Waterfall data was rejected.",
    }
    assert result == {
        scenario: [
            "error",
            f"{message} Reconnecting…",
            0 if scenario in {"auth", "missing", "stopped"} else 1,
            2000,
            0,
        ]
        for scenario, message in messages.items()
    }


def test_waterfall_card_waits_for_new_context_and_visibility_after_remount() -> None:
    result = run_waterfall_card_javascript(
        """
(async () => {
  document.addEventListener = () => {};
  document.removeEventListener = () => {};
  const settle = () => new Promise(resolve => setImmediate(resolve));
  let intersection;
  global.IntersectionObserver = class {
    constructor(callback) { intersection = callback; }
    observe() {}
    disconnect() {}
  };
  let contexts;
  class TestCard extends Sds200WaterfallCard {
    attachShadow() {}
    dispatchEvent(event) { contexts.set(event.context, event.callback); }
    _build() {
      this._status = {dataset: {}};
      this._telemetryValues = {session: {}, rate: {}, age: {}, loss: {}, sequence: {}};
      this._scaleLower = {};
      this._scaleCenter = {};
      this._scaleUpper = {};
    }
    _render() {}
    _schedulePaint() {}
  }
  const outcomes = {};
  for (const visibleFirst of [true, false]) {
    const requests = [];
    const fetches = [];
    const aborted = [];
    const released = [];
    global.fetch = (url, {signal}) => {
      const source = new URL(url).pathname.split("/")[3];
      fetches.push(source);
      return new Promise((resolve, reject) => {
        signal.addEventListener("abort", () => {
          aborted.push(source);
          reject(new Error("Synthetic stream cancelled."));
        }, {once: true});
      });
    };
    function api(source) {
      return {callWS: async ({endpoint}) => {
        requests.push(source);
        if (endpoint === "/ingress/session") {
          return {session: `synthetic_session_${source}`};
        }
        return {state: "started", ingress: true, ingress_url: `/api/hassio_ingress/${source}/`};
      }};
    }
    function addUi(source) {
      const panels = {scanner: {component_name: "app", config: {addon: "sds200"}}};
      contexts.get("hassUi")({panels}, () => released.push(source));
    }
    function show() { intersection([{isIntersecting: true, intersectionRatio: 1}]); }
    function demand() { return [requests.length, ...fetches]; }

    const card = new TestCard();
    contexts = new Map();
    card.connectedCallback();
    contexts.get("hassApi")(api("old"));
    addUi("old");
    show();
    await settle();
    const initial = demand();
    card.disconnectedCallback();
    await settle();

    contexts = new Map();
    card.connectedCallback();
    await settle();
    const waiting = [demand()];
    if (visibleFirst) {
      show();
      await settle();
      waiting.push(demand());
    }
    addUi("new");
    await settle();
    waiting.push(demand());
    contexts.get("hassApi")(api("new"));
    if (!visibleFirst) {
      await settle();
      waiting.push(demand());
      show();
    }
    await settle();
    const restarted = demand();
    card.disconnectedCallback();
    await settle();
    outcomes[visibleFirst ? "visibleFirst" : "contextsFirst"] = {
      initial, waiting, restarted, aborted, released, leases: sds200WaterfallIngressSession._leases,
    };
  }
  console.log(JSON.stringify(outcomes));
})().catch(error => {
  process.stderr.write(error.stack);
  process.exitCode = 1;
});
"""
    )

    expected = {
        "initial": [2, "old"],
        "waiting": [[2, "old"]] * 3,
        "restarted": [4, "old", "new"],
        "aborted": ["old", "new"],
        "released": ["old", "new"],
        "leases": 0,
    }
    assert result == {"visibleFirst": expected, "contextsFirst": expected}


@pytest.mark.parametrize("phase", ["live", "discovery"])
def test_waterfall_connected_card_rebinds_when_sds200_panels_change(phase: str) -> None:
    result = run_waterfall_card_javascript(
        f"const phase = {json.dumps(phase)};\n"
        """
(async () => {
  document.addEventListener = () => {};
  document.removeEventListener = () => {};
  const settle = () => new Promise(resolve => setImmediate(resolve));
  let intersection;
  global.IntersectionObserver = class {
    constructor(callback) { intersection = callback; }
    observe() {}
    disconnect() {}
  };
  class TestCard extends Sds200WaterfallCard {
    attachShadow() {}
    dispatchEvent(event) { this.contexts.set(event.context, event.callback); }
    _build() {
      this._status = {dataset: {}};
      this._telemetryValues = {session: {}, rate: {}, age: {}, loss: {}, sequence: {}};
      this._scaleLower = {};
      this._scaleCenter = {};
      this._scaleUpper = {};
      this._pointerReadout = {};
    }
    _render() {}
    _schedulePaint() {}
  }

  const streams = new Map();
  const fetched = [];
  const cancelled = [];
  const aborted = [];
  global.fetch = async (url, {signal}) => {
    const source = new URL(url).pathname.split("/")[3];
    fetched.push(source);
    signal.addEventListener("abort", () => aborted.push(source), {once: true});
    const body = new ReadableStream({
      start(controller) { streams.set(source, controller); },
      cancel() { cancelled.push(source); },
    });
    return new Response(body, {headers: {"Content-Type": "application/x-ndjson"}});
  };

  let resolveOld;
  const oldLookup = new Promise(resolve => { resolveOld = resolve; });
  const info = source => ({
    state: "started", ingress: true, ingress_url: `/api/hassio_ingress/${source}/`,
  });
  const lookups = [];
  const api = {callWS: async ({endpoint}) => {
    if (endpoint === "/ingress/session") return {session: "synthetic_ingress_session"};
    const slug = endpoint.split("/")[2];
    lookups.push(slug);
    if (slug === "old_sds200" && phase === "discovery") return oldLookup;
    return info(slug);
  }};
  const panel = addon => ({component_name: "app", config: {addon}});
  const card = new TestCard();
  card.contexts = new Map();
  card.connectedCallback();
  card.contexts.get("hassApi")(api);
  let releases = 0;
  const release = () => { releases += 1; };
  const updateUi = panels => card.contexts.get("hassUi")({panels}, release);
  updateUi({scanner: panel("old_sds200")});
  intersection([{isIntersecting: true, intersectionRatio: 1}]);
  await settle();

  function send(source, sequence, upper) {
    const snapshot = {
      state: "running", gwf_poll_failures: 0, waterfall_status: {
        lower_frequency: "8540000", center_frequency: "8550000",
        upper_frequency: upper, marker_frequency: "8550000", marker_position: "80",
      },
    };
    const observed_at = "2026-12-29T14:00:00Z";
    const write = (seq, kind, payload) => {
      const record = {
        protocol: "sdsctl.waterfall", version: 1, sequence: seq, observed_at, kind, payload,
      };
      const line = JSON.stringify(record) + String.fromCharCode(10);
      streams.get(source).enqueue(new TextEncoder().encode(line));
    };
    write(sequence, "session.checkpoint", snapshot);
    write(sequence + 1, "waterfall.gwf", {
      session: snapshot, values: Array(240).fill("ff"), responses_dropped: 0,
      overflows: 0, source_received_at: observed_at,
    });
  }
  const observe = () => ({
    lookups: [...lookups], fetched: [...fetched], aborted: [...aborted], cancelled: [...cancelled],
    history: card._history.length, sequence: card._lastSequence,
    upper: card._scaleUpper.textContent,
    leases: sds200WaterfallIngressSession._leases,
  });
  if (phase === "live") {
    send("old_sds200", 10, "8560000");
    await settle();
  }
  const first = observe();

  // Different panel keys and unrelated apps leave the canonical scanner panel set unchanged.
  updateUi({
    other: panel("core_ssh"), renamed: panel("old_sds200"), duplicate: panel("old_sds200"),
  });
  await settle();
  const equivalent = observe();

  // The same current UI subscription now advertises a different scanner App.
  updateUi({scanner: panel("new_sds200"), other: panel("core_ssh")});
  await settle();
  const changed = observe();

  // A late result from the previous lookup must not select the retired Ingress URL.
  resolveOld(info("old_sds200"));
  await settle();
  const settled = observe();
  if (streams.has("new_sds200")) {
    send("new_sds200", 20, "9520000");
    await settle();
  }
  const received = observe();
  card.disconnectedCallback();
  await settle();
  console.log(JSON.stringify({
    first, equivalent, changed, settled, received, detached: observe(), releases,
  }));
})().catch(error => {
  process.stderr.write(error.stack);
  process.exitCode = 1;
});
"""
    )
    old_live = phase == "live"
    original_stream = ["old_sds200"] if old_live else []
    assert result["first"] == {
        "lookups": ["old_sds200"],
        "fetched": original_stream,
        "aborted": [],
        "cancelled": [],
        "history": int(old_live),
        "sequence": 11 if old_live else None,
        "upper": "8560000" if old_live else "Unavailable",
        "leases": 1,
    }
    assert result["equivalent"] == result["first"]
    after_change = {
        "lookups": ["old_sds200", "new_sds200"],
        "fetched": [*original_stream, "new_sds200"],
        "aborted": original_stream,
        "cancelled": original_stream,
        "history": 0,
        "sequence": None,
        "upper": "Unavailable",
        "leases": 1,
    }
    assert result["changed"] == result["settled"] == after_change
    assert result["received"] == after_change | {"history": 1, "sequence": 21, "upper": "9520000"}
    assert result["detached"] == after_change | {
        "aborted": [*original_stream, "new_sds200"],
        "cancelled": [*original_stream, "new_sds200"],
        "leases": 0,
    }
    assert result["releases"] == 1


def test_waterfall_remount_retires_delayed_home_assistant_contexts() -> None:
    result = run_waterfall_card_javascript(
        """
(async () => {
  document.addEventListener = () => {};
  document.removeEventListener = () => {};
  const settle = () => new Promise(resolve => setImmediate(resolve));
  let intersection;
  global.IntersectionObserver = class {
    constructor(callback) { intersection = callback; }
    observe() {}
    disconnect() {}
  };
  const fetches = [];
  const aborted = [];
  global.fetch = (url, {signal}) => {
    const source = new URL(url).pathname.split("/")[3];
    fetches.push(source);
    return new Promise((resolve, reject) => {
      signal.addEventListener("abort", () => {
        aborted.push(source);
        reject(new Error("Synthetic stream cancelled."));
      }, {once: true});
    });
  };

  const requests = [];
  const releases = [];
  const paintedRatios = [];
  class TestCard extends Sds200WaterfallCard {
    attachShadow() {}
    dispatchEvent(event) { this.contexts.set(event.context, event.callback); }
    _build() {
      this._status = {dataset: {}};
      this._telemetryValues = {session: {}, rate: {}, age: {}, loss: {}, sequence: {}};
      this._scaleLower = {};
      this._scaleCenter = {};
      this._scaleUpper = {};
    }
    _render() {}
    _schedulePaint() { paintedRatios.push(this._canvasPixelRatio()); }
  }
  function api(source) {
    return {callWS: async ({endpoint}) => {
      requests.push([source, endpoint]);
      if (endpoint === "/ingress/session") {
        return {session: `synthetic_session_${source}`};
      }
      return {state: "started", ingress: true, ingress_url: `/api/hassio_ingress/${source}/`};
    }};
  }
  const panels = {scanner: {component_name: "app", config: {addon: "sds200"}}};
  function snapshot() {
    return {requests: [...requests], fetches: [...fetches], releases: [...releases],
      paintedRatios: [...paintedRatios]};
  }

  const card = new TestCard();
  card.contexts = new Map();
  card.connectedCallback();
  const retiredApi = card.contexts.get("hassApi");
  const retiredUi = card.contexts.get("hassUi");
  card.disconnectedCallback();
  paintedRatios.length = 0;

  window.devicePixelRatio = 2;
  card.contexts = new Map();
  card.connectedCallback();
  const currentApi = card.contexts.get("hassApi");
  const currentUi = card.contexts.get("hassUi");
  intersection([{isIntersecting: true, intersectionRatio: 1}]);

  retiredApi(api("retired"));
  retiredUi({panels}, () => releases.push("retired"));
  await settle();
  const afterRetired = snapshot();

  currentUi({panels}, () => releases.push("current"));
  await settle();
  const afterCurrentUi = snapshot();

  currentApi(api("current"));
  await settle();
  const afterCurrentApi = snapshot();

  card.disconnectedCallback();
  await settle();
  console.log(JSON.stringify({
    afterRetired, afterCurrentUi, afterCurrentApi, aborted, releases,
    leases: sds200WaterfallIngressSession._leases,
  }));
})().catch(error => {
  process.stderr.write(error.stack);
  process.exitCode = 1;
});
"""
    )

    assert result == {
        "afterRetired": {
            "requests": [],
            "fetches": [],
            "releases": ["retired"],
            "paintedRatios": [],
        },
        "afterCurrentUi": {
            "requests": [],
            "fetches": [],
            "releases": ["retired"],
            "paintedRatios": [2],
        },
        "afterCurrentApi": {
            "requests": [
                ["current", "/ingress/session"],
                ["current", "/addons/sds200/info"],
            ],
            "fetches": ["current"],
            "releases": ["retired"],
            "paintedRatios": [2, 2],
        },
        "aborted": ["current"],
        "releases": ["retired", "current"],
        "leases": 0,
    }


@pytest.mark.parametrize(
    "media_type", ("text/event-stream", "application/x-ndjson"), ids=("sse", "ndjson")
)
def test_waterfall_remount_ignores_fulfilled_read_from_retired_stream(
    media_type: str,
) -> None:
    result = run_waterfall_card_javascript(
        f"const mediaType = {json.dumps(media_type)};\n"
        """
(async () => {
  document.addEventListener = () => {};
  document.removeEventListener = () => {};
  const settle = () => new Promise(resolve => setImmediate(resolve));
  let showIntersection;
  global.IntersectionObserver = class {
    constructor(callback) { showIntersection = callback; }
    observe() {}
    disconnect() {}
  };
  let nextTimer = 0;
  window.setTimeout = () => ++nextTimer;
  window.clearTimeout = () => {};
  const streams = new Map();
  const cancellations = [];
  global.fetch = async (url) => {
    const source = new URL(url).pathname.split("/")[3];
    const body = new ReadableStream({
      start(controller) { streams.set(source, controller); },
      cancel() { cancellations.push(source); },
    });
    return new Response(body, {headers: {"Content-Type": mediaType}});
  };

  const sequenceWrites = [];
  class TestCard extends Sds200WaterfallCard {
    attachShadow() {}
    dispatchEvent(event) { this.contexts.set(event.context, event.callback); }
    _build() {
      this._status = {dataset: {}};
      this._telemetryValues = {session: {}, rate: {}, age: {}, loss: {}, sequence: {
        set textContent(value) { sequenceWrites.push(value); },
      }};
    }
    _render() {}
    _renderScale() {}
    _renderPointer() {}
    _schedulePaint() {}
  }
  const card = new TestCard();
  function mount(source) {
    card.contexts = new Map();
    card.connectedCallback();
    card.contexts.get("hassApi")({callWS: async ({endpoint}) => {
      if (endpoint === "/ingress/session") return {session: `synthetic_session_${source}`};
      return {state: "started", ingress: true, ingress_url: `/api/hassio_ingress/${source}/`};
    }});
    card.contexts.get("hassUi")({
      panels: {scanner: {component_name: "app", config: {addon: "sds200"}}},
    }, () => {});
    showIntersection([{isIntersecting: true, intersectionRatio: 1}]);
  }

  function checkpoint(source, sequence) {
    const record = JSON.stringify({
      protocol: "sdsctl.waterfall", version: 1, sequence,
      observed_at: "2026-12-16T00:00:00Z",
      kind: "session.checkpoint",
      payload: {state: `Provider ${source}`, gwf_poll_failures: 0},
    });
    const chunk = mediaType === "text/event-stream"
      ? `id: ${sequence}\ndata: ${record}\n\n`
      : `${record}\n`;
    streams.get(source).enqueue(new TextEncoder().encode(chunk));
  }

  mount("old");
  await settle();
  checkpoint("old", 1);
  await settle();
  const original = card._lastSequence;

  // Fulfill the old read, then remount before its continuation can run.
  checkpoint("old", 2);
  card.disconnectedCallback();
  mount("new");
  await settle();
  const waiting = card._lastSequence;
  checkpoint("new", 10);
  await settle();
  const replacement = card._lastSequence;
  const status = card._status.dataset.state;
  const retryScheduled = card._retryTimer !== null;
  card.disconnectedCallback();
  await settle();

  console.log(JSON.stringify({
    original, waiting, replacement, status, retryScheduled, cancellations,
    sequenceWrites: sequenceWrites.filter(value => value !== "Unavailable"),
    leases: sds200WaterfallIngressSession._leases,
  }));
})().catch(error => {
  process.stderr.write(error.stack);
  process.exitCode = 1;
});
"""
    )
    assert result == {
        "original": 1,
        "waiting": None,
        "replacement": 10,
        "status": "live",
        "retryScheduled": False,
        "cancellations": ["old", "new"],
        "sequenceWrites": ["1", "10"],
        "leases": 0,
    }


def test_waterfall_card_uses_current_home_assistant_context_and_ingress_contract() -> None:
    text = waterfall_card_text()

    for required in (
        'event.context = context;',
        '"hassApi"',
        '"hassUi"',
        'type: "supervisor/api"',
        'endpoint: "/ingress/session"',
        'endpoint: "/ingress/validate_session"',
        'credentials: "same-origin"',
        "headers: {Accept: SDS200_WATERFALL_SSE_MEDIA_TYPE}",
        'SDS200_WATERFALL_SSE_MEDIA_TYPE = "text/event-stream"',
        'SDS200_WATERFALL_NDJSON_MEDIA_TYPE = "application/x-ndjson"',
        "IntersectionObserver",
        'document.addEventListener("visibilitychange"',
        "controller.abort();",
        "reader.cancel()",
        "Promise.allSettled(",
    ):
        assert required in text

    for forbidden in (
        "localStorage",
        "sessionStorage",
        "XMLHttpRequest",
        "WebSocket",
        "console.",
        "scanner_host",
    ):
        assert forbidden not in text


def test_waterfall_card_has_bounded_canvas_and_reconnect_work() -> None:
    text = waterfall_card_text()

    assert "SDS200_WATERFALL_BIN_COUNT = 240" in text
    assert "SDS200_WATERFALL_HISTORY_CAPACITY = 240" in text
    assert "Object.freeze({value: 240, label: \"240 frames\"})" in text
    assert "Object.freeze({value: 60, label: \"60 seconds\"})" in text
    assert "Math.min(\n      2," in text
    assert "Math.min(\n      2048," in text
    assert "Math.min(\n      1024," in text
    assert "SDS200_WATERFALL_RECONNECT_DELAYS_MS" in text
    assert "30000," in text
    assert "window.requestAnimationFrame" in text
    assert "pruneWaterfallHistory(" in text
    assert "waterfallPointerFrequency(" in text
    assert 'canvas[data-pointer-enabled="true"]' in text
    assert "touch-action: pan-y;" in text
    assert "touch-action: none;" in text
    assert "overflow: auto" not in text
    assert "overflow: scroll" not in text


def test_waterfall_card_install_is_atomic_idempotent_and_preserves_unrelated(
    tmp_path: Path,
) -> None:
    target = waterfall_target(tmp_path)
    target.parent.mkdir(parents=True)
    unrelated = target.parent / "notes.txt"
    unrelated.write_text("keep", encoding="utf-8")
    target.write_text("stale", encoding="utf-8")

    first = install_home_assistant_lovelace_waterfall_card(target)
    before = target.stat()
    second = install_home_assistant_lovelace_waterfall_card(target)
    after = target.stat()

    assert first == second == target
    assert target.read_text(encoding="utf-8") == waterfall_card_text()
    assert target.stat().st_mode & 0o777 == 0o644
    assert before.st_ino == after.st_ino
    assert before.st_mtime_ns == after.st_mtime_ns
    assert unrelated.read_text(encoding="utf-8") == "keep"
    assert list(target.parent.glob(".*.tmp")) == []


@pytest.mark.parametrize(
    "symlink_part",
    ["www", "sds200", "sds200-waterfall-card.js"],
)
def test_waterfall_card_install_refuses_symlink_paths(
    tmp_path: Path,
    symlink_part: str,
) -> None:
    homeassistant = tmp_path / "homeassistant"
    www = homeassistant / "www"
    card_directory = www / "sds200"
    target = card_directory / HOME_ASSISTANT_LOVELACE_WATERFALL_CARD_FILENAME
    outside = tmp_path / "outside"

    homeassistant.mkdir()
    outside.mkdir()
    if symlink_part == "www":
        www.symlink_to(outside, target_is_directory=True)
    elif symlink_part == "sds200":
        www.mkdir()
        card_directory.symlink_to(outside, target_is_directory=True)
    else:
        card_directory.mkdir(parents=True)
        outside_file = outside / "outside.js"
        outside_file.write_text("outside", encoding="utf-8")
        target.symlink_to(outside_file)

    with pytest.raises(SDS200Error, match="refuses symlinks"):
        install_home_assistant_lovelace_waterfall_card(target)


def test_waterfall_card_install_rejects_wrong_destination() -> None:
    with pytest.raises(ValueError, match="must be absolute"):
        install_home_assistant_lovelace_waterfall_card(
            Path("www/sds200/sds200-waterfall-card.js")
        )
    with pytest.raises(ValueError, match="must use"):
        install_home_assistant_lovelace_waterfall_card(
            Path("/tmp/sds200-card.js")
        )


def test_waterfall_card_has_no_embedded_ingress_identifier() -> None:
    text = waterfall_card_text()

    assert re.search(r"/api/hassio_ingress/[A-Za-z0-9_-]{16,}/", text) is None
