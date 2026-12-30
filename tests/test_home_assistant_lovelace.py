from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from sds200.exceptions import SDS200Error
from sds200.home_assistant_lovelace import (
    HOME_ASSISTANT_LOVELACE_CARD_FILENAME,
    HOME_ASSISTANT_LOVELACE_CARD_RESOURCE_URL,
    install_home_assistant_lovelace_card,
)
from sds200.home_assistant_themes import (
    built_in_home_assistant_theme_registry,
    read_built_in_home_assistant_theme_module,
)

EXPECTED_ENTITY_FIELDS = {
    "scanner_connected",
    "system",
    "department",
    "site",
    "channel",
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


def lovelace_target(tmp_path: Path) -> Path:
    return tmp_path / "homeassistant" / "www" / "sds200" / HOME_ASSISTANT_LOVELACE_CARD_FILENAME


def card_text() -> str:
    theme = built_in_home_assistant_theme_registry().require("compact")
    return read_built_in_home_assistant_theme_module(theme).decode(
        "utf-8"
    )


def run_card_javascript(body: str) -> object:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for compact-card runtime validation.")

    harness = f"""
global.HTMLElement = class {{}};
global.CustomEvent = class {{}};
global.customElements = {{get: () => null, define: () => undefined}};
global.window = {{}};
{card_text()}
{body}
"""
    completed = subprocess.run(
        [node, "-e", harness],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_compact_card_rejects_malformed_entity_ids_before_reconfiguration() -> None:
    result = run_card_javascript(
        """
const validate = Sds200Card.getConfigForm().assertConfig;
const card = Object.create(Sds200Card.prototype);
card._render = () => {};
const saved = {
  palette: "theme",
  entities: {
    channel: "sensor.channel_1",
    unit_id: "",
    audio_running: null,
    scanner_connected: "binary_sensor.link",
  },
};
validate(saved);
card.setConfig(saved);

const attempts = [
  "sensor.",
  "sensor.channel.extra",
  "sensor.Channel",
  "sensor.channel-name",
  "sensor.channel with space",
  "sensor.channel_1\\x0a",
  "binary_sensor.channel",
].map((channel) => {
  const next = {...saved, entities: {...saved.entities, channel}};
  const confirmError = (apply) => {
    try {
      apply(next);
      return null;
    } catch (error) {
      return error.message;
    }
  };
  return [confirmError(validate), confirmError((config) => card.setConfig(config))];
});

process.stdout.write(JSON.stringify({
  attempts,
  priorConfigIntact: card.config === saved,
  active: card._config.entities,
}));
"""
    )

    malformed = 'SDS200 card entity "channel" must be a Home Assistant entity ID.'
    domain = 'SDS200 card entity "channel" must be in the sensor domain.'
    assert result == {
        "attempts": [[malformed, malformed]] * 6 + [[domain, domain]],
        "priorConfigIntact": True,
        "active": {
            "channel": "sensor.channel_1",
            "scanner_connected": "binary_sensor.link",
        },
    }


def test_lovelace_card_resource_url_uses_home_assistant_local_path() -> None:
    assert HOME_ASSISTANT_LOVELACE_CARD_RESOURCE_URL == (
        "/local/sds200/sds200-card.js?v="
        "62bc28e5384a0c192bacba66f423b0d412fab4b4163836b78e66d0510ea09b8e"
    )


def test_compact_card_muted_text_falls_back_to_native_primary_text() -> None:
    text = card_text()
    fallback = (
        "var(--sds200-card-muted, var(--secondary-text-color, "
        "var(--primary-text-color, #687078)))"
    )

    for selector in (".hierarchy", ".label", ".configuration"):
        block = text.split(f"{selector} {{", maxsplit=1)[1].split("}", maxsplit=1)[0]
        assert f"color: {fallback};" in block


def test_lovelace_card_packaged_asset_is_importable() -> None:
    text = card_text()

    assert 'const SDS200_CARD_TYPE = "sds200-card";' in text


def test_lovelace_card_covers_all_discovery_entity_fields() -> None:
    fields = set(
        re.findall(
            r'key: "([a-z0-9_]+)"',
            card_text(),
        )
    )

    assert fields == EXPECTED_ENTITY_FIELDS


def test_lovelace_card_uses_builtin_graphical_configuration_form() -> None:
    text = card_text()

    assert "static getConfigForm()" in text
    assert 'type: "expandable"' in text
    assert 'name: "entities"' in text
    assert "selector: {" in text
    assert "entity: {" in text
    assert 'domain: "binary_sensor"' in text
    assert 'domain: "sensor"' in text
    assert "computeLabel:" in text
    assert "computeHelper:" in text
    assert "assertConfig:" in text


def test_lovelace_card_reuses_every_system_web_palette() -> None:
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
    result = run_card_javascript(
        """
const properties = new Map();
applyCardSystemPalette({style: {setProperty: (name, value) => {
  properties.set(name, value);
}}}, "nord");
process.stdout.write(JSON.stringify({
  palettes: SDS200_CARD_SYSTEM_PALETTES,
  options: SDS200_CARD_PALETTES.map(({value}) => value),
  config: requireCardConfig({palette: "nord", entities: {}}),
  properties: Object.fromEntries(properties),
}));
"""
    )

    assert result["palettes"] == expected
    assert result["options"] == ["theme", *expected]
    assert result["config"]["palette"] == "nord"
    assert result["properties"]["--sds200-card-background"] == "#2E3440"
    assert result["properties"]["--sds200-card-success"] == "#A3BE8C"


def test_compact_card_keeps_native_shell_and_clears_palette_on_theme_switch() -> None:
    result = run_card_javascript(
        """
function node(tag) {
  const styles = new Map();
  return {
    tag,
    styles,
    style: {
      setProperty: (name, value) => styles.set(name, value),
      removeProperty: (name) => styles.delete(name),
    },
    dataset: {},
    children: [],
    append(...children) {
      this.children.push(...children);
      for (const child of children) child.parentNode = this;
    },
    get firstElementChild() { return this.children[0] ?? null; },
    get nextElementSibling() {
      const siblings = this.parentNode.children;
      return siblings[siblings.indexOf(this) + 1] ?? null;
    },
    remove() {
      const siblings = this.parentNode.children;
      siblings.splice(siblings.indexOf(this), 1);
      this.parentNode = null;
    },
    replaceChildren(...children) {
      for (const child of this.children) child.parentNode = null;
      this.children = [];
      this.append(...children);
    },
    isEqualNode(other) {
      return this.tag === other.tag && this.className === other.className &&
        this.textContent === other.textContent && this.children.length === other.children.length &&
        this.children.every((child, index) => child.isEqualNode(other.children[index]));
    },
    setAttribute() {},
  };
}

const card = Object.assign(Object.create(Sds200Card.prototype), {
  _card: null,
  ownerDocument: {createElement: node},
  shadowRoot: node("shadow-root"),
  _states: {},
});
const config = {
  type: "custom:sds200-card",
  uix: {class: "scanner"},
  entities: {
    channel: "sensor.fixture_scanner_channel",
    signal: "sensor.fixture_scanner_signal",
  },
  palette: "nord",
};
card.setConfig(config);
const shell = card.shadowRoot.children[1];
const paletteBackground = shell.styles.get("--sds200-card-background");
const extension = node("style");
shell.append(extension);

card._updateStates({"sensor.fixture_scanner_channel": {state: "Dispatch"}}, () => {});
const shellUnchanged = card.shadowRoot.children[1] === shell;
const content = shell.firstElementChild;
const header = content.firstElementChild;
const shownChannel = header.children[1].textContent;
card._updateStates({
  "sensor.fixture_scanner_channel": {state: "Dispatch"},
  "sensor.fixture_scanner_signal": {state: "4"},
}, () => {});
const unchangedHeaderRetained = content.firstElementChild === header;
const shownSignal = content.children[2].children[0].children[1].textContent;
card._updateStates({"sensor.fixture_scanner_channel": {state: "Mutual Aid"}}, () => {});
const changedHeaderReplaced = content.firstElementChild !== header &&
  content.firstElementChild.children[1].textContent === "Mutual Aid";

card.setConfig({...config, palette: "theme"});
process.stdout.write(JSON.stringify({
  shellTag: shell.tag,
  shellUnchanged,
  paletteBackground,
  restoredTheme: shell.dataset.palette === "theme" && shell.styles.size === 0,
  extensionRetained: shell.children.includes(extension),
  extensionConfig: card.config.uix,
  shownChannel,
  unchangedHeaderRetained,
  shownSignal,
  changedHeaderReplaced,
}));
"""
    )

    assert result == {
        "shellTag": "ha-card",
        "shellUnchanged": True,
        "paletteBackground": "#2E3440",
        "restoredTheme": True,
        "extensionRetained": True,
        "extensionConfig": {"class": "scanner"},
        "shownChannel": "Dispatch",
        "unchangedHeaderRetained": True,
        "shownSignal": "4",
        "changedHeaderReplaced": True,
    }


def test_lovelace_card_preserves_old_layout_when_new_details_are_unselected() -> None:
    text = card_text()

    assert "!this._config.entities[field]" in text
    for field in (
        "frequency",
        "modulation",
        "service_type",
        "tone_out_tone_a",
        "tone_out_tone_b",
        "talkgroup_id",
        "unit_id",
        "p25_status",
        "battery",
    ):
        assert f'"{field}",' in text


def test_lovelace_card_preserves_raw_telemetry_and_clears_missing_values() -> None:
    result = run_card_javascript(
        """
const card = Object.create(Sds200Card.prototype);
card._config = requireCardConfig({entities: {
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


def test_lovelace_card_presents_zero_tone_out_configuration_as_detect() -> None:
    text = card_text()

    assert "function toneOutDisplay(value)" in text
    assert 'Number(match[1]) === 0 ? "Detect" : value' in text
    assert '["tone_out_tone_a", "tone_out_tone_b"].includes(field)' in text
    assert '["tone_out_tone_a", "Tone A"]' in text
    assert '["tone_out_tone_b", "Tone B"]' in text


def test_lovelace_card_uses_supported_state_context_subscription() -> None:
    text = card_text()

    assert "new CustomEvent(" in text
    assert '"context-request"' in text
    assert 'event.context = "states";' in text
    assert "event.subscribe = true;" in text
    assert "event.callback = (states, unsubscribe) => {" in text
    assert "disconnectedCallback()" in text
    assert "const unsubscribe = this._unsubscribe;" in text
    assert "unsubscribe();" in text

    assert "set hass(value)" not in text
    assert "this._hass.states" not in text


def test_compact_remount_clears_previous_states_until_context_is_available() -> None:
    result = run_card_javascript(
        """
const rendered = [];
let provider = {state: "Previous channel"};
let unsubscribed = 0;
const card = Object.assign(Object.create(Sds200Card.prototype), {
  _config: requireCardConfig({entities: {channel: "sensor.scanner_channel"}}),
  _states: {},
  _unsubscribe: null,
  _render() {
    rendered.push(this._stateText("channel"));
  },
  dispatchEvent(event) {
    if (provider) {
      event.callback({"sensor.scanner_channel": provider}, () => { unsubscribed += 1; });
    }
  },
});
card._updateStates = card._updateStates.bind(card);
card.connectedCallback();
card.disconnectedCallback();
provider = null;
card.connectedCallback();
card.disconnectedCallback();
provider = {state: "New channel"};
card.connectedCallback();
card.disconnectedCallback();
process.stdout.write(JSON.stringify({rendered, unsubscribed}));
"""
    )

    assert result == {
        "rendered": ["Previous channel", "Previous channel", "—", "New channel", "New channel"],
        "unsubscribed": 2,
    }


def test_compact_remount_rejects_retired_state_context_callbacks() -> None:
    result = run_card_javascript(
        """
const requests = [];
const released = {old: 0, rotated: 0, retired: 0, fresh: 0};
const card = Object.assign(Object.create(Sds200Card.prototype), {
  _config: requireCardConfig({entities: {channel: "sensor.scanner_channel"}}),
  _states: {},
  _unsubscribe: null,
  _render() {},
  dispatchEvent(event) { requests.push(event); },
});
card._updateStates = card._updateStates.bind(card);
card.connectedCallback();
const oldRelease = () => { released.old += 1; };
requests[0].callback(
  {"sensor.scanner_channel": {state: "Initial channel"}},
  oldRelease,
);
requests[0].callback(
  {"sensor.scanner_channel": {state: "Handleless update"}},
);
const afterHandlelessUpdate = {
  value: card._stateText("channel"),
  released: {...released},
};
const rotatedRelease = () => { released.rotated += 1; };
requests[0].callback(
  {"sensor.scanner_channel": {state: "Current rotated channel"}},
  rotatedRelease,
);
const afterRotation = {
  value: card._stateText("channel"),
  released: {...released},
};
card.disconnectedCallback();
card.disconnectedCallback();
const afterDisconnect = card._stateText("channel");
requests[0].callback(
  {"sensor.scanner_channel": {state: "Late retired channel"}},
  oldRelease,
);
requests[0].callback(
  {"sensor.scanner_channel": {state: "Second retired channel"}},
  () => { released.retired += 1; },
);
const afterRetired = {
  value: card._stateText("channel"),
  unsubscribe: card._unsubscribe,
};
card.connectedCallback();
const waiting = card._stateText("channel");
requests[1].callback(
  {"sensor.scanner_channel": {state: "Fresh channel"}},
  () => { released.fresh += 1; },
);
const fresh = card._stateText("channel");
card.disconnectedCallback();
process.stdout.write(JSON.stringify({
  afterHandlelessUpdate,
  afterRotation,
  afterDisconnect,
  afterRetired: {
    value: afterRetired.value,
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
            "value": "Handleless update",
            "released": {"old": 0, "rotated": 0, "retired": 0, "fresh": 0},
        },
        "afterRotation": {
            "value": "Current rotated channel",
            "released": {"old": 1, "rotated": 0, "retired": 0, "fresh": 0},
        },
        "afterDisconnect": "—",
        "afterRetired": {"value": "—", "unsubscribe": None},
        "waiting": "—",
        "fresh": "Fresh channel",
        "requestCount": 2,
        "released": {"old": 1, "rotated": 1, "retired": 1, "fresh": 1},
    }


def test_compact_keeps_rendered_text_on_unrelated_context_updates() -> None:
    result = run_card_javascript(
        """
const rendered = [];
let released = null;
const card = Object.assign(Object.create(Sds200Card.prototype), {
  _config: requireCardConfig({entities: {site: "sensor.scanner_site"}}),
  _states: {},
  _unsubscribe: null,
  _render() {
    rendered.push(this._stateText("site"));
  },
});
card._updateStates({"sensor.scanner_site": {state: "Regional Site"}}, () => {
  released = "initial";
});
card._updateStates({
  "sensor.scanner_site": {state: "Regional Site", attributes: {synthetic: true}},
  "sensor.outside_temperature": {state: "17"},
}, () => { released = "unchanged"; });
const unrelated = card._states["sensor.outside_temperature"].state;
const interim = rendered.slice();
card._updateStates({}, null);
card._updateStates({"sensor.scanner_site": {state: "unknown"}}, null);
card._updateStates({"sensor.scanner_site": {state: "unavailable"}}, null);
const recorded = card._states["sensor.scanner_site"].state;
card._updateStates({"sensor.scanner_site": {state: "Alternate Site"}}, () => {
  released = "current";
});
card.disconnectedCallback();
process.stdout.write(JSON.stringify({interim, rendered, unrelated, recorded, released}));
"""
    )

    assert result == {
        "interim": ["Regional Site"],
        "rendered": ["Regional Site", "—", "Alternate Site"],
        "unrelated": "17",
        "recorded": "unavailable",
        "released": "current",
    }



def test_lovelace_card_has_sections_grid_sizing() -> None:
    text = card_text()

    assert "getGridOptions()" in text
    assert "columns: 6" in text
    assert "min_columns: 3" in text


def test_lovelace_card_remains_read_only_and_transport_free() -> None:
    text = card_text()

    for forbidden in (
        "innerHTML",
        "fetch(",
        "XMLHttpRequest",
        "WebSocket",
        "callService",
        "callApi",
        "callWS",
    ):
        assert forbidden not in text


def test_lovelace_card_registers_with_card_picker() -> None:
    text = card_text()

    assert "window.customCards" in text
    assert "customElements.define" in text
    assert 'name: "SDS200 Scanner"' in text
    assert "documentationURL:" in text


def test_lovelace_card_install_copies_packaged_asset_atomically(
    tmp_path: Path,
) -> None:
    target = lovelace_target(tmp_path)

    installed = install_home_assistant_lovelace_card(target)

    assert installed == target
    assert target.is_file()
    assert target.stat().st_mode & 0o777 == 0o644

    text = target.read_text(encoding="utf-8")
    assert text == card_text()


def test_lovelace_card_install_is_idempotent(
    tmp_path: Path,
) -> None:
    target = lovelace_target(tmp_path)

    first = install_home_assistant_lovelace_card(target)
    before = target.stat()

    second = install_home_assistant_lovelace_card(target)
    after = target.stat()

    assert first == second == target
    assert before.st_ino == after.st_ino
    assert before.st_mtime_ns == after.st_mtime_ns


def test_lovelace_card_install_normalizes_existing_file_mode(
    tmp_path: Path,
) -> None:
    target = lovelace_target(tmp_path)

    install_home_assistant_lovelace_card(target)
    target.chmod(0o600)

    install_home_assistant_lovelace_card(target)

    assert target.stat().st_mode & 0o777 == 0o644


def test_lovelace_card_install_replaces_stale_regular_file(
    tmp_path: Path,
) -> None:
    target = lovelace_target(tmp_path)
    target.parent.mkdir(parents=True)
    target.write_text(
        "old card",
        encoding="utf-8",
    )

    install_home_assistant_lovelace_card(target)

    assert target.read_text(encoding="utf-8") == card_text()


@pytest.mark.parametrize(
    "symlink_part",
    [
        "www",
        "sds200",
        "sds200-card.js",
    ],
)
def test_lovelace_card_install_refuses_symlink_paths(
    tmp_path: Path,
    symlink_part: str,
) -> None:
    homeassistant = tmp_path / "homeassistant"
    www = homeassistant / "www"
    card_directory = www / "sds200"
    target = card_directory / HOME_ASSISTANT_LOVELACE_CARD_FILENAME
    outside = tmp_path / "outside"

    homeassistant.mkdir()
    outside.mkdir()

    if symlink_part == "www":
        www.symlink_to(
            outside,
            target_is_directory=True,
        )
    elif symlink_part == "sds200":
        www.mkdir()
        card_directory.symlink_to(
            outside,
            target_is_directory=True,
        )
    else:
        card_directory.mkdir(parents=True)
        outside_file = outside / "outside.js"
        outside_file.write_text(
            "outside",
            encoding="utf-8",
        )
        target.symlink_to(outside_file)

    with pytest.raises(
        SDS200Error,
        match="refuses symlinks",
    ):
        install_home_assistant_lovelace_card(target)


def test_lovelace_card_install_rejects_relative_destination() -> None:
    with pytest.raises(
        ValueError,
        match="must be absolute",
    ):
        install_home_assistant_lovelace_card(Path("www/sds200/sds200-card.js"))


def test_lovelace_card_install_rejects_other_filename(
    tmp_path: Path,
) -> None:
    with pytest.raises(
        ValueError,
        match="must use",
    ):
        install_home_assistant_lovelace_card(tmp_path / "other-card.js")


def test_lovelace_card_install_leaves_no_temporary_file(
    tmp_path: Path,
) -> None:
    target = lovelace_target(tmp_path)

    install_home_assistant_lovelace_card(target)

    assert list(target.parent.glob(".*.tmp")) == []


def test_lovelace_card_install_preserves_unrelated_files(
    tmp_path: Path,
) -> None:
    card_directory = tmp_path / "homeassistant" / "www" / "sds200"
    card_directory.mkdir(parents=True)

    unrelated = card_directory / "notes.txt"
    unrelated.write_text(
        "keep",
        encoding="utf-8",
    )

    install_home_assistant_lovelace_card(card_directory / HOME_ASSISTANT_LOVELACE_CARD_FILENAME)

    assert unrelated.read_text(encoding="utf-8") == "keep"
