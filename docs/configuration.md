# Layered application configuration

`sdsctl` loads optional application-wide operational settings from versioned
TOML files, environment variables, and explicit command-line options.

This application configuration is separate from saved scanner connection
profiles. The existing global `--config PATH` option still selects the legacy
connection-profile document; it does not select an application configuration
file.

Long-running display and kiosk services use a third, separate strict document.
See [Portable display-service configuration](service-configuration.md). A
service manifest selects an existing authorized client and its durable host
behavior; it is not layered into this application schema and never replaces a
daemon client profile or browser identity.

## Precedence

Values are resolved in this fixed order, from lowest to highest precedence:

1. built-in defaults;
2. system configuration;
3. user configuration;
4. `SDSCTL_*` environment variables;
5. explicit command-line arguments.

Absent values do not override lower-precedence sources. An explicitly supplied
value remains an override even when it equals the built-in default.

The verbosity shortcuts are explicit command-line logging overrides:

- `-v` selects `INFO`;
- `-vv` selects `DEBUG`;
- `--log-level LEVEL` takes priority when supplied with a verbosity shortcut.

## Paths

The optional application configuration files are:

- system: `/etc/sdsctl/config.toml`;
- user: `${XDG_CONFIG_HOME:-~/.config}/sdsctl/config.toml`.

The default daemon destination manifest is:

- `${XDG_CONFIG_HOME:-~/.config}/sdsctl/daemon-destinations.toml`.

The default optional daemon MQTT manifest is:

- `${XDG_CONFIG_HOME:-~/.config}/sdsctl/daemon-mqtt.toml`.

The default authenticated remote-daemon documents are:

- server listener: `${XDG_CONFIG_HOME:-~/.config}/sdsctl/daemon-remote.toml`;
- named clients: `${XDG_CONFIG_HOME:-~/.config}/sdsctl/daemon-remote-clients.toml`.

The destination, MQTT, remote-listener, and remote-client manifests are separate
strict versioned documents; they are not fields in the flat application
configuration schema. See [Authenticated remote daemon clients](daemon-remote.md)
for their security and explicit-selection boundaries.

The standalone native-Linux remote Compose deployment intentionally mounts its
operator-owned server tree at `/config/sdsctl/`, so its listener document is
`/config/sdsctl/daemon-remote.toml`. Its host-side path is selected only by
`SDSCTL_REMOTE_CONFIG_DIRECTORY`; secret values never belong in that
environment variable or in the Compose model. See
[Remote daemon container deployment](remote-container-deployment.md).

Path resolution also defines persistent service locations:

- state: `${XDG_STATE_HOME:-~/.local/state}/sdsctl/`;
- cache: `${XDG_CACHE_HOME:-~/.cache}/sdsctl/`.

Resolving or loading configuration does not create directories or files.
`XDG_CONFIG_HOME`, `XDG_STATE_HOME`, and `XDG_CACHE_HOME` must be absolute when
set.

Known legacy files remain in the `sds200` configuration root:

- `${XDG_CONFIG_HOME:-~/.config}/sds200/profiles.toml`;
- `${XDG_CONFIG_HOME:-~/.config}/sds200/remote-audio-profiles.toml`.

Milestone 19.1 provides read-only legacy discovery. It does not move, replace,
rewrite, or delete legacy data.

## TOML document

Application configuration documents use schema version 1. The `[application]`
table is optional, so a document containing only the version is valid.

```toml
version = 1

[application]
max_xml_retries = 4
reconnect_attempts = 8
reconnect_initial_delay = 1.0
reconnect_multiplier = 2.0
reconnect_max_delay = 30.0
health_history_limit = 250
color = "auto"
theme = "dark"
log_level = "INFO"
log_file = "/var/log/sdsctl.log"
tui_startup_view = "dashboard"
tui_interval_ms = 500
tui_stale_after = 3.0
tui_psi_auto_recover = true
tui_psi_recover_after = 10.0
tui_psi_recovery_cooldown = 60.0
web_loopback_port = 8123
web_loopback_access_log = false
web_loopback_daemon_timeout = 3.5
web_loopback_daemon_max_response_bytes = 1048576
web_loopback_daemon_max_event_bytes = 1048576
web_loopback_daemon_pcmu_max_endpoint_bytes = 4096
web_loopback_daemon_pcmu_max_frame_bytes = 131072
web_loopback_daemon_waterfall_max_record_bytes = 65536
web_loopback_daemon_recording_file_max_content_bytes = 8589934592
```

Unknown top-level fields, unsupported application fields, malformed TOML,
unsupported versions, invalid types, invalid ranges, and non-finite numeric
values are rejected before scanner startup. Diagnostics identify the source and
path without including unsupported field values.

## Supported settings

| TOML field | Built-in default | Environment variable | CLI option |
| --- | --- | --- | --- |
| `max_xml_retries` | `2` | `SDSCTL_MAX_XML_RETRIES` | `--max-xml-retries` |
| `reconnect_attempts` | `0` | `SDSCTL_RECONNECT_ATTEMPTS` | `--reconnect-attempts` |
| `reconnect_initial_delay` | `1.0` | `SDSCTL_RECONNECT_INITIAL_DELAY` | `--reconnect-initial-delay` |
| `reconnect_multiplier` | `2.0` | `SDSCTL_RECONNECT_MULTIPLIER` | `--reconnect-multiplier` |
| `reconnect_max_delay` | `30.0` | `SDSCTL_RECONNECT_MAX_DELAY` | `--reconnect-max-delay` |
| `health_history_limit` | `100` | `SDSCTL_HEALTH_HISTORY_LIMIT` | `--health-history-limit` |
| `color` | `auto` | `SDSCTL_COLOR` | `--color`, `--no-color` |
| `theme` | `dark` | `SDSCTL_THEME` | `--theme` |
| `log_level` | unset | `SDSCTL_LOG_LEVEL` | `--log-level`, `-v`, `-vv` |
| `log_file` | unset | `SDSCTL_LOG_FILE` | `--log-file` |
| `tui_startup_view` | `dashboard` | none | `tui --startup-view` |
| `tui_interval_ms` | `500` ms | none | `tui --interval` |
| `tui_stale_after` | `3.0` seconds | none | `tui --stale-after` |
| `tui_psi_auto_recover` | `true` | none | `tui --psi-auto-recover`, `tui --no-psi-auto-recover` |
| `tui_psi_recover_after` | `10.0` seconds | none | `tui --psi-recover-after` |
| `tui_psi_recovery_cooldown` | `60.0` seconds | none | `tui --psi-recovery-cooldown` |
| `tui_audio_metadata` | `false` | none | `tui --audio-metadata`, `tui --no-audio-metadata` |
| `tui_audio_template` | `sds200-{timestamp}.wav` | none | `tui --audio-template` |
| `web_loopback_port` | `8000` | none | `web --listen-port` |
| `web_loopback_access_log` | `true` | none | `web --access-log`, `web --no-access-log` |
| `web_loopback_daemon_timeout` | 5.0 seconds if omitted | none | `web --daemon-timeout` |
| `web_loopback_daemon_max_response_bytes` | 1048576 bytes if omitted | none | `web --daemon-max-response-bytes` |
| `web_loopback_daemon_max_event_bytes` | 1048576 bytes if omitted | none | `web --daemon-max-event-bytes` |
| `web_loopback_daemon_pcmu_max_endpoint_bytes` | 4096 bytes if omitted | none | `web --daemon-pcmu-max-endpoint-bytes` |
| `web_loopback_daemon_pcmu_max_frame_bytes` | 131072 bytes if omitted | none | `web --daemon-pcmu-max-frame-bytes` |
| `web_loopback_daemon_waterfall_max_record_bytes` | 65536 bytes if omitted | none | `web --daemon-waterfall-max-record-bytes` |
| `web_loopback_daemon_recording_file_max_content_bytes` | 8589934592 bytes (8 GiB) if omitted | none | `web --daemon-recording-file-max-content-bytes` |

`reconnect_attempts = 0` means retry indefinitely. Delay values must be positive,
the multiplier must be at least `1`, and the maximum delay must be at least the
initial delay.

These general scanner-connection settings do not control authenticated remote
daemon streams. Remote daemon-client event, Waterfall, and accepted-PCMU
consumers use a separate finite built-in reconnect policy and do not retry
deterministic configuration, TLS, authentication, authorization, service, or
protocol failures.

`color` accepts `auto`, `always`, or `never`. When the resolved value is `auto`,
the presentation layer continues to honor `NO_COLOR` and `FORCE_COLOR` as
documented in [Presentation and accessibility](presentation.md).

`theme` accepts a lowercase kebab-case terminal package ID. `dark` and `light`
resolve the validated built-ins shared by Rich CLI and Textual. A selected valid
managed package under `<user-config>/sdsctl/themes/tui/<theme-name>/` becomes
available to a new Rich `scanner-info` or Textual command process. An unavailable
selection fails before scanner or daemon access and lists the available IDs.
Non-rendering commands validate only the identifier syntax, so an unavailable
optional theme cannot block lifecycle recovery or unrelated operations.

The managed location follows `XDG_CONFIG_HOME` and can be overridden for one
lifecycle invocation with `sdsctl themes --root DIRECTORY ...`. A new `sdsctl
web` process automatically discovers valid packages under its resolved
`themes/web/` directory; web selection stays browser-local. Managed Home
Assistant packages remain inactive. Logging levels are `CRITICAL`, `ERROR`,
`WARNING`, `INFO`, or `DEBUG`.

`tui_startup_view` accepts `dashboard` or `mimic`. `dashboard` preserves the
ordinary TUI startup behavior. `mimic` opens the read-only Mimic-SDS screen
through the Textual screen lifecycle after the root TUI mounts. It is accepted
only when daemon capability negotiation supplies a display source; an older or
non-display daemon fails before the normal dashboard starts. `M` or `Esc`
returns from Mimic-SDS to the dashboard. The optional `tui --startup-view`
argument is a temporary highest-precedence override and is not required for a
managed service.

`tui_interval_ms` is a positive integer in milliseconds for a standalone TUI's
scanner PSI updates. A daemon-backed TUI receives updates at the daemon's own
cadence. `tui_stale_after` is a positive finite number in seconds and sets the
live-state freshness threshold in either TUI mode. Set the two fields
independently. An explicit TUI flag overrides the corresponding setting for
that invocation.

`tui_psi_auto_recover` enables automatic recovery for the standalone TUI. The
recovery threshold is a positive finite number in seconds since the last
scanner update. Recovery waits at least as long as `tui_stale_after`. The
cooldown is a nonnegative finite number in seconds between attempts. Set
`tui_psi_auto_recover = false` for warning-only behavior. These file settings
apply to the standalone TUI. Daemon-backed and managed-display TUI launches
continue to use their built-in recovery defaults and any explicit launch flags.

`web_loopback_port` accepts an integer from 1 through 65535.
`web_loopback_access_log` accepts the TOML boolean `true` or `false`.
`web_loopback_daemon_timeout` accepts a positive finite number of seconds and
supplies the existing daemon client timeout for API, events, PCMU, recording
files, and Waterfall. The `web_loopback_daemon_max_response_bytes` and
`web_loopback_daemon_max_event_bytes` settings accept positive integers
for the respective daemon API response and event limits, in bytes.
The PCMU endpoint limit accepts a positive whole number. The PCMU frame
limit must be between the 82-byte protocol header and the 131072-byte
browser limit. The Waterfall limit accepts whole numbers from 1 through the
65536-byte browser limit and applies to each received daemon record. The
recording-file limit accepts positive whole numbers of bytes and applies to
each completed recording the Web client receives for playback or download.
These settings apply to ordinary loopback Web launches.
An explicit CLI option overrides
the corresponding preference for that invocation, including
`sdsctl web --listen-port 8000 --access-log` to restore the built-in values once.
The listen address is selected on the CLI. Authenticated LAN, Home Assistant
Ingress and container exposure use their own explicit invocation options and
built-in defaults for port, access logging, daemon timeouts and receive limits.

## Daemon runtime timing settings

Pass `--runtime-config FILE` to `sdsctl daemon` to keep the scanner owner's
PSI (periodic scanner information), network audio timing, and daemon API
timeouts in one versioned TOML file.
For a system service, you can store the file at `/etc/sdsctl/daemon-runtime.toml`
and use that absolute path in the service command.

```toml
version = 1

[psi]
interval_ms = 500
timeout_seconds = 3.0
auto_recover = true
recover_after_seconds = 10.0
recovery_cooldown_seconds = 60.0

[audio]
rtsp_timeout_seconds = 5.0
keepalive_interval_seconds = 15.0

[api]
client_timeout_seconds = 5.0
shutdown_timeout_seconds = 5.0
```

Omit any setting to use its built-in value shown above. The interval is
a positive whole number of milliseconds. The initial response timeout
and recovery threshold are positive finite seconds, and the recovery
cooldown allows zero. Set `auto_recover = false` to disable recovery
after a period of silence. With a USB scanner, this also disables the
startup fallback that permits waiting for PSI to recover.

The audio values specify positive finite seconds for RTSP operations and
the interval between RTSP keepalive requests. They apply when the daemon
uses network audio.

API timeouts are positive finite seconds. The client timeout limits how
long an idle API connection can wait for its next request. The shutdown
timeout limits the wait for API workers to finish and must exceed the
maximum request duration of four seconds. Both apply to the local API and
to the API inside a separately enabled remote daemon service.

Command-line flags override individual file values for one launch. Use
`--rtsp-timeout` or `--keepalive-interval` for audio timing and
`--api-client-timeout` or `--api-shutdown-timeout` for API timing. Use
`--interval 750 --psi-auto-recover` to override those two PSI values.
A selected file must be readable and valid before the daemon selects a
scanner. This file configures the daemon even when a TUI or Web client
is viewing it. An independently connected TUI uses its own configuration.

## Asterisk Music on Hold timing

Use these optional `[application]` fields to set timing for
`sdsctl asterisk-moh`. The system application file is
`/etc/sdsctl/config.toml`. The service account's user application file
can override it.

```toml
version = 1

[application]
asterisk_moh_rtsp_timeout = 2.0
asterisk_moh_keepalive_interval = 15.0
asterisk_moh_buffer_seconds = 1.0
asterisk_moh_stop_timeout = 1.0
```

Values are positive finite seconds. The stdout worker's stop timeout
must exceed its 0.05-second polling interval. Omitted values use the
defaults shown above. Use `--rtsp-timeout`, `--keepalive-interval`,
`--buffer-seconds`, or `--stop-timeout` to override a saved value for one
launch. Select the scanner, RTSP port, and RTP bind address or port
with their existing options. See [Audio and recording](audio.md) for
the Asterisk custom process and shutdown behavior.

## TUI playback buffer and recording history

```toml
version = 1

[application]
tui_audio_buffer_ms = 250
tui_audio_history_limit = 100
tui_audio_metadata = false
tui_audio_template = "sds200-{timestamp}.wav"
```

The two optional positive integers set the playback queue in milliseconds and
the maximum number of compatible recordings shown in a user-launched TUI.
They apply to direct scanner and ordinary daemon-client launches. The defaults
are shown above. For one launch, `--audio-buffer-ms` and
`--audio-history-limit` override the respective saved values.

Set `tui_audio_metadata = true` to write adjacent JSON sidecars for
completed recordings in a user-launched TUI. The preference applies
when the launch specifies `--audio-output` or `--audio-directory`.
Use `--audio-metadata` or `--no-audio-metadata` to override the
saved value for one launch. Explicit `--audio-metadata` requires
a recording destination.

Set `tui_audio_template` to choose the basename for repeatable WAV recordings
in a user-launched TUI with `--audio-directory`. It must include
`{timestamp}`, produce a filename ending in `.wav`, and contain no directory
components. Use `--audio-template` to override the saved value for one
launch. The TUI still adds a suffix when a filename is already in use.

Set buffer, history, and sidecar preferences for managed displays in the
[service configuration](service-configuration.md).

## Startup and runtime configuration coverage

Safe, durable, non-secret preferences should ultimately be expressible in a
versioned configuration document. Command-line forms remain useful as
temporary higher-precedence overrides. The TUI startup view, timing and
audio limits, recording sidecars and filenames, ordinary loopback listener preferences,
daemon PSI, RTSP and API timing, and Asterisk Music on Hold timing are covered
above.

The remaining long-running CLI surface was inventoried for staged follow-up:

| Surface | Configuration-coverage gaps to evaluate | Boundary |
| --- | --- | --- |
| TUI audio and recording | playback device, recording directory/organization, and RTSP/RTP timing | Split durable preferences from overwrite requests and machine-specific endpoints before adding fields |
| Daemon runtime | RTP timing, recording directory, API client counts and request sizes, and event and audio resource limits | Extend typed daemon configuration where it preserves conservative bounds and validation |
| Native web runtime | ordinary loopback preferences covered above | Bind/exposure, TLS, authentication, password, experimental-device, and Home Assistant/container modes remain deliberate security boundaries |

This inventory does not make credentials, secret values, one-shot actions,
destructive requests, enrollment/bootstrap operations, or explicit safety and
authority opt-ins persistable. In particular, scanner connection/profile
selection, authenticated remote-profile selection, managed-display mode,
qualified Menu control, remote/container exposure, TLS key and password
selection, experimental browser-device enablement, overwrite flags, and
bounded-duration commands retain their existing explicit boundaries. Separate
strict destination, MQTT, remote-listener, remote-client, display-profile, and
browser-device documents also remain separate rather than becoming flat
`[application]` fields.

## Environment examples

```bash
export SDSCTL_RECONNECT_ATTEMPTS=8
export SDSCTL_HEALTH_HISTORY_LIMIT=250
export SDSCTL_THEME=light
export SDSCTL_LOG_LEVEL=INFO

sdsctl --profile home monitor
```

Environment parsing reports the variable name and expected type without echoing
the rejected value.

## Explicit CLI overrides

Command-line settings have the highest precedence:

```bash
SDSCTL_THEME=light \
  sdsctl --theme dark --reconnect-attempts 0 --profile home monitor
```

Here, the explicit dark theme and unlimited reconnect policy override the
environment and both TOML files.

## Daemon MQTT configuration

Milestone 20.8 adds a separate strict version 1
`daemon-mqtt.toml` document for the optional daemon-owned broker integration.
Its `[broker]` table configures host, port, client ID, username, password
environment-variable reference, topic prefix, QoS, semantic-state retention,
keepalive, and reconnect policy. Milestone 20.9 adds `commands_enabled`, which
defaults to `false` and explicitly opts the same worker into the daemon's
semantic scanner-control request/response contract. Milestone 20.10 adds an
optional strict `[home_assistant]` table with `enabled`, `discovery_prefix`,
`birth_topic`, and `birth_payload`. Discovery is disabled by default and uses the
existing semantic state and availability topics rather than creating another
scanner owner or state path. An absent file means MQTT is disabled and does not
require the optional Paho dependency.

The daemon accepts `--mqtt-config PATH` as an explicit manifest override and
loads and validates that document before constructing scanner hardware. Resolved
password values are never serialized back into configuration; only the
environment-variable name is stored.

See [Daemon MQTT publication](daemon-mqtt.md) for the complete manifest and
topic contracts.

## Python API

The public API exposes immutable values and per-field provenance:

```python
from sds200 import load_application_configuration

resolved = load_application_configuration()
configuration = resolved.configuration

print(configuration.reconnect_policy)
print(resolved.source_for("reconnect_attempts"))
print(resolved.origin_for("log_level"))
```

Use `resolve_configuration_paths()` with injected environment and home values
when applications or tests need deterministic path resolution without touching
the host user's directories.

## Secrets

The version 1 application schema contains no credential-bearing fields. Unknown
fields are reported by name and source, not by value.

Saved remote-audio destinations continue to store environment-variable secret
references rather than resolved passwords. The daemon destination manifest
selects those profiles by name and never stores resolved credentials. The daemon
MQTT manifest follows the same rule: `password_environment_variable` stores only
the environment-variable name, and a password reference requires an MQTT
username. Resolved credentials must not be written to application configuration,
destination configuration, MQTT configuration, logs, exceptions, traces, or
serialized output.

Broadcastify profile schema version 2 also stores the non-secret boolean
`acknowledge_cleartext_credentials`. New source and metadata transport
construction from that profile is rejected while it is false. Existing version
1 documents load without an automatic rewrite and migrate to false in memory;
use `sdsctl remote-audio list` and the explicit `acknowledge-cleartext` command
described in the
[audio guide](audio.md#saved-remote-audio-destination-profiles) to acknowledge
the selected profile while atomically rewriting the complete document as schema
version 2. Other legacy profiles remain false. The acknowledgement records
operator acceptance that Basic credentials cross ordinary HTTP without
transport encryption; it does not enable or imply TLS.

See [Daemon deployment and upgrade guide](daemon-deployment.md) for systemd,
destination-manifest, service-account, migration, and upgrade examples.
