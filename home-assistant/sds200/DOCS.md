# sds200 Home Assistant App

## Requirements

- Home Assistant OS with Apps/Supervisor support
- LAN-connected Uniden SDS200
- Home Assistant MQTT service
- UDP port `50000` available on the Home Assistant host

## Installation

For normal installation:

1. open **Settings > Apps > App store**;
2. open the top-right three-dot menu and choose **Repositories**;
3. add `https://github.com/stevenboyd78/sdsctl`;
4. select the **sds200** App from the repository;
5. install it, then continue to [First connection](#first-connection).

Published versions use the release image from GHCR. Local `/addons` staging is
only for development builds.

## First connection

1. In the App's **Configuration** tab, enter the SDS200's LAN IP address or
   hostname under **Scanner host**. Home Assistant must be able to reach that
   address and resolve it if you use a hostname.
2. Save the settings and start the App.
3. On the App page, select **Open Web UI**. Use your usual Home Assistant address
   and sign-in.

Leave the two advanced switches and their optional TCP Network mappings at
their disabled defaults for this setup.

- If the dashboard shows the scanner as disconnected, check the scanner
  address and its reachability from Home Assistant.
- If the App fails to start, open the App's **Logs** tab.

## Configuration

| Option | Required | Default |
| --- | --- | --- |
| `scanner_host` | yes | none |
| `mqtt_topic_prefix` | no | `sdsctl` |
| `recording_directory` | no | `sdsctl/recordings` |
| `remote_daemon_enabled` | no | `false` |
| `native_dashboard_enabled` | no | `false` |
| `advanced_access_server_name` | advanced only | empty |
| `advanced_access_host_address` | remote daemon only | empty |
| `qualified_sds200_menu_control_enabled` | no | `false` |
| `scanner_display_config` | no | empty |

Set `recording_directory` to a relative path below Home Assistant `/media`. The
default `sdsctl/recordings` resolves to `/media/sdsctl/recordings`. Absolute
paths and traversal components are rejected.

Leave `qualified_sds200_menu_control_enabled` off for ordinary operation. Its
only qualified boundary is one SDS200 `Version 1.26.01` Menu press after fresh
`Trunk Scan` / `trunk_scan` evidence. It does not enable another key, held
gesture, sequence, retry or post-acknowledgement state claim.

Leave `scanner_display_config` empty unless the administrator has deliberately
prepared the display-profile deployment TOML, immutable source selection and
private accepted-state directory. A typical App path is
`/data/scanner-display-deployment.toml`. Startup never searches, initializes,
imports, repairs or changes that state. Enabling or changing it requires an App
restart and does not create automatic Favorites List synchronization.

The App automatically obtains the selected MQTT service from Supervisor and
enables Home Assistant MQTT Discovery plus the dedicated Home Assistant control
adapter. The generic daemon MQTT request-envelope command topic remains disabled.

## Published 0.29.4 startup compatibility

If 0.29.4 reports unsupported options named
`browser_device_server_config` and `experimental_browser_devices_enabled`,
refresh the App store first. Those unreleased experimental fields were mistakenly
advertised by the repository catalog; they are not supported by the 0.29.4 image.
Save a private copy of the App configuration first. Supervisor keeps a separate
installed schema, so a store refresh alone may leave those fields present. If
both the installed and store version are still 0.29.4, an administrator can
refresh the installed metadata by recreating **only this App container** from the
same published image with `ha apps rebuild YOUR_SDS200_APP_SLUG --force`. Replace
the placeholder with this installation's actual sds200 App slug. This supported
Supervisor operation retains the App data; do not uninstall the App or edit
Supervisor's internal registry to achieve the same result.

Once the installed schema no longer advertises those fields, the stale default
entries may disappear automatically. If either entry remains in the saved
configuration, remove only those two entries when they are empty and `false`,
respectively, then start the App. Keep every other setting and Network mapping
unchanged. No Home Assistant
Core restart or recording deletion is required. If either experimental field is
active, preserve it and seek administrator review instead of disabling an
experiment or deleting its authority/configuration files.

## Network audio

The SDS200 sends RTP audio back to the client over UDP. The App fixes that
destination at UDP `50000` and Supervisor maps host UDP `50000` to the same
container port.

If scanner status works but recordings show zero packets and zero samples, verify
the App Network configuration contains:

```text
SDS200 RTP audio
50000/udp -> 50000
```

Host networking is not required.

## Live scanner audio media source

This App packages, but never automatically installs or activates, a separate
versioned Home Assistant custom integration for
`media-source://sdsctl/live`. Installation, update, rollback, and removal are
explicit digest-confirmed operator actions, and Home Assistant Core must be
restarted separately. The full security, lifecycle, App DNS identity, exact MP3
format, playback, and automation contract is documented in
[`docs/home-assistant-live-audio.md`](../../docs/home-assistant-live-audio.md).

## Web UI

Use **Open Web UI** from the App page.

The dashboard runs through authenticated Home Assistant Ingress and supports:

- live scanner state;
- System, Department, Site, and Channel Hold/release;
- reconnect from Scanner connection plus previous/next channel controls;
- browser audio;
- daemon-owned recording;
- finalized recording inventory and playback; and
- the existing dashboard themes and API documentation.

The **Home Assistant** page is organized around the ordinary setup path:

1. install or update the packaged integration with the recommended action;
2. restart Home Assistant Core from Home Assistant settings; and
3. reveal the short-lived connection key only when the integration asks for it.

Version digests, rollback/removal, and key rotation are collapsed under
**Advanced integration maintenance**. The separate **Advanced remote access**
section is also collapsed because most installations do not need it. Configure
its service switches, private name/address, and Network host ports at
**Settings > Apps > sds200 > Configuration**; return to **Web UI > Home
Assistant** only to generate runtime identity, password, certificate, or client
material after restarting the App.

On desktop, Scanner connection also contains daemon runtime, while Browser audio,
Capture, and Recent recordings each have their own lower dashboard panel.
Responsive layouts preserve those functional groups on narrower screens.

## Recordings

Recordings are stored under `/media/<recording_directory>` and persist across App
stop/start and container replacement. With the default option, the library is
`/media/sdsctl/recordings`.

The App maps Home Assistant media storage read/write so finalized WAV files and
their metadata sidecars can be managed through the Home Assistant media tree,
including Samba or SSH access when those services expose `/media`.

When upgrading from v0.20.0, startup migrates legacy files from
`/data/recordings` into the configured media library before launching the daemon.
The migration is recursive and refuses to overwrite a differing destination
file. Copied files are verified before their legacy sources are removed, so an
interrupted migration can be resumed safely.

Stopping a recording finalizes the WAV before it is added to the recent-recording
inventory.

## MQTT entities

The discovered SDS200 device contains thirty-seven components, with twenty-two
default read-only entities, eight disabled-by-default diagnostics, and seven
scanner controls.

State and diagnostic entities:

- Daemon State
- Scanner Connection
- PSI Activity, disabled by default
- Screen Kind
- Weather Mode (Last Reported), disabled by default
- Close Call Screen (Last Reported), disabled by default
- Channel Type (Last Reported), disabled by default
- System
- Department
- Site
- Channel
- Channel Number
- Frequency
- Modulation
- Service Type
- Tone-Out Tone A
- Tone-Out Tone B
- Talkgroup ID
- Unit ID
- P25 Status (Reported)
- Battery (Raw)
- Signal
- RSSI
- Audio
- Scanner Mute (Last Reported), disabled by default
- Scanner Volume (Last Reported), disabled by default
- Scanner Squelch (Last Reported), disabled by default
- Configured Audio Outputs, disabled by default
- Recording
- Recording Status

Screen Kind remains available and reports `unknown` when its normalized value is
missing, null, or empty. Site, Channel Number, Frequency, Modulation, Service
Type, configured Tone-Out Tone A and Tone B, Talkgroup ID, Unit ID, P25 Status
(Reported), and Battery (Raw) are unavailable when the current scanner mode
does not supply a non-empty value. Their fixed entities recover on the next
applicable radio state. Talkgroup and unit prefixes and leading zeroes remain
literal. P25 and battery values remain raw. The App assigns no undocumented
P25 meaning, battery unit, percentage, range, or charging state. A zero
Tone-Out value remains unchanged in the entity and appears as `Detect` in the
bundled cards because zero configures tone-frequency detection.

Enable **PSI Activity** on the device's entity list to see whether the
scanner's push updates are active. It is off when the scanner is connected
and the daemon reports inactive PSI. It is unavailable if either connection
is offline or no Boolean activity has been reported.

Enable **Weather Mode (Last Reported)** on the device's entity list to see the
scanner's literal operating mode on Weather screens. It becomes unavailable
when the daemon or scanner disconnects, when the reported screen is outside
Weather mode, or when the field is empty. On reconnect, a retained value can
appear until a new radio state arrives.

Enable **Close Call Screen (Last Reported)** on the device's entity list to see
the scanner's literal `cc_searching` or `close_call` screen ID while the daemon
and scanner are connected and the radio reports Close Call Only mode. Other
screens, unfamiliar IDs, and missing reports make the entity unavailable.
The last retained report may reappear after reconnect. A Close Call hit or hold
requires separate scanner evidence.

**Channel Type (Last Reported)** shows the scanner's reported channel type,
such as Talkgroup or Conventional frequency. Enable it on the device's entity
list. It requires an online daemon, a connected scanner, and a recognized report.

**Scanner Mute (Last Reported)** displays the scanner's `Mute` or `Unmute` flag.
Enable it on the device's entity list. The diagnostic is available while the
daemon and scanner report a connection and the latest radio state contains
one of those values. A retained value can reappear on reconnect until the
next scanner report.

**Scanner Volume (Last Reported)** displays the scanner's numeric volume level,
including zero. Enable it on the device's entity list. The diagnostic requires
an online daemon, a connected scanner, and an in-range level. Home Assistant
receives updates after scanner reports and confirmed readbacks.

Enable **Scanner Squelch (Last Reported)** on the device's entity list to see
the scanner's reported level, including zero. The diagnostic requires an
online daemon, a connected scanner, and an in-range report. A retained level
can reappear on reconnect until the next scanner report.

**Configured Audio Outputs** counts the active daemon's configured playback,
continuous recording, and remote outputs. Enable it on the device's entity list.
Zero means the daemon activated an empty destination configuration. Temporary
browser audio and manual recordings leave the count unchanged. A reload that fails
before commit preserves the previous count.

Scanner controls:

- System Hold
- Department Hold
- Site Hold
- Channel Hold
- Previous Channel
- Next Channel
- Reconnect Scanner

The four Hold switches are non-optimistic and follow authoritative scanner state.
They are unavailable when the scanner is disconnected or the selected scope does
not currently expose a usable hold state.

Previous Channel and Next Channel are available only for current documented
trunked or conventional channel contexts with a valid SDS200 channel index.
Scanner disconnect and daemon-event resynchronization invalidate the adapter's
cached navigation context until authoritative state is restored.

All seven controls use dedicated QoS 0 non-retained MQTT command topics. The App
does not enable the generic daemon MQTT request-envelope command topic. Every
accepted Home Assistant action receives a fresh internal request ID and is
translated into the existing typed daemon control operation.

Scanner model and firmware are included in device metadata when available.

## Security

The App does not enable `host_network`.

In the default setup, **Open Web UI** uses authenticated Home Assistant Ingress
at your usual Home Assistant address. The Ingress port stays inside the App.
The App publishes only UDP `50000` by default for SDS200 RTP audio.

For a direct dashboard from a private-LAN browser or kiosk, use the optional
**Advanced native HTTPS dashboard**. It requires its own TCP Network mapping,
a TLS identity, and a dashboard password. See the
[advanced access setup](../../docs/home-assistant-advanced-access.md#enable-a-service-safely).

The daemon API, event, PCMU, recording-file, and waterfall services remain
private Unix-domain sockets inside the App container.

The current MQTT adapter does not configure TLS. Keep Home Assistant, the MQTT
broker, and the scanner on trusted networks. The seven Home Assistant control
topics are scanner-control inputs even though the generic daemon MQTT command
topic remains disabled, so broker publish permissions for the dedicated control
namespace should be limited to trusted Home Assistant publishers.

## v0.34.0 upgrade and rollback

The v0.34.0 catalog and image retain the exact nine configuration fields shown
above. Save a private copy of existing options, Network mappings, installed
image identity, and digest-qualified dashboard resource URL. Use the normal
repository-managed update only after Home Assistant offers v0.34.0, then
confirm the installed version/image and all nine values before starting the
App.

This update packages the universal Menu, deterministic Matrix rain, selectable
theme rotation, theme-specific live effects, the rebuilt Synthwave panorama,
special-mode identity, optional display-only automatic Waterfall following,
and separate Scanner, Daemon runtime, and Live audio Diagnostics cards. Menu
state, rotation, live-effect values, Matrix settings, and automatic Waterfall
choice remain browser-local. Native-LAN `--lan-display-audio`, automatic kiosk
audio, and portable native-display service manifests are separate host-side
opt-ins and are not App options or Ingress capabilities.

An ordinary update preserves scanner host, MQTT namespace, recording
directory, advanced-access settings, qualified Menu default, display-profile
path, credentials, recordings, resources, and Core identity. After updating,
confirm Ingress reports the expected scanner, the Menu and three Diagnostics
cards render at the target geometry, special-mode identity is meaningful, and
existing MQTT entities and recordings remain present.

To roll back, preserve all nine values, Network mappings, credentials,
recordings, profiles, and accepted state. Restore the prior reviewed App
version through the normal Supervisor repository or backup mechanism and
restore only that release's matching aggregate resource URL. Do not delete App
data, alter scanner storage, remove Core integration files, enable native-LAN
display audio, or change a browser role merely to make rollback succeed.

## v0.33.0 upgrade and rollback

The v0.33.0 catalog and image retain the exact nine configuration fields shown
above. Save a private copy of the existing options, Network mappings, installed
image identity, and current digest-qualified dashboard resource URL. Use the
normal repository-managed update only after Home Assistant offers v0.33.0,
then confirm the installed version/image and all nine values before starting
the App.

This update packages the wider Full-HD dashboard, Cinematic theme collection,
2×2 scanner hierarchy, held-field presentation, operational health instrument,
and responsive Menu drawer. Theme, palette, typography, session
status, logout, and display-only navigation remain browser/session behavior;
they are not new App options. The update does not add automatic authentication,
theme rotation, automatic display-kiosk audio, a Favorites editor, or another
scanner owner.

An ordinary update preserves scanner host, MQTT namespace, recording
directory, advanced-access settings, qualified Menu default, display-profile
path, credentials, recordings, resources, and Core identity. After updating,
confirm that Ingress reports the expected scanner, the drawer and selectors
remain readable at the target geometry, existing MQTT entities and recordings
remain present, and the installed aggregate dashboard resource matches this
release.

To roll back, preserve all nine option values, Network mappings, credentials,
recordings, profiles, and accepted state. Restore the prior reviewed App
version through the normal Supervisor repository or backup mechanism and
restore only that release's matching aggregate resource URL. Do not delete App
data, alter scanner storage, remove Home Assistant Core integration files, or
change a browser role merely to make rollback succeed.

## v0.32.0 upgrade and rollback

The v0.32.0 catalog and image retain the exact nine configuration fields shown
above. Save a private copy of the existing options, Network mappings, installed
image identity and current digest-qualified dashboard resource URL. Use the
normal repository-managed update only after Home Assistant offers v0.32.0, then
confirm the installed version/image and all nine values before starting the App.

The privileged manual browser-kiosk operator role is not an App option. It uses
the existing native dashboard's operator login from a separate private,
role-bound client profile and does not enable native access, create a graphical
session or provide automatic login. The additive Favorites write executor is
also not exposed as an App action, and publication does not authorize a physical
scanner write.

An ordinary update preserves the scanner host, MQTT namespace, recording
directory, advanced-access settings, qualified Menu default, display-profile
path, credentials and recordings. After updating, confirm that Ingress reports
the expected scanner, existing MQTT entities and recordings remain present, and
the installed aggregate dashboard resource matches this release.

To roll back, preserve all nine option values, Network mappings, credentials,
recordings, profiles and accepted state. Restore the prior reviewed App version
through the normal Supervisor repository or backup mechanism and restore only
that release's matching aggregate resource URL. Do not delete App data, alter
scanner storage, remove Home Assistant Core integration files or activate a
client role merely to make rollback succeed.

## v0.31.0 upgrade and rollback

The v0.31.0 catalog and image add the two default-off/empty options above as one
matching contract. Save a private copy of the existing App options, Network
mappings and current dashboard resource URL before upgrading. Do not manually
add the new fields while an older strict-parser image is installed. Use the
normal repository-managed update only after Home Assistant offers v0.31.0, then
confirm the installed version and image before enabling either feature.

An ordinary upgrade preserves the scanner host, MQTT namespace, recording
directory, advanced service settings, credentials and persistent recordings.
After upgrading, confirm that the App starts with both new options at their
defaults, that Ingress reports the expected scanner, and that existing
recordings remain present. If profile administration was deliberately prepared,
enable its exact deployment path only after this baseline check.

To roll back, first disable both new options and preserve the profile manifests,
accepted state and recordings. Restore the prior reviewed App version through
the normal Supervisor repository/backup mechanism and restore only its matching
seven-field options. Do not delete profile state, recordings, credentials or
Home Assistant Core integration files to make rollback succeed. The v0.31.0
Mimic aggregate resource must likewise be replaced with the exact resource URL
from the restored App; dashboard resources are not edited automatically.

## Bundled Lovelace cards

The Home Assistant App installs four first-party SDS200 cards and one
declarative aggregate entry point:

```text
/homeassistant/www/sds200/sds200-card.js
/homeassistant/www/sds200/sds200-display-card.js
/homeassistant/www/sds200/sds200-waterfall-card.js
/homeassistant/www/sds200/sds200-mimic-card.js
/homeassistant/www/sds200/sds200-cards.js
```

Home Assistant serves them to the frontend as:

```text
/local/sds200/sds200-card.js?v=46b3fbe7b0bd869ed3b959227659027cce40a8daab8e6cd8c9ad9150f58a3ddf
/local/sds200/sds200-display-card.js?v=09ab5805fc0fa2d32c7757709ae212d0f73e8df3f0df9fba402966ab0857d166
/local/sds200/sds200-waterfall-card.js?v=4313fb8c19bf3cff416921cb94b60d683b5ff2e3f753454c2166360dc736b953
/local/sds200/sds200-mimic-card.js?v=770f48eb8f08bd7be38f86688f7d0c4da057b4e1e78ce02482386a5c4b8e320a
/local/sds200/sds200-cards.js?v=5a3dd552249148e0a988d1811684250c9d5a1fda41e70d67e12506856cdc04d6
```

The four byte-identical modules are independently packaged under
`sds200/themes/home-assistant/compact/` and
`sds200/themes/home-assistant/sds200-display/`, and
`sds200/themes/home-assistant/waterfall/`, and
`sds200/themes/home-assistant/mimic-sds/`. The aggregate module is packaged at
`sds200/themes/home-assistant/sds200-cards.js`. Versioned manifests and one
validated immutable built-in registry drive their ordered installation while
preserving the same flat installed filenames and public URLs. The App does not
scan user-writable theme directories or discover third-party packages.

For a new installation, register only the complete aggregate URL in
**Settings > Dashboards > Resources** as a **JavaScript Module**. It imports all
four exact card modules. The four complete individual URLs remain supported
for selective registration and existing installations. The `v` query is the
exact module SHA-256, not a custom version string. To migrate, add and verify
the aggregate resource before explicitly removing the individual resource
records; the App never edits those records. HACS is not required. **SDS200 Scanner** remains the
read-only compact card. **SDS200 Display** adds Simple, Detail, Search/Close
Call, Weather, and Tone-Out layouts with Color, Black on White, and White on
Black palettes. **SDS200 Waterfall** adds a bounded responsive Canvas view of
the authenticated App's relative, uncalibrated waterfall stream. Its scale follows
the span of the displayed samples; the graphical editor normalizes
60, 120, and 240-frame history choices, offers an explicit 15-, 30-, or
60-second alternative, and accepts Home Assistant-owned section layout metadata
without treating it as card configuration. An optional display-only frequency
pointer interpolates the valid displayed span without sending scanner commands. All
four graphical editors also offer the same 21 System web palettes as
independent, presentation-only per-card choices. **Mimic-SDS** renders the
accepted display profile and live PSI frame as a read-only reconstruction; it
does not upload a profile or send a scanner command.

If the App creates Home Assistant's `www` directory for the first time, restart
Home Assistant Core once before registering the resource so `/local` becomes
available.

The automatic `/local` delivery requires the App to map Home Assistant's
configuration directory read/write. That filesystem permission is broader than
the four installed JavaScript files: the container can technically write elsewhere in the Home
Assistant configuration tree while it is running. The SDS200 installer
deliberately limits its own behavior to creating `www/sds200` when necessary and
creating or replacing only the four files listed above. It does not edit
Home Assistant YAML, `.storage`, dashboards, or resource registration.

Failure to install or update the optional cards is isolated from the scanner
runtime. The App logs a warning and continues starting the daemon and web
dashboard.

The compact and display cards subscribe only to Home Assistant's supported
`states` context. The read-only waterfall card uses Home Assistant's
authenticated frontend context to create and validate an App Ingress session;
it does not open a scanner transport, publish high-rate MQTT data, or accept
URLs, credentials, scanner addresses, or private Ingress identifiers in its
configuration.

After registering the resource, add **SDS200 Scanner** from the Home Assistant
card picker. The card uses Home Assistant's built-in graphical form editor.
Expand **SDS200 entities** and select the entities created by the SDS200 MQTT
Discovery device. Entity selectors are constrained to the expected `sensor` or
`binary_sensor` domain.

YAML configuration remains available as a fallback:

```yaml
type: custom:sds200-card
title: SDS200 Scanner
palette: theme  # Home Assistant theme or one System web palette
entities:
  scanner_connected: binary_sensor.REPLACE_ME
  system: sensor.REPLACE_ME
  department: sensor.REPLACE_ME
  site: sensor.REPLACE_ME
  channel: sensor.REPLACE_ME
  frequency: sensor.REPLACE_ME
  modulation: sensor.REPLACE_ME
  service_type: sensor.REPLACE_ME
  tone_out_tone_a: sensor.REPLACE_ME
  tone_out_tone_b: sensor.REPLACE_ME
  talkgroup_id: sensor.REPLACE_ME
  unit_id: sensor.REPLACE_ME
  p25_status: sensor.REPLACE_ME
  battery: sensor.REPLACE_ME
  signal: sensor.REPLACE_ME
  rssi: sensor.REPLACE_ME
  audio_running: binary_sensor.REPLACE_ME
  recording_active: binary_sensor.REPLACE_ME
  recording_status: sensor.REPLACE_ME
  daemon_state: sensor.REPLACE_ME
```

Use the actual entity IDs created by the SDS200 MQTT Discovery device. The card
remains deliberately read-only. Scanner controls are separate standard Home
Assistant switch and button entities and do not add a transport to the card.

For the scanner-style presentation, add **SDS200 Display** from the picker,
select the display entities, and choose a layout, palette, and fit
mode. To use automatic presentation, also select Screen Kind and choose the
Simple or Detail scanning fallback. The corresponding YAML begins with:

```yaml
type: custom:sds200-display-card
title: SDS200 Display
layout: auto
scan_layout: detail
palette: color
fit: viewport
entities:
  scanner_connected: binary_sensor.REPLACE_ME
  screen_kind: sensor.REPLACE_ME
  system: sensor.REPLACE_ME
  department: sensor.REPLACE_ME
  site: sensor.REPLACE_ME
  channel: sensor.REPLACE_ME
  channel_number: sensor.REPLACE_ME
  frequency: sensor.REPLACE_ME
  modulation: sensor.REPLACE_ME
  service_type: sensor.REPLACE_ME
  tone_out_tone_a: sensor.REPLACE_ME
  tone_out_tone_b: sensor.REPLACE_ME
  talkgroup_id: sensor.REPLACE_ME
  unit_id: sensor.REPLACE_ME
  p25_status: sensor.REPLACE_ME
  battery: sensor.REPLACE_ME
  signal: sensor.REPLACE_ME
  rssi: sensor.REPLACE_ME
  audio_running: binary_sensor.REPLACE_ME
  recording_active: binary_sensor.REPLACE_ME
  recording_status: sensor.REPLACE_ME
  daemon_state: sensor.REPLACE_ME
```

Use `auto`, `simple`, `detail`, `search`, `weather`, or `tone_out` for `layout`;
and `simple` or `detail` for `scan_layout` when Auto is active;
`color`, `black_on_white`, `white_on_black`, or one System web palette for
`palette`; and `card` or `viewport` for `fit`. Viewport fit retains a centered
4:3 surface and grows only
to the smaller width- or height-constrained dimension, without internal
scrolling. The outer card follows the active Home Assistant theme while
the scanner frame follows the selected scanner palette. The original grid
is inspired by the information hierarchy on pages
38–39 of the
[SDS200 Owner's Manual](https://www.uniden.info/download/ompdf/SDS200om.pdf)
without copying scanner artwork, branding, or fonts.

Open **Scanner names** to read the full configured System, Department, Channel,
and Site names when the display grid truncates them. In Sections the card
defaults to automatic rows when these names are configured. A fixed row
height can narrow the 4:3 frame.

Auto maps Search and Close Call to the Search layout, Weather to Weather, and
Tone-Out to Tone-Out. Scanning, missing, unavailable, unknown, and future Screen
Kind values use `scan_layout`. Explicit layouts intentionally ignore Screen Kind.
Special layouts prefer the scanner-reported channel name. Weather and Tone-Out
prefix configured channel numbers with `WX` or `FTO`; unnamed Search and Close
Call activity falls back to the active frequency.

The compact card includes optional Tone A and Tone B detail rows, and the
`tone_out` display layout presents both configured values. Numeric zero with an
optional `Hz` suffix is displayed as `Detect`; the entity retains the raw
scanner text and other nonempty values are shown unchanged.

For the live spectrum presentation, register the waterfall resource and add
**SDS200 Waterfall** from the picker. It needs no entity configuration. The
graphical editor exposes only bounded presentation options; equivalent YAML is:

```yaml
type: custom:sds200-waterfall-card
title: SDS200 Waterfall
density: standard
palette: theme
history_mode: duration
history_seconds: 30
# history: 120  # Used only with history_mode: frames
show_scale: true
show_telemetry: true
show_pointer: false
start_paused: false
grid_options:  # Optional Home Assistant Sections layout metadata
  rows: auto
  columns: full
```

Home Assistant owns `grid_options`; the card accepts this Sections-dashboard
layout metadata without treating it as a Waterfall transport or presentation
option. The Waterfall-specific choices remain bounded as shown above.

`density` is `compact`, `standard`, or `tall`; `palette` is `theme`, `cyan`,
`green`, `amber`, `monochrome`, or one System web palette. `history_mode` is
`frames` or `duration`. Frame mode uses `history` of 60, 120, or 240 frames;
duration mode uses `history_seconds` of 15, 30, or 60 seconds and is still
capped at 240 frames. Existing configurations without `history_mode` continue
to use frame mode; cards newly added through the picker begin with 30 seconds.
The card requires exactly one running SDS200 App discovered through Home
Assistant.
No running App is unavailable, and multiple running SDS200 Apps fail closed so
the card cannot silently select the wrong scanner owner. Enable **Show in
sidebar** for the intended running App so Home Assistant includes it in the
Ingress panel registry used for discovery. Opening `/app/<slug>` directly is
not a substitute for that panel setting.

Visible card instances hold independent demand leases over the daemon's single
shared scanner-side waterfall session. Hiding, removing, or disconnecting a card
aborts its stream; releasing the final live card stops waterfall demand. Pause
freezes only visual history, remains connected, and accumulates no hidden frame
backlog. Clear, stream-generation changes, and teardown remove retained history.
The frequency scale and pointer describe the displayed samples. A paused frame
keeps its original scale. When the first frame with a changed span is
displayed, the card starts new history for that span. Frames with unrecognized
frequency bounds have no frequency labels. Before any frame is displayed, the
scale can show the latest scanner-reported range.
The optional pointer can be moved with pointer, touch, arrow keys, Home, and End;
Escape clears it. It reports interpolated MHz only while the scanner supplies a
valid lower and upper bound, never sends tuning or hold commands, and is not a
calibration claim. Authentication and transport loss use bounded reconnect
delays, and the card stores no authentication or Ingress material in
configuration or browser storage. The daemon refreshes typed Waterfall status
independently of GWF delivery, so the frequency scale follows scanner span
changes. A missed refresh retains the last complete scale without interrupting
live frames.

## Troubleshooting

### Repository does not appear in the App store

Refresh the browser after adding the repository. If the repository still does
not appear, inspect the Home Assistant Supervisor log for repository or App
configuration errors.

### Local App changes do not appear

Refresh the Home Assistant page and Local Apps repository so Supervisor rereads
the updated `config.yaml`.

### Browser audio stays on Buffering

Start a recording and inspect its packet counter. If recording also stays at
zero, verify UDP `50000` before troubleshooting Ingress.

If recording packets advance but live audio is silent, first verify saved
recording playback plus browser, tab, and system audio output. Live Browser Audio
uses Web Audio, while finalized recordings use the browser's native media
playback path, so a browser audio-service problem can affect only the live path.

### Recordings are not visible through Samba or SSH

The default recording library is `/media/sdsctl/recordings`, not
`/data/recordings`. A custom `recording_directory` is also relative to `/media`.
Confirm the Samba or SSH service being used exposes Home Assistant media storage.

### MQTT Discovery is missing

Confirm the Home Assistant MQTT integration is active and check the App Logs tab
for MQTT service errors.

### Logs

App stdout and stderr are available from the Home Assistant App Logs tab.
