from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from sds200.exceptions import SDS200Error
from sds200.home_assistant_lovelace import (
    HOME_ASSISTANT_LOVELACE_AGGREGATE_FILENAME,
    HOME_ASSISTANT_LOVELACE_CARD_FILENAME,
    HOME_ASSISTANT_LOVELACE_DISPLAY_CARD_FILENAME,
    HOME_ASSISTANT_LOVELACE_DISPLAY_CARD_RESOURCE_URL,
    HOME_ASSISTANT_LOVELACE_WATERFALL_CARD_FILENAME,
    install_home_assistant_lovelace_cards,
    install_home_assistant_lovelace_display_card,
)
from sds200.home_assistant_themes import (
    built_in_home_assistant_theme_registry,
    read_built_in_home_assistant_theme_module,
)

EXPECTED_ENTITY_FIELDS = {
    "scanner_connected",
    "screen_kind",
    "system",
    "department",
    "site",
    "channel",
    "channel_number",
    "frequency",
    "modulation",
    "service_type",
    "tone_out_tone_a",
    "tone_out_tone_b",
    "talkgroup_id",
    "unit_id",
    "p25_status",
    "battery",
    "signal",
    "rssi",
    "audio_running",
    "recording_active",
    "recording_status",
    "daemon_state",
}


def display_target(tmp_path: Path) -> Path:
    return (
        tmp_path
        / "homeassistant"
        / "www"
        / "sds200"
        / HOME_ASSISTANT_LOVELACE_DISPLAY_CARD_FILENAME
    )


def display_card_text() -> str:
    theme = built_in_home_assistant_theme_registry().require("sds200-display")
    return read_built_in_home_assistant_theme_module(theme).decode(
        "utf-8"
    )


def compact_card_text() -> str:
    theme = built_in_home_assistant_theme_registry().require("compact")
    return read_built_in_home_assistant_theme_module(theme).decode("utf-8")


def run_display_card_javascript(body: str) -> object:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for display-card runtime validation.")

    harness = f"""
global.HTMLElement = class {{}};
global.CustomEvent = class {{}};
global.customElements = {{get: () => null, define: () => undefined}};
global.window = {{}};
{display_card_text()}
{body}
"""
    completed = subprocess.run(
        [node, "-e", harness],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_display_card_resource_url_uses_home_assistant_local_path() -> None:
    assert HOME_ASSISTANT_LOVELACE_DISPLAY_CARD_RESOURCE_URL == (
        "/local/sds200/sds200-display-card.js?v="
        "09ab5805fc0fa2d32c7757709ae212d0f73e8df3f0df9fba402966ab0857d166"
    )


def test_install_cards_installs_all_packaged_assets(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        "sds200.home_assistant_lovelace.HOME_ASSISTANT_LOVELACE_CARD_DIRECTORY",
        tmp_path,
    )

    compact = tmp_path / HOME_ASSISTANT_LOVELACE_CARD_FILENAME
    display = tmp_path / HOME_ASSISTANT_LOVELACE_DISPLAY_CARD_FILENAME
    waterfall = tmp_path / HOME_ASSISTANT_LOVELACE_WATERFALL_CARD_FILENAME
    aggregate = tmp_path / HOME_ASSISTANT_LOVELACE_AGGREGATE_FILENAME

    assert install_home_assistant_lovelace_cards() == (
        compact,
        display,
        waterfall,
        tmp_path / "sds200-mimic-card.js",
        aggregate,
    )
    assert compact.read_text(encoding="utf-8") == compact_card_text()
    assert display.read_text(encoding="utf-8") == display_card_text()
    assert waterfall.read_text(encoding="utf-8").startswith(
        '"use strict";\n'
    )
    assert aggregate.read_text(encoding="utf-8").splitlines() == [
        f'import "{theme.resource_url}";'
        for theme in built_in_home_assistant_theme_registry().themes
    ]


def test_display_card_packaged_asset_is_importable() -> None:
    text = display_card_text()

    assert 'const SDS200_DISPLAY_CARD_TYPE = "sds200-display-card";' in text
    assert 'const SDS200_DISPLAY_CARD_TAG = "sds200-display-card";' in text


def test_display_card_uses_exact_existing_discovery_fields() -> None:
    fields = set(
        re.findall(
            r'key: "([a-z0-9_]+)"',
            display_card_text(),
        )
    )

    assert fields == EXPECTED_ENTITY_FIELDS


def test_unconfigured_instruction_uses_native_text_color_fallbacks() -> None:
    instruction_style = re.search(
        r"\.configuration\s*\{([^}]+)\}", display_card_text()
    )
    assert instruction_style is not None
    assert (
        "color: var(--secondary-text-color, var(--primary-text-color, CanvasText));"
        in instruction_style.group(1)
    )


def test_scanner_names_uses_home_assistant_dialog_and_card_background_tokens() -> None:
    dialog_style = re.search(r"\.scanner-names\s*\{([^}]+)\}", display_card_text())
    assert dialog_style is not None
    assert (
        "background: var(--ha-dialog-surface-background, "
        "var(--card-background-color, var(--ha-color-surface-default, Canvas)));"
    ) in " ".join(dialog_style.group(1).split())


def test_display_card_has_all_layout_palette_and_fit_presets() -> None:
    text = display_card_text()

    for value in (
        "simple",
        "detail",
        "search",
        "weather",
        "tone_out",
        "auto",
    ):
        assert f'value: "{value}"' in text

    for value in (
        "color",
        "black_on_white",
        "white_on_black",
    ):
        assert f'value: "{value}"' in text

    assert 'value: "card"' in text
    assert 'value: "viewport"' in text
    assert "SDS200_DISPLAY_SCAN_LAYOUTS" in text
    assert 'name: "scan_layout"' in text


def test_display_top_status_distinguishes_off_from_unavailable() -> None:
    result = run_display_card_javascript(
        """
const documentObject = {createElement: () => ({
  dataset: {}, attributes: {}, children: [],
  setAttribute(name, value) { this.attributes[name] = value; },
  append(...children) { this.children.push(...children); },
})};
const card = Object.create(Sds200DisplayCard.prototype);
const fields = ["scanner_connected", "audio_running", "recording_active"];
const entities = Object.fromEntries(fields.map(field => [field, "binary_sensor.fixture_" + field]));
card._config = requireDisplayCardConfig({entities});

function render(states) {
  card._states = Object.fromEntries(fields.flatMap((field, index) =>
    states[index] === null ? [] : [[entities[field], {state: states[index]}]],
  ));
  return card._renderTop(documentObject).children
    .filter(cell => fields.includes(cell.dataset.field))
    .map(cell => [
      cell.children[1].textContent,
      cell.attributes["aria-label"],
      cell.dataset.active ?? null,
    ]);
}

process.stdout.write(JSON.stringify([
  render(["on", "off", "unavailable"]),
  render(["off", "on", "on"]),
  render(["unknown", null, "off"]),
  render(["true", "running", "stopped"]),
]));
"""
    )

    assert result == [
        [["ONLINE", "Link: ONLINE", "true"], ["OFF", "Audio: OFF", "false"],
         ["N/A", "Rec: Unavailable", None]],
        [["OFFLINE", "Link: OFFLINE", "false"], ["ON", "Audio: ON", "true"],
         ["ON", "Rec: ON", "true"]],
        [["N/A", "Link: Unavailable", None], ["N/A", "Audio: Unavailable", None],
         ["OFF", "Rec: OFF", "false"]],
        [["ONLINE", "Link: ONLINE", "true"], ["ON", "Audio: ON", "true"],
         ["OFF", "Rec: OFF", "false"]],
    ]


def test_display_card_reuses_every_system_web_palette() -> None:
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
    result = run_display_card_javascript(
        """
const properties = new Map();
applyDisplaySystemPalette({style: {setProperty: (name, value) => {
  properties.set(name, value);
}}}, "nord");
process.stdout.write(JSON.stringify({
  palettes: SDS200_DISPLAY_SYSTEM_PALETTES,
  options: SDS200_DISPLAY_PALETTES.map(({value}) => value),
  config: requireDisplayCardConfig({palette: "nord", entities: {}}),
  properties: Object.fromEntries(properties),
}));
"""
    )

    assert result["palettes"] == expected
    assert result["options"] == [
        "color",
        "black_on_white",
        "white_on_black",
        *expected,
    ]
    assert result["config"]["palette"] == "nord"
    assert result["properties"]["--frame-bg"] == "#2E3440"
    assert result["properties"]["--active"] == "#A3BE8C"


def test_display_card_auto_layout_maps_known_screens_and_safe_fallbacks() -> None:
    result = run_display_card_javascript(
        """
const card = Object.create(Sds200DisplayCard.prototype);
card._config = requireDisplayCardConfig({
  layout: "auto",
  scan_layout: "detail",
  entities: {screen_kind: "sensor.sds200_screen_kind"},
});
const result = {};
for (const kind of [
  "scanning",
  "search",
  "close_call",
  "weather",
  "tone_out",
  "unknown",
  "future_mode",
  "unavailable",
  "",
]) {
  card._stateText = (_field, fallback) => kind || fallback;
  result[kind || "missing"] = card._resolvedLayout();
}
process.stdout.write(JSON.stringify(result));
"""
    )

    assert result == {
        "scanning": "detail",
        "search": "search",
        "close_call": "search",
        "weather": "weather",
        "tone_out": "tone_out",
        "unknown": "detail",
        "future_mode": "detail",
        "unavailable": "detail",
        "missing": "detail",
    }


_DISPLAY_CARD_DOM = """
function node(tag) {
  const styles = new Map();
  return {
    tag, styles, dataset: {}, children: [], listeners: {},
    style: {setProperty: (name, value) => styles.set(name, value)},
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    setAttribute() {},
    addEventListener(name, callback) { this.listeners[name] = callback; },
  };
}
"""


def test_display_card_retains_native_shell_across_auto_layout_and_fit_changes() -> None:
    result = run_display_card_javascript(
        _DISPLAY_CARD_DOM
        + """
const card = Object.assign(Object.create(Sds200DisplayCard.prototype), {
  _card: null,
  ownerDocument: {createElement: node},
  shadowRoot: node("shadow-root"),
  _states: {},
});
const config = {
  type: "custom:sds200-display-card",
  uix: {class: "scanner"},
  layout: "auto",
  scan_layout: "detail",
  palette: "nord",
  fit: "card",
  entities: {screen_kind: "sensor.fixture_screen_kind"},
};
card.setConfig(config);
const shell = card.shadowRoot.children[1];
const before = shell.children[0].children[0];
const names = card._namesDialog;
const stoppedKeys = [];
for (const key of ["Escape", "Tab", "Enter"]) {
  names.listeners.keydown({key, stopPropagation: () => stoppedKeys.push(key)});
}
const namesHiddenWithoutEntities = card._namesButton.hidden;
const rowsWithoutEntities = card.getGridOptions().rows;
const extension = node("style");
shell.append(extension);
card.setConfig({
  ...config, fit: "viewport", entities: {...config.entities, channel: "sensor.fixture_channel"},
});
const channel = "Central Valley Interagency Emergency Coordination and Dispatch 32C";
card._updateStates({
  "sensor.fixture_screen_kind": {state: "weather"},
  "sensor.fixture_channel": {state: channel},
}, () => {});
const after = shell.children[0].children[0];
process.stdout.write(JSON.stringify({
  shellTag: shell.tag,
  shellUnchanged: card.shadowRoot.children[1] === shell,
  extensionRetained: shell.children.includes(extension),
  extensionConfig: card.config.uix,
  fit: shell.dataset.fit,
  layout: [before.dataset.layout, after.dataset.layout],
  palette: after.styles.get("--frame-bg"),
  namesUnchanged: names === card._namesDialog,
  stoppedKeys,
  namesHiddenWithoutEntities,
  namesShownWithEntity: !card._namesButton.hidden,
  defaultRows: [rowsWithoutEntities, card.getGridOptions().rows],
  names: card._namesRows.filter(({row}) => !row.hidden)
    .map(({field, value}) => [field, value.textContent]),
}));
"""
    )

    assert result == {
        "shellTag": "ha-card",
        "shellUnchanged": True,
        "extensionRetained": True,
        "extensionConfig": {"class": "scanner"},
        "fit": "viewport",
        "layout": ["detail", "weather"],
        "palette": "#2E3440",
        "namesUnchanged": True,
        "stoppedKeys": ["Escape"],
        "namesHiddenWithoutEntities": True,
        "namesShownWithEntity": True,
        "defaultRows": [6, "auto"],
        "names": [
            [
                "channel",
                "Central Valley Interagency Emergency Coordination and Dispatch 32C",
            ],
        ],
    }


def test_display_card_clears_previous_scanner_values_on_remount() -> None:
    result = run_display_card_javascript(
        _DISPLAY_CARD_DOM
        + """
const requests = [];
const released = [];
const card = Object.assign(Object.create(Sds200DisplayCard.prototype), {
  _card: null,
  _unsubscribe: null,
  _states: {},
  ownerDocument: {createElement: node},
  shadowRoot: node("shadow-root"),
  dispatchEvent(event) { requests.push(event); },
});
card._updateStates = card._updateStates.bind(card);
card.setConfig({layout: "auto", scan_layout: "detail", entities: {
  screen_kind: "sensor.fixture_screen_kind",
  channel: "sensor.fixture_channel",
  signal: "sensor.fixture_signal",
}});
const shell = card._card;
const namesDialog = card._namesDialog;
namesDialog.open = true;
namesDialog.close = () => { namesDialog.open = false; };
function readout() {
  const frame = card._content.children[0];
  return {
    layout: frame.dataset.layout,
    screen: frame.dataset.screenKind,
    channel: card._namesRows.find(({field}) => field === "channel").value.textContent,
    signal: card._stateText("signal"),
  };
}

card.connectedCallback();
requests[0].callback({
  "sensor.fixture_screen_kind": {state: "weather"},
  "sensor.fixture_channel": {state: "Old weather channel"},
  "sensor.fixture_signal": {state: "5"},
}, () => released.push("old"));
const initial = readout();
card.disconnectedCallback();
card.connectedCallback();
const waiting = readout();
requests[1].callback({
  "sensor.fixture_screen_kind": {state: "tone_out"},
  "sensor.fixture_channel": {state: "New tone-out channel"},
  "sensor.fixture_signal": {state: "2"},
}, () => released.push("new"));
const fresh = readout();
card.disconnectedCallback();
console.log(JSON.stringify({
  initial, waiting, fresh, released,
  subscriptions: requests.map(({context, subscribe}) => [context, subscribe]),
  shellUnchanged: card._card === shell,
  namesDialogUnchanged: card._namesDialog === namesDialog,
  namesDialogClosed: !namesDialog.open,
}));
"""
    )

    assert result == {
        "initial": {
            "layout": "weather",
            "screen": "weather",
            "channel": "Old weather channel",
            "signal": "5",
        },
        "waiting": {"layout": "detail", "screen": "unknown", "channel": "—", "signal": "—"},
        "fresh": {
            "layout": "tone_out",
            "screen": "tone_out",
            "channel": "New tone-out channel",
            "signal": "2",
        },
        "released": ["old", "new"],
        "subscriptions": [["states", True], ["states", True]],
        "shellUnchanged": True,
        "namesDialogUnchanged": True,
        "namesDialogClosed": True,
    }


def test_display_card_rejects_retired_state_context_callbacks() -> None:
    result = run_display_card_javascript(
        _DISPLAY_CARD_DOM
        + """
const requests = [];
const released = {old: 0, rotated: 0, retired: 0, fresh: 0};
const card = Object.assign(Object.create(Sds200DisplayCard.prototype), {
  _card: null,
  _states: {},
  _unsubscribe: null,
  ownerDocument: {createElement: node},
  shadowRoot: node("shadow-root"),
  dispatchEvent(event) { requests.push(event); },
});
card._updateStates = card._updateStates.bind(card);
card.setConfig({layout: "auto", scan_layout: "detail", entities: {
  screen_kind: "sensor.fixture_screen_kind",
  channel: "sensor.fixture_channel",
}});
card.connectedCallback();
const oldRelease = () => { released.old += 1; };
requests[0].callback({
  "sensor.fixture_screen_kind": {state: "weather"},
  "sensor.fixture_channel": {state: "Initial channel"},
}, oldRelease);
requests[0].callback({
  "sensor.fixture_screen_kind": {state: "tone_out"},
  "sensor.fixture_channel": {state: "Handleless update"},
});
const afterHandlelessUpdate = {
  layout: card._resolvedLayout(),
  channel: card._stateText("channel"),
  released: {...released},
};
const rotatedRelease = () => { released.rotated += 1; };
requests[0].callback({
  "sensor.fixture_screen_kind": {state: "search"},
  "sensor.fixture_channel": {state: "Current rotated channel"},
}, rotatedRelease);
const afterRotation = {
  layout: card._resolvedLayout(),
  channel: card._stateText("channel"),
  released: {...released},
};
card.disconnectedCallback();
card.disconnectedCallback();
const afterDisconnect = {
  layout: card._resolvedLayout(),
  channel: card._stateText("channel"),
};
requests[0].callback({
  "sensor.fixture_screen_kind": {state: "tone_out"},
  "sensor.fixture_channel": {state: "Late retired channel"},
}, oldRelease);
requests[0].callback({
  "sensor.fixture_screen_kind": {state: "search"},
  "sensor.fixture_channel": {state: "Second retired channel"},
}, () => { released.retired += 1; });
const afterRetired = {
  layout: card._resolvedLayout(),
  channel: card._stateText("channel"),
  unsubscribe: card._unsubscribe,
};
card.connectedCallback();
const waiting = {
  layout: card._resolvedLayout(),
  channel: card._stateText("channel"),
};
requests[1].callback({
  "sensor.fixture_screen_kind": {state: "tone_out"},
  "sensor.fixture_channel": {state: "Fresh channel"},
}, () => { released.fresh += 1; });
const fresh = {
  layout: card._resolvedLayout(),
  channel: card._stateText("channel"),
};
card.disconnectedCallback();
process.stdout.write(JSON.stringify({
  afterHandlelessUpdate,
  afterRotation,
  afterDisconnect,
  afterRetired: {
    layout: afterRetired.layout,
    channel: afterRetired.channel,
    unsubscribe: afterRetired.unsubscribe,
  },
  waiting,
  fresh,
  requestCount: requests.length,
  released,
}));
"""
    )

    assert result == {
        "afterHandlelessUpdate": {
            "layout": "tone_out",
            "channel": "Handleless update",
            "released": {"old": 0, "rotated": 0, "retired": 0, "fresh": 0},
        },
        "afterRotation": {
            "layout": "search",
            "channel": "Current rotated channel",
            "released": {"old": 1, "rotated": 0, "retired": 0, "fresh": 0},
        },
        "afterDisconnect": {"layout": "detail", "channel": "—"},
        "afterRetired": {"layout": "detail", "channel": "—", "unsubscribe": None},
        "waiting": {"layout": "detail", "channel": "—"},
        "fresh": {"layout": "tone_out", "channel": "Fresh channel"},
        "requestCount": 2,
        "released": {"old": 1, "rotated": 1, "retired": 1, "fresh": 1},
    }


def test_display_card_explicit_layout_ignores_screen_kind() -> None:
    result = run_display_card_javascript(
        """
const result = {};
for (const layout of ["simple", "detail", "search", "weather", "tone_out"]) {
  const card = Object.create(Sds200DisplayCard.prototype);
  card._config = requireDisplayCardConfig({layout, entities: {}});
  card._stateText = () => "weather";
  result[layout] = card._resolvedLayout();
}
process.stdout.write(JSON.stringify(result));
"""
    )

    assert result == {
        "simple": "simple",
        "detail": "detail",
        "search": "search",
        "weather": "weather",
        "tone_out": "tone_out",
    }


def test_display_card_tone_out_layout_presents_configured_tones() -> None:
    text = display_card_text()

    assert '["Tone A", "tone_out_tone_a"]' in text
    assert '["Tone B", "tone_out_tone_b"]' in text
    assert "function toneOutDisplay(value)" in text
    assert 'Number(match[1]) === 0 ? "Detect" : value' in text
    assert '["tone_out_tone_a", "tone_out_tone_b"].includes(field)' in text
    assert "special-layout-tone_out" in text
    assert "grid-template-rows: repeat(5, minmax(0, 1fr));" in text


def test_display_card_derives_special_mode_channel_identity() -> None:
    result = run_display_card_javascript(
        """
const card = Object.create(Sds200DisplayCard.prototype);
card._config = requireDisplayCardConfig({entities: {
  channel: "sensor.sds200_channel",
  channel_number: "sensor.sds200_channel_number",
  frequency: "sensor.sds200_frequency",
}});
const scenarios = {
  weather_number: ["weather", {channel_number: "7"}],
  weather_named: ["weather", {channel: "NOAA Weather", channel_number: "4"}],
  weather_frequency: ["weather", {frequency: "162.550000MHz"}],
  close_call_frequency: ["search", {frequency: "155.752500MHz"}],
  close_call_named: ["search", {channel: "Close Call Hit", frequency: "155.752500MHz"}],
  tone_out_named: ["tone_out", {channel: "Fire Dispatch", channel_number: "3"}],
  tone_out_number: ["tone_out", {channel_number: "12"}],
};
const result = {};
for (const [name, [layout, values]] of Object.entries(scenarios)) {
  card._states = Object.fromEntries(
    Object.entries(values).map(([field, state]) => [
      card._config.entities[field],
      {state},
    ]),
  );
  result[name] = card._specialChannelText(layout);
}
process.stdout.write(JSON.stringify(result));
"""
    )

    assert result == {
        "weather_number": "WX 7",
        "weather_named": "WX 4: NOAA Weather",
        "weather_frequency": "162.550000MHz",
        "close_call_frequency": "155.752500MHz",
        "close_call_named": "Close Call Hit",
        "tone_out_named": "FTO 3: Fire Dispatch",
        "tone_out_number": "FTO 12",
    }


def test_display_card_preserves_raw_telemetry_and_clears_missing_values() -> None:
    result = run_display_card_javascript(
        """
const card = Object.create(Sds200DisplayCard.prototype);
card._config = requireDisplayCardConfig({entities: {
  talkgroup_id: "sensor.sds200_talkgroup_id",
  unit_id: "sensor.sds200_unit_id",
  p25_status: "sensor.sds200_p25_status",
  battery: "sensor.sds200_battery",
}});
card._states = {
  "sensor.sds200_talkgroup_id": {state: "TGID:000123"},
  "sensor.sds200_unit_id": {state: "UID:000045"},
  "sensor.sds200_p25_status": {state: "unrecognized status"},
  "sensor.sds200_battery": {state: "0"},
};
const present = Object.fromEntries(
  ["talkgroup_id", "unit_id", "p25_status", "battery"].map(
    (field) => [field, card._stateText(field)],
  ),
);
card._states = {
  "sensor.sds200_talkgroup_id": {state: "unknown"},
  "sensor.sds200_unit_id": {state: "unavailable"},
  "sensor.sds200_p25_status": {state: ""},
};
const cleared = Object.fromEntries(
  ["talkgroup_id", "unit_id", "p25_status", "battery"].map(
    (field) => [field, card._stateText(field)],
  ),
);
process.stdout.write(JSON.stringify({present, cleared}));
"""
    )

    assert result == {
        "present": {
            "talkgroup_id": "TGID:000123",
            "unit_id": "UID:000045",
            "p25_status": "unrecognized status",
            "battery": "0",
        },
        "cleared": {
            "talkgroup_id": "—",
            "unit_id": "—",
            "p25_status": "—",
            "battery": "—",
        },
    }


def test_display_card_adds_raw_telemetry_without_changing_old_detail_grid() -> None:
    text = display_card_text()

    for label, field in (
        ("Talkgroup ID", "talkgroup_id"),
        ("Unit ID", "unit_id"),
        ("P25 reported", "p25_status"),
        ("Battery raw", "battery"),
    ):
        assert f'["{label}", "{field}"]' in text
    assert ".filter(([, field]) => this._config.entities[field])" in text
    assert 'details.dataset.telemetry = String(telemetryFields.length > 0);' in text
    assert '.detail-grid[data-telemetry="true"]' in text

    result = run_display_card_javascript(
        """
const documentObject = {
  createElement: (tagName) => ({
    tagName,
    className: "",
    dataset: {},
    attributes: {},
    children: [],
    setAttribute(name, value) { this.attributes[name] = value; },
    append(...children) { this.children.push(...children); },
  }),
};
function render(entities) {
  const card = Object.create(Sds200DisplayCard.prototype);
  card._config = requireDisplayCardConfig({layout: "detail", entities});
  card._states = {};
  const content = card._renderDetail(documentObject);
  const details = content.children[1];
  return {
    telemetry: details.dataset.telemetry,
    fields: details.children.map((child) => child.dataset.field),
  };
}
process.stdout.write(JSON.stringify({
  old: render({}),
  telemetry: render({
    talkgroup_id: "sensor.sds200_talkgroup_id",
    unit_id: "sensor.sds200_unit_id",
    p25_status: "sensor.sds200_p25_status",
    battery: "sensor.sds200_battery",
  }),
}));
"""
    )

    assert result["old"] == {
        "telemetry": "false",
        "fields": [
            "site",
            "frequency",
            "service_type",
            "modulation",
            "signal",
            "rssi",
            "audio_running",
            "recording_active",
            "recording_status",
            "daemon_state",
        ],
    }
    assert result["telemetry"] == {
        "telemetry": "true",
        "fields": [
            *result["old"]["fields"],
            "talkgroup_id",
            "unit_id",
            "p25_status",
            "battery",
        ],
    }


def test_display_card_uses_graphical_configuration_and_domain_filters() -> None:
    text = display_card_text()

    for required in (
        "static getConfigForm()",
        'name: "layout"',
        'name: "palette"',
        'name: "fit"',
        'type: "expandable"',
        'name: "entities"',
        "selector: { select:",
        "selector: { text:",
        'domain: "binary_sensor"',
        'domain: "sensor"',
        "computeLabel:",
        "computeHelper:",
        "assertConfig:",
        "SDS200 display card title must be text.",
        "supportedFields",
        "is not supported.",
        r"/^[a-z0-9_]+\.[a-z0-9_]+$/",
    ):
        assert required in text


def test_display_card_uses_supported_state_context_subscription() -> None:
    text = display_card_text()

    for required in (
        "new CustomEvent(",
        '"context-request"',
        'event.context = "states";',
        "event.subscribe = true;",
        "event.callback = (states, unsubscribe) => {",
        "disconnectedCallback()",
        "const unsubscribe = this._unsubscribe;",
        "unsubscribe();",
    ):
        assert required in text

    assert "set hass(value)" not in text
    assert "this._hass.states" not in text


def test_display_card_is_read_only_transport_free_and_self_contained() -> None:
    text = display_card_text()

    for forbidden in (
        "innerHTML",
        "fetch(",
        "XMLHttpRequest",
        "WebSocket",
        "callService",
        "callApi",
        "callWS",
        "requestFullscreen",
        "import(",
    ):
        assert forbidden not in text


def test_display_card_has_bounded_responsive_scanner_surface() -> None:
    text = display_card_text()

    for required in (
        "aspect-ratio: 4 / 3;",
        "100dvh - 4rem",
        "container-type: inline-size;",
        "font-size: clamp(",
        "text-overflow: ellipsis;",
        "white-space: nowrap;",
        "overflow: hidden;",
        'data-fit="viewport"',
        "grid-template-rows:",
        "grid-template-columns:",
    ):
        assert required in text

    assert "overflow: auto" not in text
    assert "overflow: scroll" not in text


def test_display_card_registers_one_additive_picker_entry() -> None:
    text = display_card_text()

    assert "window.customCards" in text
    assert "customElements.define" in text
    assert 'name: "SDS200 Display"' in text
    assert "documentationURL:" in text


def test_display_card_install_copies_packaged_asset_atomically(
    tmp_path: Path,
) -> None:
    target = display_target(tmp_path)

    installed = install_home_assistant_lovelace_display_card(target)

    assert installed == target
    assert target.is_file()
    assert target.stat().st_mode & 0o777 == 0o644
    assert target.read_text(encoding="utf-8") == display_card_text()


def test_display_card_install_is_idempotent_and_replaces_stale_file(
    tmp_path: Path,
) -> None:
    target = display_target(tmp_path)
    target.parent.mkdir(parents=True)
    target.write_text("stale", encoding="utf-8")

    first = install_home_assistant_lovelace_display_card(target)
    before = target.stat()
    second = install_home_assistant_lovelace_display_card(target)
    after = target.stat()

    assert first == second == target
    assert target.read_text(encoding="utf-8") == display_card_text()
    assert before.st_ino == after.st_ino
    assert before.st_mtime_ns == after.st_mtime_ns


@pytest.mark.parametrize(
    "symlink_part",
    [
        "www",
        "sds200",
        "sds200-display-card.js",
    ],
)
def test_display_card_install_refuses_symlink_paths(
    tmp_path: Path,
    symlink_part: str,
) -> None:
    homeassistant = tmp_path / "homeassistant"
    www = homeassistant / "www"
    card_directory = www / "sds200"
    target = card_directory / HOME_ASSISTANT_LOVELACE_DISPLAY_CARD_FILENAME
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
        install_home_assistant_lovelace_display_card(target)


def test_display_card_install_rejects_wrong_destination() -> None:
    with pytest.raises(ValueError, match="must be absolute"):
        install_home_assistant_lovelace_display_card(
            Path("www/sds200/sds200-display-card.js")
        )

    with pytest.raises(ValueError, match="must use"):
        install_home_assistant_lovelace_display_card(
            Path("/tmp/sds200-card.js")
        )


def test_display_card_install_preserves_unrelated_files_and_no_temporary(
    tmp_path: Path,
) -> None:
    target = display_target(tmp_path)
    target.parent.mkdir(parents=True)
    unrelated = target.parent / "notes.txt"
    unrelated.write_text("keep", encoding="utf-8")

    install_home_assistant_lovelace_display_card(target)

    assert unrelated.read_text(encoding="utf-8") == "keep"
    assert list(target.parent.glob(".*.tmp")) == []
