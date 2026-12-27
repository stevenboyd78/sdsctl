from __future__ import annotations

import json

import pytest

from sds200 import (
    DAEMON_API_PROTOCOL,
    DAEMON_API_VERSION,
    DAEMON_MQTT_HOME_ASSISTANT_SUPPORT_URL,
    DaemonMqttConfiguration,
    DaemonMqttHomeAssistantConfiguration,
    build_home_assistant_device_discovery,
)
from sds200.daemon_mqtt_home_assistant import (
    build_home_assistant_control_request,
    home_assistant_control_topics,
)

SNAPSHOT: dict[str, object] = {
    "state": "running",
    "scanner_endpoint": "192.0.2.25:50536",
    "scanner_model": "SDS200",
    "scanner_firmware": "1.26.01",
    "scanner_connected": True,
    "radio_state": {
        "screen_kind": "tone_out",
        "system": "County",
        "department": "Dispatch",
        "site": "North",
        "channel": "Primary",
        "channel_number": 3,
        "frequency": "155.2500 MHz",
        "modulation": "NFM",
        "service_type": "Fire Dispatch",
        "tone_out_tone_a": "600.9Hz",
        "tone_out_tone_b": "0.0Hz",
        "talkgroup_id": "TGID:000123",
        "unit_id": "UID:000045",
        "p25_status": "unrecognized status",
        "battery": 0,
        "signal": 4,
        "rssi": -83.0,
    },
    "audio": {
        "running": True,
    },
    "recording": {
        "status": "idle",
        "active": False,
    },
}


def enabled_config(
    *,
    topic_prefix: str = "radio/sds200",
    discovery_prefix: str = "homeassistant",
    qos: int = 1,
    controls_enabled: bool = False,
) -> DaemonMqttConfiguration:
    return DaemonMqttConfiguration(
        host="mqtt.example.test",
        topic_prefix=topic_prefix,
        qos=qos,  # type: ignore[arg-type]
        home_assistant=DaemonMqttHomeAssistantConfiguration(
            enabled=True,
            discovery_prefix=discovery_prefix,
            controls_enabled=controls_enabled,
        ),
    )


def test_discovery_is_disabled_by_default() -> None:
    assert (
        build_home_assistant_device_discovery(
            DaemonMqttConfiguration(host="mqtt.example.test"),
            SNAPSHOT,
        )
        is None
    )


@pytest.mark.parametrize(
    ("model", "maximum"),
    [("SDS100", 15), ("SDS150GBT", 15), ("SDS200", 19), ("unknown", 15), (None, 15)],
)
def test_scanner_squelch_is_fixed_read_only_diagnostic(
    model: str | None, maximum: int,
) -> None:
    discovery = build_home_assistant_device_discovery(
        enabled_config(),
        {**SNAPSHOT, "scanner_model": model},
    )
    assert discovery is not None
    condition = (
        "value_json is mapping and value_json.squelch is integer and "
        f"0 <= value_json.squelch <= {maximum}"
    )
    assert json.loads(discovery.payload)["components"]["scanner_squelch"] == {
        "platform": "sensor",
        "name": "Scanner Squelch (Last Reported)",
        "unique_id": "sds200_mqtt_a699eb0a0c0e654f5a52_scanner_squelch",
        "entity_category": "diagnostic",
        "enabled_by_default": False,
        "state_topic": "radio/sds200/state/radio",
        "value_template": f"{{{{ value_json.squelch if {condition} else none }}}}",
        "availability": [
            {"topic": "radio/sds200/availability"},
            {
                "topic": "radio/sds200/state/scanner/connection",
                "value_template": (
                    "{{ 'online' if value_json is mapping and "
                    "value_json.scanner_connected is true else 'offline' }}"
                ),
            },
            {
                "topic": "radio/sds200/state/radio",
                "value_template": f"{{{{ 'online' if {condition} else 'offline' }}}}",
            },
        ],
        "availability_mode": "all",
    }


def test_psi_activity_discovery_is_optional_read_only_and_uses_existing_state() -> None:
    config = enabled_config(topic_prefix="fixture/scanner")
    unavailable = build_home_assistant_device_discovery(config, SNAPSHOT)
    assert unavailable is not None
    activity_reported = "value_json is mapping and value_json.psi_active is boolean"
    scanner_connected = "value_json is mapping and value_json.scanner_connected is true"
    document = json.loads(unavailable.payload)
    components = document["components"]

    assert len(components) == 31
    assert sum(component.get("enabled_by_default", True) for component in components.values()) == 22
    assert components["psi_active"] == {
        "platform": "binary_sensor",
        "name": "PSI Activity",
        "unique_id": components["scanner_connected"]["unique_id"].removesuffix(
            "_scanner_connected"
        ) + "_psi_active",
        "entity_category": "diagnostic",
        "enabled_by_default": False,
        "state_topic": "fixture/scanner/state/scanner/info",
        "value_template": (
            f"{{{{ ('ON' if value_json.psi_active else 'OFF') if {activity_reported} "
            "else none }}"
        ),
        "availability": [
            {"topic": "fixture/scanner/availability"},
            {
                "topic": "fixture/scanner/state/scanner/connection",
                "value_template": (
                    f"{{{{ 'online' if {scanner_connected} else 'offline' }}}}"
                ),
            },
            {
                "topic": "fixture/scanner/state/scanner/info",
                "value_template": (
                    f"{{{{ 'online' if {activity_reported} else 'offline' }}}}"
                ),
            },
        ],
        "availability_mode": "all",
    }
    for active in (False, True):
        assert build_home_assistant_device_discovery(
            config, {**SNAPSHOT, "psi_active": active},
        ) == unavailable


def test_device_discovery_uses_stable_topic_identity_and_read_only_entities() -> None:
    discovery = build_home_assistant_device_discovery(
        enabled_config(),
        SNAPSHOT,
    )

    assert discovery is not None
    assert discovery.topic == (
        "homeassistant/device/sds200_a699eb0a0c0e654f5a52/config"
    )
    assert discovery.retain is False

    payload = json.loads(discovery.payload)
    assert payload["device"] == {
        "identifiers": ["sds200-mqtt-a699eb0a0c0e654f5a52"],
        "manufacturer": "Uniden",
        "model": "SDS200",
        "name": "Uniden SDS200",
        "sw_version": "1.26.01",
    }
    assert payload["origin"] == {
        "name": "sds200",
        "support_url": DAEMON_MQTT_HOME_ASSISTANT_SUPPORT_URL,
    }
    assert payload["availability"] == [
        {"topic": "radio/sds200/availability"}
    ]
    assert "availability_topic" not in payload
    assert payload["availability_mode"] == "all"
    assert payload["payload_available"] == "online"
    assert payload["payload_not_available"] == "offline"
    assert payload["qos"] == 1

    components = payload["components"]
    assert set(components) == {
        "daemon_state",
        "daemon_started_at",
        "scanner_connected",
        "psi_active",
        "screen_kind",
        "weather_mode",
        "close_call_screen",
        "channel_kind",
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
        "scanner_muted",
        "scanner_volume",
        "configured_audio_outputs",
        "recording_active",
        "recording_status",
        "scanner_squelch",
    }
    assert all(
        component["unique_id"].startswith(
            "sds200_mqtt_a699eb0a0c0e654f5a52_"
        )
        for component in components.values()
    )
    assert all("command_topic" not in component for component in components.values())

    existing_topics = {
        "daemon_state": "radio/sds200/state/daemon",
        "scanner_connected": "radio/sds200/state/scanner/connection",
        "screen_kind": "radio/sds200/state/radio",
        "system": "radio/sds200/state/radio",
        "department": "radio/sds200/state/radio",
        "channel": "radio/sds200/state/radio",
        "signal": "radio/sds200/state/radio",
        "rssi": "radio/sds200/state/radio",
        "audio_running": "radio/sds200/state/audio",
        "recording_active": "radio/sds200/state/recording",
        "recording_status": "radio/sds200/state/recording",
    }
    for key, state_topic in existing_topics.items():
        assert components[key]["unique_id"] == (
            "sds200_mqtt_a699eb0a0c0e654f5a52_"
            f"{key}"
        )
        assert components[key]["state_topic"] == state_topic

    assert components["scanner_connected"] == {
        "device_class": "connectivity",
        "entity_category": "diagnostic",
        "name": "Scanner Connection",
        "platform": "binary_sensor",
        "state_topic": "radio/sds200/state/scanner/connection",
        "unique_id": (
            "sds200_mqtt_a699eb0a0c0e654f5a52_scanner_connected"
        ),
        "value_template": (
            "{{ 'ON' if value_json.scanner_connected else 'OFF' }}"
        ),
    }
    assert components["rssi"] == {
        "device_class": "signal_strength",
        "name": "RSSI",
        "platform": "sensor",
        "state_class": "measurement",
        "state_topic": "radio/sds200/state/radio",
        "unique_id": "sds200_mqtt_a699eb0a0c0e654f5a52_rssi",
        "unit_of_measurement": "dBm",
        "value_template": "{{ value_json.rssi }}",
    }
    assert components["screen_kind"] == {
        "name": "Screen Kind",
        "platform": "sensor",
        "state_topic": "radio/sds200/state/radio",
        "unique_id": "sds200_mqtt_a699eb0a0c0e654f5a52_screen_kind",
        "value_template": (
            "{{ value_json.screen_kind | default('unknown', true) }}"
        ),
    }

    for key, label in (
        ("site", "Site"),
        ("channel_number", "Channel Number"),
        ("frequency", "Frequency"),
        ("modulation", "Modulation"),
        ("service_type", "Service Type"),
        ("tone_out_tone_a", "Tone-Out Tone A"),
        ("tone_out_tone_b", "Tone-Out Tone B"),
        ("talkgroup_id", "Talkgroup ID"),
        ("unit_id", "Unit ID"),
        ("p25_status", "P25 Status (Reported)"),
        ("battery", "Battery (Raw)"),
    ):
        assert components[key] == {
            "availability": [
                {"topic": "radio/sds200/availability"},
                {
                    "topic": "radio/sds200/state/radio",
                    "value_template": (
                        f"{{{{ 'online' if value_json.{key} "
                        "| default(none) not in [none, ''] "
                        "else 'offline' }}"
                    ),
                },
            ],
            "availability_mode": "all",
            "name": label,
            "platform": "sensor",
            "state_topic": "radio/sds200/state/radio",
            "unique_id": (
                "sds200_mqtt_a699eb0a0c0e654f5a52_"
                f"{key}"
            ),
            "value_template": f"{{{{ value_json.{key} }}}}",
        }


def test_optional_radio_sensors_are_fixed_when_current_fields_are_absent() -> None:
    snapshot = dict(SNAPSHOT)
    snapshot["radio_state"] = {}

    discovery = build_home_assistant_device_discovery(
        enabled_config(),
        snapshot,
    )

    assert discovery is not None
    components = json.loads(discovery.payload)["components"]
    assert {
        "site",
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
    } <= set(components)
    assert all(
        components[key]["availability_mode"] == "all"
        for key in (
            "site",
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
        )
    )
    assert components["screen_kind"]["value_template"] == (
        "{{ value_json.screen_kind | default('unknown', true) }}"
    )
    assert "availability" not in components["screen_kind"]


def test_weather_mode_diagnostic_is_fixed_and_uses_existing_state_topics() -> None:
    discovery = build_home_assistant_device_discovery(enabled_config(), SNAPSHOT)

    assert discovery is not None
    sensor = json.loads(discovery.payload)["components"]["weather_mode"]
    reported = (
        "value_json is mapping and value_json.screen_kind | default(none) == 'weather' and "
        "value_json.weather_mode is string and value_json.weather_mode | trim != ''"
    )
    assert sensor == {
        "platform": "sensor",
        "name": "Weather Mode (Last Reported)",
        "unique_id": "sds200_mqtt_a699eb0a0c0e654f5a52_weather_mode",
        "entity_category": "diagnostic",
        "enabled_by_default": False,
        "state_topic": "radio/sds200/state/radio",
        "value_template": f"{{{{ value_json.weather_mode if {reported} else none }}}}",
        "availability": [
            {"topic": "radio/sds200/availability"},
            {
                "topic": "radio/sds200/state/scanner/connection",
                "value_template": (
                    "{{ 'online' if value_json is mapping and "
                    "value_json.scanner_connected is true else 'offline' }}"
                ),
            },
            {
                "topic": "radio/sds200/state/radio",
                "value_template": f"{{{{ 'online' if {reported} else 'offline' }}}}",
            },
        ],
        "availability_mode": "all",
    }

    weather_snapshot = {
        **SNAPSHOT,
        "radio_state": {"screen_kind": "weather", "weather_mode": "Monitor Weather"},
    }
    assert build_home_assistant_device_discovery(enabled_config(), weather_snapshot) == discovery


def test_close_call_screen_diagnostic_uses_qualified_literal_screen_ids() -> None:
    config = enabled_config(topic_prefix="scanner/main")
    discovery = build_home_assistant_device_discovery(config, SNAPSHOT)

    assert discovery is not None
    sensor = json.loads(discovery.payload)["components"]["close_call_screen"]
    radio_topic = "scanner/main/state/radio"
    reported = (
        "value_json is mapping and "
        "value_json.mode | default(none) == 'Close Call Only' and "
        "value_json.screen_kind | default(none) == 'close_call' and "
        "value_json.screen | default(none) in ['cc_searching', 'close_call']"
    )
    assert sensor == {
        "platform": "sensor",
        "name": "Close Call Screen (Last Reported)",
        "unique_id": "sds200_mqtt_1e17f426454a09a198cb_close_call_screen",
        "entity_category": "diagnostic",
        "enabled_by_default": False,
        "state_topic": radio_topic,
        "value_template": f"{{{{ value_json.screen if {reported} else none }}}}",
        "availability": [
            {"topic": "scanner/main/availability"},
            {
                "topic": "scanner/main/state/scanner/connection",
                "value_template": (
                    "{{ 'online' if value_json is mapping and "
                    "value_json.scanner_connected is true else 'offline' }}"
                ),
            },
            {
                "topic": radio_topic,
                "value_template": f"{{{{ 'online' if {reported} else 'offline' }}}}",
            },
        ],
        "availability_mode": "all",
    }

    searching_snapshot = {
        **SNAPSHOT,
        "radio_state": {
            "mode": "Close Call Only",
            "screen_kind": "close_call",
            "screen": "cc_searching",
        },
    }
    assert build_home_assistant_device_discovery(config, searching_snapshot) == discovery


def test_channel_type_discovery_is_read_only_and_independent_of_current_radio_state() -> None:
    cfg = enabled_config(topic_prefix="scanner/secondary")
    discovery = build_home_assistant_device_discovery(cfg, SNAPSHOT)
    assert discovery is not None
    sensor = json.loads(discovery.payload)["components"]["channel_kind"]
    assert sensor["name"] == "Channel Type (Last Reported)"
    assert sensor["unique_id"].endswith("_channel_kind")
    assert sensor["platform"] == "sensor"
    assert sensor["entity_category"] == "diagnostic"
    assert sensor["enabled_by_default"] is False
    assert sensor["state_topic"] == "scanner/secondary/state/radio"
    assert "command_topic" not in sensor
    assert sensor["availability_mode"] == "all"
    assert [gate["topic"] for gate in sensor["availability"]] == [
        "scanner/secondary/availability",
        "scanner/secondary/state/scanner/connection",
        "scanner/secondary/state/radio",
    ]
    for state in ({}, {"channel_kind": "TGID"}, {"channel_kind": "future_kind"}):
        changed = {**SNAPSHOT, "radio_state": state}
        assert build_home_assistant_device_discovery(cfg, changed) == discovery


def test_scanner_mute_uses_a_fixed_read_only_last_reported_entity() -> None:
    discovery = build_home_assistant_device_discovery(enabled_config(), SNAPSHOT)

    assert discovery is not None
    sensor = json.loads(discovery.payload)["components"]["scanner_muted"]
    radio_topic = "radio/sds200/state/radio"
    reported = (
        "value_json is mapping and value_json.mute is string and "
        "value_json.mute in ['Mute', 'Unmute']"
    )
    assert sensor == {
        "platform": "binary_sensor",
        "name": "Scanner Mute (Last Reported)",
        "unique_id": "sds200_mqtt_a699eb0a0c0e654f5a52_scanner_muted",
        "entity_category": "diagnostic",
        "enabled_by_default": False,
        "state_topic": radio_topic,
        "value_template": (
            "{{ ('ON' if value_json.mute == 'Mute' else 'OFF') "
            f"if {reported} else none }}}}"
        ),
        "availability": [
            {"topic": "radio/sds200/availability"},
            {
                "topic": "radio/sds200/state/scanner/connection",
                "value_template": (
                    "{{ 'online' if value_json is mapping and "
                    "value_json.scanner_connected is true else 'offline' }}"
                ),
            },
            {
                "topic": radio_topic,
                "value_template": f"{{{{ 'online' if {reported} else 'offline' }}}}",
            },
        ],
        "availability_mode": "all",
    }
    for value in ("Mute", "Unmute", "future", None):
        snapshot = {**SNAPSHOT, "radio_state": {"mute": value}}
        assert build_home_assistant_device_discovery(enabled_config(), snapshot) == discovery


@pytest.mark.parametrize(
    ("model", "maximum"),
    [("SDS200", 29), ("SDS100", 15), ("SDS150GBT", 15), ("future", 29), (None, 29)],
)
def test_scanner_volume_is_a_fixed_optional_diagnostic(model: str | None, maximum: int) -> None:
    snapshot = {**SNAPSHOT, "scanner_model": model}
    discovery = build_home_assistant_device_discovery(enabled_config(), snapshot)

    assert discovery is not None
    sensor = json.loads(discovery.payload)["components"]["scanner_volume"]
    radio_topic = "radio/sds200/state/radio"
    reported = (
        "value_json is mapping and value_json.volume is integer and "
        f"0 <= value_json.volume <= {maximum}"
    )
    assert sensor == {
        "platform": "sensor",
        "name": "Scanner Volume (Last Reported)",
        "unique_id": "sds200_mqtt_a699eb0a0c0e654f5a52_scanner_volume",
        "entity_category": "diagnostic",
        "enabled_by_default": False,
        "state_topic": radio_topic,
        "value_template": f"{{{{ value_json.volume if {reported} else none }}}}",
        "availability": [
            {"topic": "radio/sds200/availability"},
            {
                "topic": "radio/sds200/state/scanner/connection",
                "value_template": (
                    "{{ 'online' if value_json is mapping and "
                    "value_json.scanner_connected is true else 'offline' }}"
                ),
            },
            {
                "topic": radio_topic,
                "value_template": f"{{{{ 'online' if {reported} else 'offline' }}}}",
            },
        ],
        "availability_mode": "all",
    }
    for volume in (0, maximum, None):
        changed = {**snapshot, "radio_state": {"volume": volume}}
        assert build_home_assistant_device_discovery(enabled_config(), changed) == discovery


def test_daemon_start_time_is_a_fixed_optional_diagnostic() -> None:
    config = enabled_config(topic_prefix="fixture/scanner")
    discovery = build_home_assistant_device_discovery(config, SNAPSHOT)
    assert discovery is not None

    components = json.loads(discovery.payload)["components"]
    sensor = components["daemon_started_at"]
    daemon_topic = "fixture/scanner/state/daemon"
    assert sensor == {
        "platform": "sensor",
        "name": "Daemon Started At (Last Reported)",
        "unique_id": components["daemon_state"]["unique_id"].removesuffix(
            "_daemon_state"
        ) + "_daemon_started_at",
        "device_class": "timestamp",
        "entity_category": "diagnostic",
        "enabled_by_default": False,
        "state_topic": daemon_topic,
        "value_template": (
            "{% set started = as_datetime(value_json.started_at, none) "
            "if value_json is mapping and value_json.state | default(none) == 'running' "
            "and value_json.started_at is string else none %}"
            "{{ value_json.started_at if started is not none and started.tzinfo is not none "
            "else none }}"
        ),
        "availability": [
            {"topic": "fixture/scanner/availability"},
            {
                "topic": daemon_topic,
                "value_template": (
                    "{% set started = as_datetime(value_json.started_at, none) "
                    "if value_json is mapping and value_json.state | default(none) == 'running' "
                    "and value_json.started_at is string else none %}"
                    "{{ 'online' if started is not none and started.tzinfo is not none "
                    "else 'offline' }}"
                ),
            },
        ],
        "availability_mode": "all",
    }
    later_snapshot = {
        **SNAPSHOT,
        "started_at": "2026-10-01T12:34:56+00:00",
        "scanner_connected": False,
    }
    assert build_home_assistant_device_discovery(config, later_snapshot) == discovery


def test_configured_audio_outputs_is_a_fixed_optional_diagnostic() -> None:
    discovery = build_home_assistant_device_discovery(enabled_config(), SNAPSHOT)

    assert discovery is not None
    sensor = json.loads(discovery.payload)["components"]["configured_audio_outputs"]
    count_topic = "radio/sds200/state/configured_audio_outputs"
    reported = (
        "value_json is mapping and value_json.count is integer and value_json.count >= 0"
    )
    assert sensor == {
        "platform": "sensor",
        "name": "Configured Audio Outputs",
        "unique_id": "sds200_mqtt_a699eb0a0c0e654f5a52_configured_audio_outputs",
        "entity_category": "diagnostic",
        "enabled_by_default": False,
        "state_topic": count_topic,
        "value_template": f"{{{{ value_json.count if {reported} else none }}}}",
        "availability": [
            {"topic": "radio/sds200/availability"},
            {
                "topic": count_topic,
                "value_template": f"{{{{ 'online' if {reported} else 'offline' }}}}",
            },
        ],
        "availability_mode": "all",
    }


def test_discovery_honors_configured_prefix_and_qos() -> None:
    discovery = build_home_assistant_device_discovery(
        enabled_config(
            topic_prefix="scanner/main",
            discovery_prefix="ha",
            qos=2,
        ),
        SNAPSHOT,
    )

    assert discovery is not None
    payload = json.loads(discovery.payload)
    assert discovery.topic.startswith("ha/device/sds200_")
    assert payload["availability"] == [
        {"topic": "scanner/main/availability"}
    ]
    assert "availability_topic" not in payload
    assert payload["availability_mode"] == "all"
    assert payload["qos"] == 2
    assert payload["components"]["channel"]["state_topic"] == (
        "scanner/main/state/radio"
    )


def test_discovery_adds_deliberate_home_assistant_control_entities() -> None:
    discovery = build_home_assistant_device_discovery(
        enabled_config(controls_enabled=True),
        SNAPSHOT,
    )

    assert discovery is not None
    payload = json.loads(discovery.payload)

    assert "availability_topic" not in payload
    assert payload["availability"] == [
        {"topic": "radio/sds200/availability"}
    ]
    assert payload["availability_mode"] == "all"

    components = payload["components"]
    assert set(components) == {
        "daemon_state",
        "daemon_started_at",
        "scanner_connected",
        "psi_active",
        "screen_kind",
        "weather_mode",
        "close_call_screen",
        "channel_kind",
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
        "scanner_muted",
        "scanner_volume",
        "configured_audio_outputs",
        "recording_active",
        "recording_status",
        "scanner_squelch",
        "system_hold",
        "department_hold",
        "site_hold",
        "channel_hold",
        "previous_channel",
        "next_channel",
        "scanner_reconnect",
    }

    assert components["system_hold"] == {
        "availability": [
            {"topic": "radio/sds200/availability"},
            {
                "topic": "radio/sds200/state/scanner/connection",
                "value_template": (
                    "{{ 'online' if value_json.scanner_connected "
                    "else 'offline' }}"
                ),
            },
            {
                "topic": "radio/sds200/state/radio",
                "value_template": (
                    "{{ 'online' if value_json.system_hold "
                    "in ['On', 'Off'] else 'offline' }}"
                ),
            },
        ],
        "availability_mode": "all",
        "command_topic": (
            "radio/sds200/home_assistant/control/hold/system"
        ),
        "name": "System Hold",
        "optimistic": False,
        "payload_off": "OFF",
        "payload_on": "ON",
        "platform": "switch",
        "qos": 0,
        "retain": False,
        "state_off": "Off",
        "state_on": "On",
        "state_topic": "radio/sds200/state/radio",
        "unique_id": (
            "sds200_mqtt_a699eb0a0c0e654f5a52_system_hold"
        ),
        "value_template": "{{ value_json.system_hold }}",
    }
    assert components["scanner_reconnect"] == {
        "command_topic": (
            "radio/sds200/home_assistant/control/reconnect"
        ),
        "name": "Reconnect Scanner",
        "payload_press": "PRESS",
        "platform": "button",
        "qos": 0,
        "retain": False,
        "unique_id": (
            "sds200_mqtt_a699eb0a0c0e654f5a52_scanner_reconnect"
        ),
    }

    navigation_availability = [
        {"topic": "radio/sds200/availability"},
        {
            "topic": "radio/sds200/state/scanner/connection",
            "value_template": (
                "{{ 'online' if value_json.scanner_connected "
                "else 'offline' }}"
            ),
        },
        {
            "topic": "radio/sds200/state/radio",
            "value_template": (
                "{{ 'online' if value_json.channel_kind in "
                "['TGID', 'ConvFrequency'] and "
                "value_json.channel_index is number and "
                "0 <= value_json.channel_index < 4294967295 "
                "else 'offline' }}"
            ),
        },
    ]

    for direction, label in (
        ("previous", "Previous Channel"),
        ("next", "Next Channel"),
    ):
        assert components[f"{direction}_channel"] == {
            "availability": navigation_availability,
            "availability_mode": "all",
            "command_topic": (
                "radio/sds200/home_assistant/control/"
                f"{direction}/channel"
            ),
            "name": label,
            "payload_press": "PRESS",
            "platform": "button",
            "qos": 0,
            "retain": False,
            "unique_id": (
                "sds200_mqtt_a699eb0a0c0e654f5a52_"
                f"{direction}_channel"
            ),
        }

    for scope in (
        "system",
        "department",
        "site",
        "channel",
    ):
        availability = components[f"{scope}_hold"]["availability"]

        assert availability[-1] == {
            "topic": "radio/sds200/state/radio",
            "value_template": (
                f"{{{{ 'online' if value_json.{scope}_hold "
                "in ['On', 'Off'] else 'offline' }}"
            ),
        }

    command_topics = {
        component["command_topic"]
        for component in components.values()
        if "command_topic" in component
    }
    assert command_topics == {
        "radio/sds200/home_assistant/control/hold/system",
        "radio/sds200/home_assistant/control/hold/department",
        "radio/sds200/home_assistant/control/hold/site",
        "radio/sds200/home_assistant/control/hold/channel",
        "radio/sds200/home_assistant/control/previous/channel",
        "radio/sds200/home_assistant/control/next/channel",
        "radio/sds200/home_assistant/control/reconnect",
    }
    assert "radio/sds200/commands" not in command_topics


def test_home_assistant_control_translation_uses_fresh_daemon_envelopes() -> None:
    config = enabled_config(controls_enabled=True)

    assert home_assistant_control_topics(config) == (
        "radio/sds200/home_assistant/control/hold/system",
        "radio/sds200/home_assistant/control/hold/department",
        "radio/sds200/home_assistant/control/hold/site",
        "radio/sds200/home_assistant/control/hold/channel",
        "radio/sds200/home_assistant/control/previous/channel",
        "radio/sds200/home_assistant/control/next/channel",
        "radio/sds200/home_assistant/control/reconnect",
    )

    assert build_home_assistant_control_request(
        config,
        "radio/sds200/home_assistant/control/hold/channel",
        b"ON",
        request_id="home-assistant-control-1",
    ) == {
        "operation": "scanner.hold_state",
        "params": {
            "held": True,
            "scope": "channel",
        },
        "protocol": DAEMON_API_PROTOCOL,
        "request_id": "home-assistant-control-1",
        "version": DAEMON_API_VERSION,
    }

    assert build_home_assistant_control_request(
        config,
        "radio/sds200/home_assistant/control/hold/channel",
        b"OFF",
        request_id="home-assistant-control-2",
    ) == {
        "operation": "scanner.hold_state",
        "params": {
            "held": False,
            "scope": "channel",
        },
        "protocol": DAEMON_API_PROTOCOL,
        "request_id": "home-assistant-control-2",
        "version": DAEMON_API_VERSION,
    }

    assert build_home_assistant_control_request(
        config,
        "radio/sds200/home_assistant/control/reconnect",
        b"PRESS",
        request_id="home-assistant-control-3",
    ) == {
        "operation": "scanner.reconnect",
        "params": {},
        "protocol": DAEMON_API_PROTOCOL,
        "request_id": "home-assistant-control-3",
        "version": DAEMON_API_VERSION,
    }


def test_home_assistant_navigation_translation_uses_current_channel() -> None:
    config = enabled_config(controls_enabled=True)

    assert build_home_assistant_control_request(
        config,
        "radio/sds200/home_assistant/control/previous/channel",
        b"PRESS",
        request_id="home-assistant-control-previous",
        radio_state={
            "channel_kind": "TGID",
            "channel_index": 400,
        },
    ) == {
        "operation": "scanner.previous",
        "params": {
            "first": 400,
            "target": "TGID",
        },
        "protocol": DAEMON_API_PROTOCOL,
        "request_id": "home-assistant-control-previous",
        "version": DAEMON_API_VERSION,
    }

    assert build_home_assistant_control_request(
        config,
        "radio/sds200/home_assistant/control/next/channel",
        b"PRESS",
        request_id="home-assistant-control-next",
        radio_state={
            "channel_kind": "ConvFrequency",
            "channel_index": 500,
        },
    ) == {
        "operation": "scanner.next",
        "params": {
            "first": 500,
            "target": "CFREQ",
        },
        "protocol": DAEMON_API_PROTOCOL,
        "request_id": "home-assistant-control-next",
        "version": DAEMON_API_VERSION,
    }


@pytest.mark.parametrize(
    "radio_state",
    [
        None,
        {
            "channel_kind": "SrchFrequency",
            "channel_index": 600,
        },
        {
            "channel_kind": "TGID",
            "channel_index": None,
        },
        {
            "channel_kind": "TGID",
            "channel_index": (1 << 32) - 1,
        },
    ],
)
def test_home_assistant_navigation_translation_rejects_unavailable_context(
    radio_state: dict[str, object] | None,
) -> None:
    config = enabled_config(controls_enabled=True)

    assert (
        build_home_assistant_control_request(
            config,
            "radio/sds200/home_assistant/control/next/channel",
            b"PRESS",
            request_id="navigation-unavailable",
            radio_state=radio_state,
        )
        is None
    )


def test_home_assistant_control_translation_is_exact_and_opt_in() -> None:
    disabled = enabled_config()
    enabled = enabled_config(controls_enabled=True)

    assert home_assistant_control_topics(disabled) == ()
    assert (
        build_home_assistant_control_request(
            disabled,
            "radio/sds200/home_assistant/control/reconnect",
            b"PRESS",
            request_id="disabled",
        )
        is None
    )
    assert (
        build_home_assistant_control_request(
            enabled,
            "radio/sds200/home_assistant/control/hold/system",
            b"on",
            request_id="wrong-case",
        )
        is None
    )
    assert (
        build_home_assistant_control_request(
            enabled,
            "radio/sds200/home_assistant/control/reconnect",
            b"press",
            request_id="wrong-button",
        )
        is None
    )
    assert (
        build_home_assistant_control_request(
            enabled,
            "radio/sds200/home_assistant/control/unknown",
            b"PRESS",
            request_id="unknown-topic",
        )
        is None
    )


def test_discovery_tolerates_missing_scanner_identity() -> None:
    snapshot = dict(SNAPSHOT)
    snapshot["scanner_model"] = None
    snapshot["scanner_firmware"] = None

    discovery = build_home_assistant_device_discovery(
        enabled_config(),
        snapshot,
    )

    assert discovery is not None
    device = json.loads(discovery.payload)["device"]
    assert device == {
        "identifiers": ["sds200-mqtt-a699eb0a0c0e654f5a52"],
        "manufacturer": "Uniden",
        "name": "Uniden SDS Scanner",
    }


def test_discovery_rejects_invalid_inputs() -> None:
    config = enabled_config()

    with pytest.raises(TypeError, match="DaemonMqttConfiguration"):
        build_home_assistant_device_discovery(  # type: ignore[arg-type]
            object(),
            SNAPSHOT,
        )

    with pytest.raises(TypeError, match="snapshot must be a mapping"):
        build_home_assistant_device_discovery(  # type: ignore[arg-type]
            config,
            object(),
        )
