# Home Assistant App

Milestone 20.11 packages the existing `sdsctl daemon` ownership runtime and
daemon-backed web dashboard as one Home Assistant App. The App is an adapter and
process supervisor around those existing services; it does not create another
scanner control connection, PSI stream, RTSP/RTP session, recording owner, or
Home Assistant-specific scanner state machine.

## Architecture

The App normally starts three child processes:

1. the existing foreground `sdsctl daemon`, which remains the only scanner owner;
2. the private HTTP adapter used by the optional Home Assistant Core live-audio
   integration; and
3. the existing `sdsctl web` service in explicit Home Assistant Ingress mode.

Advanced mode can add one fourth child: a password-authenticated native HTTPS
dashboard. It is a second view of the same daemon, not another scanner owner.

The App supervisor starts the daemon first, probes the private daemon API until it
is ready, and only then starts the HTTP children. Failure of any required child
fails the App and stops its siblings. Shutdown stops browser and media children
before the daemon so active streams close before daemon-owned recordings, audio,
MQTT, and scanner ownership are finalized.

Private runtime files live under `/run/sdsctl`:

- `daemon.sock`
- `events.sock`
- `pcmu.sock`
- `recordings.sock`
- `waterfall.sock`
- generated `home-assistant-advanced-context.json`, containing only the
  Supervisor-reconciled non-secret advanced options and port state
- generated `daemon-remote.toml` when advanced daemon access is enabled
- generated `daemon-mqtt.toml`

These remain container-private Unix-domain interfaces. The Home Assistant App
does not expose them as LAN TCP services.

## Requirements

The App requires:

- Home Assistant OS with Apps/Supervisor support;
- a LAN-connected Uniden SDS200 reachable from the Home Assistant host;
- an available Home Assistant MQTT service;
- host UDP port `50000` available for SDS200 RTP audio; and
- browser access to the Home Assistant frontend for Ingress.

Home Assistant OS is the physically validated release target. Other historical
or development Supervisor-based installation types are not part of the v0.20.0
release validation matrix.

The current Home Assistant MQTT adapter supports the non-TLS MQTT service shape
used by the tested deployment. If Supervisor reports the selected MQTT service
with TLS enabled, App startup rejects that service instead of silently weakening
or misconfiguring transport security.

## Configuration

The App exposes these options:

| Option | Required | Default | Meaning |
| --- | --- | --- | --- |
| `scanner_host` | yes | none | SDS200 LAN hostname or IPv4 address |
| `mqtt_topic_prefix` | no | `sdsctl` | Generic daemon MQTT topic root |
| `recording_directory` | no | `sdsctl/recordings` | Path below `/media` |
| `remote_daemon_enabled` | no | `false` | Enable the authenticated daemon-client listener after its matching Network mapping and private credentials are ready |
| `native_dashboard_enabled` | no | `false` | Enable the password-authenticated native HTTPS dashboard after its matching Network mapping and private credentials are ready |
| `advanced_access_server_name` | advanced only | empty | Private certificate identity used by both advanced services |
| `advanced_access_host_address` | remote daemon only | empty | Literal private Home Assistant host address placed in downloaded daemon-client profiles |
| `qualified_sds200_menu_control_enabled` | no | `false` | Enable only the physically qualified SDS200 `Version 1.26.01` one-press Menu boundary from fresh `Trunk Scan` / `trunk_scan` context |
| `scanner_display_config` | no | empty | Absolute path to the administrator-managed display-profile deployment TOML, normally `/data/scanner-display-deployment.toml` |

The v0.31.0 image and catalog publish this matching nine-field contract as one
atomic release. Both new options default to disabled/empty, so an ordinary
upgrade preserves existing behavior. Do not add either field to an older
installed App whose strict parser still expects the seven-field v0.30.0
contract. When explicitly enabled on the matching v0.31.0 image,
`qualified_sds200_menu_control_enabled` adds only the already qualified SDS200
`Version 1.26.01` one-press Menu boundary to the daemon. Every request still
requires fresh `Trunk Scan` / `trunk_scan` evidence; it does not enable another
key, a held gesture, a sequence, a retry, or a post-acknowledgement state claim.

`scanner_display_config` never searches for, initializes, imports, repairs, or
changes profile storage at startup. Configure it only after preparing the
deployment manifest, source copy and private accepted-state directory with the
[administrator workflow](scanner-display-profile-import.md). Empty keeps the
feature disabled. A configuration change requires an App restart; it does not
create a watcher or automatic Favorites List synchronization.

On October 2, 2026, the exact source-pinned `d0389e7` candidate completed a
bounded visual-only Home Assistant Ingress acceptance. Read-only checks inside
the candidate verified one exact enable flag, SDS200 firmware `Version 1.26.01`,
`Trunk Scan` / `trunk_scan`, inactive recording, the advertised
`scanner.front_panel.press` operation, and a 27-key inventory with only `M`
available. A live Web inventory GET returned exactly that projection and the
user reported a visual pass. No Menu POST, daemon control request or scanner key
was sent. The exact normal App source/image, options, Network mapping, manual
boot setting, App-data contents, media contents and Home Assistant Core state
were restored afterward. This acceptance does not publish the candidate option,
repeat the closed physical press or qualify another key.

Home Assistant writes these values to `/data/options.json`. The App reads that
file at startup and converts the Supervisor MQTT service response into the
existing strict daemon MQTT configuration.

`recording_directory` is always interpreted relative to Home Assistant `/media`.
The default resolves to `/media/sdsctl/recordings`. Absolute paths, empty path
components, `.` and `..` traversal components, backslashes, and malformed values
are rejected before the daemon is started.

The MQTT password is never written into the generated TOML file. It is supplied
to the daemon through a dedicated environment variable. The Supervisor token is
used only by the App supervisor while resolving the MQTT service and is removed
from both daemon and web child environments.

Home Assistant Discovery is enabled by the App adapter. Semantic MQTT scanner
commands remain disabled.

Leave both advanced enable switches off, both advanced names empty, and both
optional TCP Network mappings disabled for an ordinary Ingress installation.
For a trusted-private-LAN client/server or kiosk deployment, follow the
[advanced Home Assistant access guide](home-assistant-advanced-access.md). The
App intentionally rejects a switch/mapping mismatch instead of guessing which
service the operator meant to publish.

## Networking

### Scanner RTP audio

SDS200 network audio is negotiated over RTSP, but the scanner sends RTP audio
back to a UDP port selected by the client. A container-local ephemeral port is
not sufficient because the physical scanner must be able to route packets back
through the Home Assistant host.

The App therefore fixes the daemon RTP receive port at UDP `50000`:

```text
sdsctl --host <scanner_host> daemon --rtp-bind-port 50000 ...
```

and publishes the same port through Supervisor:

```yaml
ports:
  50000/udp: 50000
ports_description:
  50000/udp: "SDS200 RTP audio"
```

No host network is required. If recording elapsed time advances but packet and
sample counters remain zero, verify that the App's Network configuration shows
UDP `50000`, that the port is not already in use, and that the scanner can route
UDP traffic to the Home Assistant host.

### Ingress

The web service listens on container port `8099` only for Home Assistant Ingress.
Ingress mode is explicit and separate from the normal standalone loopback mode.

The Ingress application guard admits only the actual Supervisor proxy peer
`172.30.32.2` and returns `403` to other peers. Uvicorn proxy-header processing
is disabled so an untrusted forwarded address cannot replace the real ASGI peer.

Home Assistant performs user authentication before forwarding the request. The
App does not publish the dashboard port directly to the LAN.
The standalone authenticated LAN mode is mutually exclusive with Ingress and is
not layered onto the App's Supervisor-authenticated request path.

Dashboard assets, API requests, Server-Sent Events, browser audio, scanner
controls, Swagger/ReDoc assets, saved recording playback, and recording downloads
derive their URLs from the active Ingress prefix rather than assuming `/`.

If an SSE response fails, including when an App restart temporarily produces a
terminal Ingress proxy response, the dashboard closes that EventSource and owns
one tracked two-second recreation timer for the same prefixed URL. Two-second
status polling remains active until the replacement EventSource opens, whose
first event supplies its authoritative snapshot. Hiding or leaving the page
cancels the pending retry so a later visibility restoration creates exactly one
stream.

Long-lived SSE and audio responses are compatible with Home Assistant Ingress
streaming.

## Browser audio

The preferred browser renderer is AudioWorklet. Some Home Assistant installations
are opened over a non-secure HTTP browser origin where the browser can construct
an `AudioContext` but does not expose `audioWorklet`.

The dashboard feature-detects that condition. When AudioWorklet is available it
uses the normal packaged `audio-worklet.js` renderer. Otherwise it falls back to
a script-driven Web Audio processor with the same G.711 mu-law decoding, bounded
buffering, gap insertion, and linear resampling behavior.

The browser still consumes the same daemon-owned PCMU stream in both cases.

## Persistent recordings

The App maps Home Assistant media storage read/write. Daemon-owned recordings are
stored under:

```text
/media/<recording_directory>
```

The default option therefore produces:

```text
/media/sdsctl/recordings
```

Finalized WAV files and adjacent metadata sidecars remain available after App
restart and can be managed through Home Assistant media storage. Samba or SSH
tools can also manage the files when those services expose `/media`.

On upgrade from v0.20.0, the App migrates the legacy `/data/recordings` tree into
the configured media library before starting the daemon. Migration preserves
nested relative paths and sidecars, preflights all destination collisions, and
never overwrites a differing file. Missing destinations are copied with metadata
and byte-verified before the source is removed. An identical destination is
treated as an already completed copy, allowing an interrupted migration to
resume safely.

Changing `recording_directory` later selects a different media library; it does
not implicitly move files between two already existing `/media` libraries.

The web dashboard lists finalized recordings through the existing private
recording-file service rather than opening arbitrary paths. Saved recordings can
be played or downloaded through Ingress.

## Home Assistant MQTT Discovery

The App enables the daemon's Home Assistant MQTT Discovery adapter plus the
dedicated Milestone 20.12.3 Home Assistant control adapter. One SDS200 device
contains thirty-eight fixed components, with twenty-two default read-only
entities, nine disabled-by-default diagnostics, and seven scanner controls.

| Component | Home Assistant platform |
| --- | --- |
| Daemon State | sensor |
| Daemon Started At (Last Reported) | diagnostic timestamp sensor, disabled by default |
| Scanner Connection | binary sensor |
| PSI Activity | diagnostic binary sensor, disabled by default |
| Screen Kind | sensor |
| Weather Mode (Last Reported) | diagnostic sensor, disabled by default |
| Close Call Screen (Last Reported) | diagnostic sensor, disabled by default |
| Channel Type (Last Reported) | diagnostic sensor, disabled by default |
| System | sensor |
| Department | sensor |
| Site | sensor |
| Channel | sensor |
| Channel Number | sensor |
| Frequency | sensor |
| Modulation | sensor |
| Service Type | sensor |
| Tone-Out Tone A | sensor |
| Tone-Out Tone B | sensor |
| Talkgroup ID | sensor |
| Unit ID | sensor |
| P25 Status (Reported) | sensor |
| Battery (Raw) | sensor |
| Signal | sensor |
| RSSI | sensor |
| Audio | binary sensor |
| Scanner Mute (Last Reported) | diagnostic binary sensor, disabled by default |
| Scanner Volume (Last Reported) | diagnostic sensor, disabled by default |
| Scanner Squelch (Last Reported) | diagnostic sensor, disabled by default |
| Configured Audio Outputs | diagnostic sensor, disabled by default |
| Recording | binary sensor |
| Recording Status | sensor |
| System Hold | switch |
| Department Hold | switch |
| Site Hold | switch |
| Channel Hold | switch |
| Previous Channel | button |
| Next Channel | button |
| Reconnect Scanner | button |

Enable **PSI Activity** from the device's entity list to see whether scanner
push updates are active. The diagnostic is unavailable when the daemon or
scanner is disconnected or the daemon has no Boolean PSI activity value.
With MQTT state retention disabled, a newly subscribed sensor waits for a
fresh PSI activity report instead of showing a retained report from an earlier
configuration.

Device metadata includes Uniden as manufacturer plus scanner model and firmware
when the daemon's authoritative snapshot contains them.

Screen Kind is a fixed read-only sensor over the canonical radio-state topic. It
reports `unknown` when `screen_kind` is missing, null, or empty and remains
available across mode changes. Site, Channel Number, Frequency, Modulation,
Service Type, configured Tone-Out Tone A and Tone B, Talkgroup ID, Unit ID,
P25 Status (Reported), and Battery (Raw) use the existing generic radio-state
topic. Each sensor is unavailable
when its nullable field is absent, null, or empty for the current scanner mode,
so a prior value is not presented as current. The component inventory remains
fixed; mode changes do not create or remove discovery components. Tone-Out
values are scanner configuration, not detected search or Close Call `SAD`.
Talkgroup and unit prefixes and leading zeroes are preserved. P25 status is the
scanner-reported raw value, and battery is the raw finite scanner value; neither
sensor infers a unit, percentage, range, charging state, or undocumented P25
meaning.

**Weather Mode (Last Reported)** shows the scanner's literal mode when the daemon
and scanner report a connection and the last radio state supplies it on a Weather
screen. Enable it on the device's entity list. A retained value can reappear on
reconnect and stays the last report until new radio state arrives. See
[Daemon MQTT publication](daemon-mqtt.md#home-assistant-mqtt-discovery).

Enable **Close Call Screen (Last Reported)** on the device's entity list to see
the scanner's literal `cc_searching` or `close_call` screen ID while the daemon
and scanner are connected and the radio reports Close Call Only mode. Other
screens, unfamiliar IDs, and missing reports make the entity unavailable.
The last retained report may reappear after reconnect. A Close Call hit or hold
requires separate scanner evidence.

**Channel Type (Last Reported)** shows the scanner's reported channel type,
such as Talkgroup or Conventional frequency. Enable it on the device's entity
list. It is unavailable when the daemon or scanner is offline or the report
is missing or unfamiliar. See [Daemon MQTT publication](daemon-mqtt.md#home-assistant-mqtt-discovery)
for all supported types.

**Scanner Mute (Last Reported)** shows the latest scanner-reported `Mute` or
`Unmute` flag while the daemon and scanner report a connection. Enable it on
the device's entity list. A missing or unfamiliar flag makes it unavailable.
The retained state may reappear on reconnect until the next scanner report.

**Scanner Volume (Last Reported)** shows the scanner's numeric volume setting,
including zero. It requires an online daemon, a connected scanner, and a level
within range. Enable the diagnostic on the device's entity list. The setting
updates from the scanner's report or a confirmed readback.

Enable **Daemon Started At (Last Reported)** on the device's entity list to see
when the last reported daemon run began, including while the scanner is
disconnected. A retained timestamp may appear until the daemon sends its fresh
snapshot after an MQTT reconnect.

**Scanner Squelch (Last Reported)** shows the scanner's reported squelch
level, including zero, when the daemon and scanner are online and the report
is within range. Enable it on the device's entity list. A retained level may
reappear after reconnect. See [Daemon MQTT publication](daemon-mqtt.md#home-assistant-mqtt-discovery)
for model ranges and availability.

Enable **Configured Audio Outputs** on the device's entity list to show the
number of committed daemon audio destinations. Zero indicates an active empty
configuration. Temporary browser audio and manual recordings leave the count
unchanged. A reload that fails before commit preserves the previous count.
The entity becomes unavailable when the destination coordinator or daemon is
unavailable. Check the destination itself to verify PCM delivery. On MQTT
reconnect, the daemon publishes the current count before announcing `online`.
The [Daemon MQTT publication guide](daemon-mqtt.md#home-assistant-mqtt-discovery)
explains how the count is retained.

The App keeps the generic daemon MQTT request-envelope command transport
disabled. Home Assistant controls instead use seven exact dedicated QoS 0,
non-retained topics below:

```text
<mqtt_topic_prefix>/home_assistant/control/
```

The four Hold switches publish `ON` or `OFF` and are non-optimistic. Their state
comes from the authoritative daemon radio-state topic, so a rejected command
does not falsely change the switch. A Hold switch is available only when the
daemon is online, the scanner is connected, and the corresponding hold state is
currently meaningful.

Previous Channel and Next Channel publish `PRESS`. They are available only for a
current trunked `TGID` or conventional `ConvFrequency` channel with a valid SDS200
channel index. The adapter reuses the existing bounded current-channel semantic
resolver and translates the action to `scanner.previous` or `scanner.next`. Its
navigation context comes only from the latest ordered daemon radio state and is
cleared on scanner disconnect or event-stream resynchronization until a fresh
authoritative state arrives.

Reconnect Scanner publishes `PRESS` to the dedicated reconnect topic. The daemon
retains the existing capability check, so unsupported transports still reject
the semantic `scanner.reconnect` operation.

Home Assistant never supplies a daemon request ID. The adapter creates a fresh
internal request ID for every accepted action and dispatches through the existing
typed daemon-control boundary. It does not expose raw scanner keys, publish to
the generic `<mqtt_topic_prefix>/commands` topic, create a response topic, or
open another scanner/control session.

The two entity-based Lovelace cards remain read-only and transport-free. Scanner
controls are standard Home Assistant switch and button entities rather than
direct card, App HTTP, scanner, or MQTT calls. The separate waterfall card uses
only authenticated Home Assistant frontend and App Ingress APIs; it never sends
scanner controls.

### Example dashboard with native Home Assistant cards

The [SDS scanner dashboard example](examples/home-assistant-mqtt-dashboard.yaml)
uses six native Entities cards in a Sections view. It shows the 22 read-only
MQTT Discovery entities that are enabled by default and uses your active Home
Assistant theme.

1. In **Settings > Devices & services**, open the MQTT integration and find your
   Uniden scanner device. Check the entity IDs on its device page and update your
   copy of the YAML where they differ. The example IDs assume a newly discovered
   device named **Uniden SDS200**. Renamed devices or existing registry entries
   may use different IDs.
2. In **Settings > Dashboards**, choose **Add dashboard > New dashboard from
   scratch** and create a separate dashboard. [Managing dashboards](https://www.home-assistant.io/dashboards/dashboards/#creating-a-new-dashboard)
3. Open the new dashboard and select **Edit dashboard**. From the three-dot menu,
   open **Raw configuration editor**, paste the full YAML, and save it.
4. Check **Scanner connection** and **Daemon state** first. Fields that only
   apply to certain scanner modes can show **Unavailable**. For example, the
   Tone-Out rows show the configured tones when the scanner reports them.

## Installation from the Home Assistant App repository

For a normal published installation:

1. open **Settings > Apps** in Home Assistant;
2. open **App store**;
3. open the top-right three-dot menu and choose **Repositories**;
4. add `https://github.com/stevenboyd78/sdsctl`;
5. open the new repository and select **sds200**;
6. install the App;
7. configure `scanner_host` and, if needed, `mqtt_topic_prefix` or
   `recording_directory`;
8. start the App and open **Web UI**.

Published releases use the image configured in
`home-assistant/sds200/config.yaml`. The App version and package version match
the release tag, and the release workflow publishes amd64 and aarch64 images
plus the generic multi-architecture GHCR image.

The repository installation path is the normal distribution mechanism.
Copying files into `/addons` is not required for a published release.

## Local HAOS development

For development against physical hardware, Home Assistant supports local Apps
under `/addons/<slug>`. The repository Dockerfile requires the project source
context, so create a staging directory containing the App manifest/Dockerfile
plus the Python project files:

```bash
STAGE="${HOME}/sds200-ha-app-dev"

rm -rf "${STAGE}"
mkdir -p "${STAGE}"

cp home-assistant/sds200/Dockerfile "${STAGE}/"
cp home-assistant/sds200/config.yaml "${STAGE}/"
cp .dockerignore pyproject.toml README.md LICENSE "${STAGE}/"
cp -a src "${STAGE}/"

sed -i   's|^image: "ghcr.io/stevenboyd78/sds200-home-assistant"$|# image: "ghcr.io/stevenboyd78/sds200-home-assistant"|'   "${STAGE}/config.yaml"
```

Copy that staged directory to `/addons/sds200` through the Home Assistant Samba
or SSH App, refresh the Local Apps repository, then install/rebuild the local
`sds200` App. Commenting out `image:` is development-only; the committed
production manifest retains the GHCR image reference.

Python bytecode is excluded from App build contexts through `.dockerignore`.

Useful Home Assistant developer references:

- https://developers.home-assistant.io/docs/apps/configuration/
- https://developers.home-assistant.io/docs/apps/testing/
- https://developers.home-assistant.io/docs/apps/presentation/
- https://developers.home-assistant.io/docs/apps/security/

## Operation

After installation:

1. set `scanner_host`;
2. leave `mqtt_topic_prefix` at `sdsctl` unless a different namespace is needed;
3. leave `recording_directory` at `sdsctl/recordings` unless another Home
   Assistant media subdirectory is preferred;
4. leave `qualified_sds200_menu_control_enabled` off and
   `scanner_display_config` empty unless their bounded procedures have been
   deliberately prepared;
5. start the App;
6. open **Web UI**;
7. confirm live scanner state;
8. exercise browser audio or recording as needed.

Normal routine startup is intentionally quiet. App stdout/stderr is available
from the Home Assistant App Logs tab when a failure occurs.

## Live scanner audio media source

Milestone 29.2 packages a separate versioned Home Assistant custom integration
that exposes `media-source://sdsctl/live`. The App does not install, activate,
reload, restart, update, or remove that integration during normal startup. See
[the live-audio integration guide](home-assistant-live-audio.md) for its exact
MP3 representation, private Core-to-App capability boundary, deliberate
Ingress-only digest-confirmed install/update/rollback/removal actions, App DNS
identity rules, automation syntax, target limitations, and test workflow.

## Bundled Lovelace cards

The v0.31.0 Home Assistant App installs four first-party SDS200 cards and one
declarative aggregate entry point. Mimic-SDS and the updated Waterfall card ship
with one shared Ingress session manager and must be updated together; see the
[Mimic-SDS card guide](home-assistant-mimic-card.md).

```text
/homeassistant/www/sds200/sds200-card.js
/homeassistant/www/sds200/sds200-display-card.js
/homeassistant/www/sds200/sds200-waterfall-card.js
/homeassistant/www/sds200/sds200-mimic-card.js
/homeassistant/www/sds200/sds200-cards.js
```

Home Assistant serves them to the frontend as:

```text
/local/sds200/sds200-card.js?v=62bc28e5384a0c192bacba66f423b0d412fab4b4163836b78e66d0510ea09b8e
/local/sds200/sds200-display-card.js?v=09ab5805fc0fa2d32c7757709ae212d0f73e8df3f0df9fba402966ab0857d166
/local/sds200/sds200-waterfall-card.js?v=4699ffca2f3f22df1099800cdb9b2da46b6a88cabe6bf571be7759a4a52ace19
/local/sds200/sds200-mimic-card.js?v=770f48eb8f08bd7be38f86688f7d0c4da057b4e1e78ce02482386a5c4b8e320a
/local/sds200/sds200-cards.js?v=37897291a25485db5f8213f973789cb0c3ddff0c6f2a1f53ea89346079de623b
```

The `v` value is the exact SHA-256 of the installed JavaScript module. Home
Assistant serves `/local` resources with a long public cache lifetime, and HTTP
and HTTPS browser origins maintain independent caches. The content-addressed
query prevents one origin from continuing to execute an older card after an
App update. Register the complete manifest-declared URL, including `?v=...`,
and replace that resource URL whenever the packaged digest changes. The
underlying filename remains stable; the query contains no credential or private
host information. The value is a content digest, not an operator-selected or
custom version string.

Milestone 29.2 physical acceptance replaced all three legacy resource
registrations with their exact manifest-declared URLs. The same dashboard then
rendered seven SDS200 display cards over both the direct HTTP origin and the
external HTTPS origin with no configuration errors. In particular, the
previously stale HTTPS Auto Display card rendered `Auto / Detail` with its
configured `dracula` palette, proving that the digest-qualified URL separates a
new module revision from each origin's older cached bytes.

The byte-identical source modules are independently packaged inside the Python
distribution as:

```text
sds200/themes/home-assistant/compact/
sds200/themes/home-assistant/sds200-display/
sds200/themes/home-assistant/waterfall/
sds200/themes/home-assistant/mimic-sds/
sds200/themes/home-assistant/sds200-cards.js
```

Each card package contains a versioned manifest and its one declared JavaScript
module. The top-level aggregate module contains only ordered imports of those
four manifest-declared digest-qualified URLs. A validated immutable built-in
registry supplies the installer order,
module source, custom-element identity, installed filename, and public resource
URL. Invalid or undeclared package content is rejected before installation.
This is a built-in packaging boundary. Managed third-party Home Assistant
packages require an explicit executable-code trust acknowledgement and separate
digest-confirmed activation. The App does not automatically discover, approve,
install, execute, or replace managed modules.

For a new installation, register only the complete aggregate URL above in
**Settings > Dashboards > Resources** as a **JavaScript Module**. It
loads all four cards in deterministic manifest order. The four complete
individual URLs above remain supported when only selected cards are wanted and
for existing installations. Registering the aggregate beside an individual
module is safe but redundant; the guarded card and picker registrations remain
idempotent. HACS is not required. The original **SDS200 Scanner** card remains
read-only. The additive **SDS200 Display** card provides five
explicit layouts—Simple, Detail, Search/Close Call, Weather, and Tone-Out—plus
an opt-in Auto layout, and Color, Black on White, and White on Black palettes.
The **SDS200 Waterfall** card renders the App's authenticated relative,
uncalibrated spectrum stream with bounded frame-count or elapsed-time history
and an optional display-only frequency pointer. All three graphical editors
additionally expose the same 21 System web palettes. The selection is stored per
card, changes presentation only, and does not follow or alter the web
dashboard's browser-local palette choice.

If the App creates Home Assistant's `www` directory for the first time, restart
Home Assistant Core once before registering the resource so `/local` becomes
available.

To migrate an existing installation, add the aggregate URL first, reload the
Home Assistant frontend, and verify all three cards. The operator may then
remove the three individual resource records. Removing those records does not
remove dashboard cards or their configuration. The App never adds, updates, or
deletes resource records automatically.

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

The compact and display cards intentionally avoid calls to the App, daemon,
scanner, MQTT broker, or Home Assistant APIs. They subscribe only to Home
Assistant's supported `states` data context through the frontend
`context-request` mechanism. The waterfall card is also read-only, but uses
Home Assistant's authenticated frontend API context to create and validate an
Ingress session and then streams from the one running SDS200 App. It never opens
a scanner transport or publishes high-rate samples through MQTT.

You can include `uix` or `card_mod` styling settings in the YAML for any
bundled card. If you already use [UIX](https://github.com/Lint-Free-Technology/uix)
or [card-mod](https://github.com/thomasloven/lovelace-card-mod), the extension
applies these settings to the card. The cards inherit Home Assistant theme
styles without either extension. See [Native card themes](#native-card-themes)
for the tested setup and an example of per-card styling.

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

With `palette: theme`, the compact Scanner card follows the active Home
Assistant theme through the native `ha-card` element. This includes the card's
background, border, and shadow, plus the theme's title and text styling.
Choose the theme in Home Assistant's dashboard or profile settings.
An explicit scanner palette sets the scanner colors independently.

Use the actual entity IDs created by the SDS200 MQTT Discovery device. The card
remains deliberately read-only. Milestone 20.12.3 scanner controls are separate
standard Home Assistant switch and button entities, so the card does not acquire
a scanner, daemon, MQTT, or Home Assistant service-call transport.

For the scanner-style presentation, add **SDS200 Display** from the picker and
configure the display entities. To use automatic presentation,
also configure the Screen Kind entity. The graphical editor selects the layout,
automatic scanning fallback, palette, and fit mode. Equivalent YAML starts with:

```yaml
type: custom:sds200-display-card
title: SDS200 Display
layout: auto  # auto, simple, detail, search, weather, or tone_out
scan_layout: detail  # simple or detail when Auto is scanning or cannot classify
palette: color  # scanner preset or one System web palette
fit: viewport   # card or viewport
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

Auto maps `search` and `close_call` to Search/Close Call, `weather` to Weather,
and `tone_out` to Tone-Out. `scanning`, `unknown`, unavailable, missing, and
future values use `scan_layout`. Explicit layouts ignore Screen Kind and retain
their existing behavior. Existing cards remain Simple by default unless Auto is
selected. The four raw telemetry fields appear only when selected. Compact-card
configurations that omit them keep their previous row structure; Display Detail
configurations that omit them keep the previous two-column detail grid.
Special layouts prefer the scanner-reported channel name. Weather and Tone-Out
prefix configured channel numbers with `WX` or `FTO`; unnamed Search and Close
Call activity falls back to the active frequency.

`card` fit fills the available Lovelace column while retaining a 4:3 surface.
`viewport` fit grows to the smaller width- or height-constrained size, centers
the surface, and keeps it within the dynamic viewport without internal scrolling.
The outer card uses the active Home Assistant theme for its surface, border,
and shadow. The scanner frame inside uses the selected scanner palette.
Text truncates when necessary to preserve the information grid. Open
**Scanner names** to read the full configured System, Department, Channel,
and Site names. In Sections the card defaults to automatic rows when
these names are configured. A fixed row height can narrow the 4:3 frame.
The layouts are
an original accessible presentation inspired by the information
hierarchy on pages 38–39 of the
[SDS200 Owner's Manual](https://www.uniden.info/download/ompdf/SDS200om.pdf);
they do not copy scanner artwork, branding, or fonts.

The compact card includes optional Tone A and Tone B detail rows, and the
`tone_out` display layout presents both configured values. Numeric zero with an
optional `Hz` suffix is displayed as `Detect`, matching the scanner's
tone-frequency detection configuration, while nonzero or unrecognized nonempty
scanner text is shown unchanged. The Home Assistant sensor retains the raw text.

For the live spectrum presentation, add **SDS200 Waterfall** from the picker.
It does not require entity IDs, a scanner address, an App slug, a private Ingress
identifier, a URL, or credentials in the card configuration. The graphical
editor exposes only bounded presentation choices. Equivalent YAML is:

```yaml
type: custom:sds200-waterfall-card
title: SDS200 Waterfall
density: standard  # compact, standard, or tall
palette: theme  # theme, Waterfall preset, or one System web palette
history_mode: duration  # duration or frames
history_seconds: 30  # 15, 30, or 60; used by duration mode
# history: 120  # 60, 120, or 240; used by frame mode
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

The default `theme` palette inherits colors from the card's Home Assistant
shell. It recolors the spectrum and history while live, paused, or idle. When a
theme uses a gradient or image for the card surface, the charts use the theme's
solid card color or the built-in fallback. Explicit Waterfall presets and System
web palettes continue to use their configured chart colors.

Existing card configurations that omit `history_mode` remain in compatible
frame mode, including exact string-serialized `60`, `120`, and `240` editor
values. Cards newly added through the picker select 30-second duration history.
Duration placement uses accepted monotonic browser receipt time, leaves visible
gaps when delivery pauses or slows, and remains capped at 240 frames as a second
independent memory bound.

The card discovers the SDS200 panel through Home Assistant's frontend context,
asks Home Assistant for an authenticated App Ingress session, and requires
exactly one running SDS200 App. No App produces an unavailable state; multiple
running SDS200 Apps fail closed so the card cannot silently select the wrong
scanner owner. The intended running App must also have **Show in sidebar**
enabled so Home Assistant advertises it in the Ingress panel registry. Opening
`/app/<slug>` directly does not register a hidden App for card discovery. This
is especially important during Local App validation when an installed but
stopped published App may retain the visible panel. Stop obsolete Local Apps,
enable the intended owner's panel, and leave only one SDS200 App running.

Each connected and visible card owns its own demand lease over the daemon's one
shared waterfall session. Hidden, removed, or disconnected cards abort their
streams. The last released lease stops scanner-side waterfall demand. **Pause**
freezes visual history while retaining the live lease and does not accumulate a
hidden frame backlog; **Clear** removes only that card's retained history.
Stream-generation changes and teardown also clear retained history. History,
input lines, reconnect delay, Canvas dimensions, device-pixel scaling, queued
repaint work, and frame count are bounded. The stream is relative and
uncalibrated; it is not a calibrated signal level or measurement instrument.
The daemon refreshes typed Waterfall status at a separate bounded cadence, and
every live frame can carry its current session snapshot.
The frequency scale and pointer describe the displayed samples. A paused frame
keeps its original scale. When the first frame with a changed span is
displayed, the card starts new history for that span. Frames with unrecognized
frequency bounds have no frequency labels. Before any frame is displayed, the
scale can show the latest scanner-reported range.
A failed status refresh preserves the daemon's last known range and frame
delivery continues.

When `show_pointer` is enabled, pointer or touch movement over either Canvas and
the arrow, Home, and End keys move one shared vertical guide; Escape clears it.
The adjacent output interpolates the validated scanner-reported lower and upper
bounds and formats the result in MHz. Invalid or incomplete bounds make the
output unavailable. This is a display aid only: it does not tune, hold, search,
change scanner span, or establish a calibrated frequency measurement.

Ingress authentication is shared between card instances, but stream leases and
presentation settings remain independent. Authentication expiry, an App restart,
or a transport interruption produces a visible bounded reconnect state. The card
requests Server-Sent Events so Home Assistant Ingress forwards each record
without NDJSON response buffering, while retaining validated NDJSON decoding for
direct compatibility. It expires its displayed frame-rate sample window even
when delivery pauses, so stale history cannot be presented as a current rate. It
does not store authentication material, Ingress identifiers, private endpoints,
or scanner addresses in configuration, browser storage, diagnostics, or logs.

### Waterfall card reference presentations

These deterministic Chrome captures use fictional spectrum and frequency data.
They contain no scanner address, credential, Home Assistant identity, private
Ingress value, or local programming information.

Desktop, 1920×1080 CSS pixels:

![SDS200 Waterfall card at a 1920 by 1080 desktop viewport](assets/home-assistant/home-assistant-waterfall-1920x1080.png)

Raspberry Pi or wall panel, 800×480 CSS pixels:

![SDS200 Waterfall card at an 800 by 480 panel viewport](assets/home-assistant/home-assistant-waterfall-800x480.png)

Phone, 390×844 CSS pixels at DPR 2:

<img src="assets/home-assistant/home-assistant-waterfall-390x844-dpr2.png" alt="SDS200 Waterfall card at a 390 by 844 phone viewport" width="390">

Regenerate all three through the same real-Chrome lifecycle audit:

```bash
node scripts/audit_web_dashboard_browser.mjs \
  --timeout-ms 30000 \
  --waterfall-screenshot-dir docs/assets/home-assistant
```

### Native card themes

Choose a Home Assistant theme for the dashboard view or profile. For example,
select **LCARS Default** after installing HA-LCARS. The compact **SDS200
Scanner** card follows native theme variables such as `--ha-card-background`,
`--ha-card-border-color`, and `--ha-card-header-color` with `palette: theme`.
The outer **SDS200 Display** card follows the same Home Assistant theme. Its
scanner face uses the selected palette, such as `black_on_white`.

If you already use UIX, add this top-level block to the YAML of the card you
want to outline. It targets the outer card surface and leaves the Display
scanner face in its selected palette.

```yaml
uix:
  style: |
    ha-card, :host(ha-card) {
      outline: 2px dashed rgb(29, 211, 162);
      outline-offset: -3px;
    }
```

The stock Markdown, SDS200 Scanner, and SDS200 Display cards were compared
in a disposable Lovelace Sections view on Home Assistant Core `2026.12.2`
with frontend `20261125.5`. The comparison covered the default theme and
HA-LCARS `4.1.4` with UIX `9.2.1`, at desktop (1280 × 800) and phone
(390 × 844) viewports on initial load and refresh. The fixture used fictional
entities and fallback fonts and focused on native cards in Lovelace.
[HA-LCARS release](https://github.com/th3jesta/ha-lcars/releases/tag/HA-LCARS-4.1.4)
· [UIX card styling for the tested version](https://github.com/Lint-Free-Technology/uix/blob/dba5753f481dd2da826811f8a1a17af03d64cc2a/docs/source/using/cards.md)

## Security boundary

The default App deliberately avoids `host_network`.

By default, only SDS200 RTP UDP `50000` is published. The web dashboard remains
behind authenticated Home Assistant Ingress, and the daemon
API/event/PCMU/recording interfaces remain private Unix-domain sockets.

Advanced mode can publish either of two separate TCP services through explicit
Supervisor Network mappings:

| Container port | Protocol and client | Authentication |
| --- | --- | --- |
| `50443/tcp` | encrypted `sdsctl daemon-client` protocol for CLI/TUI clients | independent client ID, secret, TLS certificate, and observe/control scopes |
| `8443/tcp` | native HTTPS dashboard for an ordinary browser or kiosk | private TLS certificate and dedicated dashboard password |

Neither port is enabled by default. Supervisor publishes an enabled App port on
the Home Assistant host rather than binding it to one selected host interface.
Use this mode only on a trusted private LAN, restrict the selected host port with
the network firewall, and never port-forward it to the public Internet. Exact
private-interface binding remains available through the ordinary-host or native
Docker deployment instead.

The advanced lifecycle panel exists only inside authenticated Home Assistant
Ingress. The directly published dashboard excludes the Home Assistant tab,
bridge-key workflow, Core-integration management routes, and advanced credential
routes. One-time client secrets and dashboard passwords are held only in page
memory and are cleared after 60 seconds, when explicitly cleared, or when the
page is hidden or left. Persistent private keys and credentials remain below
App-owned `/data/advanced-access` with private permissions.

The Ingress-only Home Assistant page presents ordinary setup first: install or
update the packaged integration through one recommended two-step action,
restart Home Assistant Core manually, then reveal the short-lived bridge key
only when Home Assistant requests it. Exact digests, rollback, removal, and key
rotation remain available under **Advanced integration maintenance** rather
than competing with the normal path.

Private-LAN access is a separate collapsed expert workflow. App Configuration
owns its service enable switches, private server name, host address, and
Supervisor Network host-port mappings. The dashboard creates the private
identity, one-time operator/display passwords, certificate, and revocable
client files only after those options are saved and the App has restarted.
Those generated secrets are intentionally not App options and are never stored
in browser storage. Open **Settings > Apps > sds200 > Configuration** for the
persistent options; return to **Web UI > Home Assistant** for generated runtime
material.

The SDS200's own LAN protocols and the current non-TLS MQTT adapter are not
encrypted. The App keeps generic daemon MQTT commands disabled, but its seven
dedicated Home Assistant control topics still make authorized broker publishers
scanner-control principals through the bounded semantic adapter. Keep the
scanner, broker, Home Assistant host, and App on trusted networks and restrict
publish authority for the dedicated control namespace accordingly.

## Troubleshooting

### App does not appear after copying a local build

Refresh the Home Assistant page and the Local Apps repository. Supervisor must
reread `config.yaml` before newly added options or port mappings appear.

### Supervisor pulls an image instead of building local source

For local development only, comment out the `image:` line in the staged
`config.yaml`.

### Scanner state works but audio and recording stay at zero packets

Confirm the App Network configuration shows UDP `50000` mapped to host port
`50000`. The daemon can report its audio runtime as running after RTSP setup even
when no RTP datagrams are reaching the container.

### Browser audio remains on Buffering

First check whether a daemon-owned recording receives packets. If recording also
stays at zero packets, troubleshoot UDP `50000` before investigating Ingress.

If recording receives packets but live Browser Audio remains silent, verify
saved-recording playback and browser, tab, and system audio output before
changing the App. Live Browser Audio uses Web Audio while finalized recordings
use the browser's native media playback path. If browser audio output is healthy
but live packets still do not reach the renderer, investigate the
daemon-PCMU/web/Ingress stream path.

### Recordings are not visible through Samba or SSH

The default recording library is `/media/sdsctl/recordings`, not the legacy
`/data/recordings` path. A custom `recording_directory` is relative to `/media`.
Confirm the Samba or SSH service being used exposes Home Assistant media storage.

### MQTT service startup fails

Check the App Logs tab and the configured Home Assistant MQTT service. The
current App adapter rejects an MQTT service that requires TLS.

### MQTT device is missing

Confirm Home Assistant's MQTT integration is active and the App remains running.
The App publishes Discovery after an authoritative daemon snapshot and
republishes it after the configured Home Assistant birth message.

## Physical validation

Milestone 20.11 was validated on August 9, 2026, on Home Assistant OS with a
physical Uniden SDS200 running firmware 1.26.01.

The validation covered:

- local App discovery, build, installation, configuration, and startup;
- live scanner connection and ordered scanning updates through Ingress;
- Channel Hold and release through the browser control API;
- live browser audio through Ingress;
- UDP `50000` RTP delivery through the Supervisor container mapping;
- daemon-owned recording with advancing packet/sample telemetry;
- WAV finalization, inventory, and saved playback;
- recording persistence and playback across App stop/start;
- clean App restart with scanner and audio recovery; and
- all ten Home Assistant MQTT Discovery entities with correct SDS200 model and
  firmware metadata.

That evidence is the historical Milestone 20.11 baseline. The three post-v0.20.1
Home Assistant slices require one tagged repository-managed acceptance run before
v0.20.2 release completion.

### Post-v0.23.0 scoped Controls acceptance

On August 28, 2026, the redesigned Web Controls pane was validated through
authenticated Ingress on an amd64 Home Assistant OS 18.2 host running Core
2026.8.3, Supervisor 2026.07.5, and Docker 29.7.2 against an SDS200 running
firmware 1.26.01. An isolated Local App was built from reviewed source commit
`fe9fc91219c0dcab07e5379b74a1ecdb9df9f5e7`; the repository App remained stopped
during the bounded test so the scanner retained exactly one application owner.

The Controls pane visibly presented the current System, Department, Site, and
Channel, an explicit `Held` or `Not held` state, and Previous, Hold/Release, and
Next actions for every scope without viewport scrolling. The scanner accepted
Previous and Next for System, Department, and Site while their authoritative
targets remained unchanged under the existing held configuration. This proves
the scoped route, authoritative-index resolution, typed daemon dispatch, and
completion path for those observed conditions, but does not claim physical
alternate-item traversal at those three scopes.

For the Channel scope, a temporary hold stabilized Orem/Lindon Police 1.
Previous visibly selected Orem Police Car to Car, and Next restored Orem/Lindon
Police 1. The temporary Channel hold was then released. The Local App was
stopped, the repository-managed 0.23.0 App was restarted, and its authenticated
dashboard reported `Connected`; the repository App was therefore restored as
the sole scanner owner.

### Milestone 31.1 development acceptance

On September 1, 2026, the duration-history and display-only frequency-pointer
slice completed physical acceptance through a deliberately named Local App
built from pull-request head
`91ec4f1c6ae6568ead5868b9f5814ada8596592f`. The amd64 host ran Home Assistant
OS 18.2, Core 2026.8.3, Supervisor 2026.08.0, and Docker 29.6.2 against an
SDS200 running firmware 1.26.01. The published App remained stopped so the
Local App was the sole scanner and audio owner.

The authenticated web Waterfall sustained 4.0 frames per second while a
15-second duration window pruned by receipt time, pause preserved only the
visible bounded history, resume produced no backlog burst, and Clear rebuilt
progressively. The pointer resolved the 1.44 MHz span to exact 94.1800 and
95.6200 MHz bounds around 94.9000 MHz, supported Home, End, arrow, mouse, and
both-canvas interaction, and changed no scanner state. Live 720 kHz and 2.88 MHz
span changes updated the scale without reconnecting before 1.44 MHz was
restored.

Lovelace registered the exact aggregate module digest
`dffbeaa294773419eab0ce8dec4a32317c421faaba5cd74373b46829b6095cad`.
Existing 60-, 120-, and 240-frame cards remained compatible beside a new
graphical-editor-created 15-second duration card; all four rendered at 4.0
frames per second. The editor used a 30-second duration default and normalized
Home Assistant's exact string serialization for the 15-second selection.
Per-card pause and Clear remained independent. Final hidden-card cleanup,
visibility reacquisition, and a guarded App restart all produced fresh histories
and automatic card recovery without a manual reload. The direct non-Ingress
request remained forbidden, and no credentials, capability URLs, scanner
addresses, programming data, or private recordings entered this evidence.

Closure removed the temporary duration card and restored the published v0.26.1
App as the sole scanner owner. Lovelace then registered the released aggregate
module at exact SHA-256
`dbbb246abbf82fff9040c2d3a4ccb7f94ef634bf56795c0c356737bb5faac37f`,
and the three retained frame-count cards rendered normally. The stopped Local
App was uninstalled, its exact `/addons/sds200_31_1` source and local staging
directory were deleted, and the App catalog was reloaded. Post-cleanup audit
found no installed Milestone 31.1 App or temporary source while the published
v0.26.1 App remained started.

### v0.29.2 TUI-only patch acceptance

This patch identifies the TUI application in the top header and retains model
and firmware in Scanner, including a compact summary on short terminals. It
does not change the daemon, protocol, audio, Ingress, credentials, cards, Core
integration, service template, or advanced-access defaults. Existing v0.29.0
App daemons remain compatible; no App upgrade is needed for the new header.

Require the complete automated and publication checks, a clean published client
installation, observe-only preflight, and live updates against the existing
daemon. Verify the new app header and separate Scanner values on the physical
display, preserving the accepted console font, credentials and service settings.
Test compact and wide geometry headlessly and record physical confirmation
separately. This presentation-only gate does not claim the broader v0.29.0
hardware, audio-soak, credential-revocation or cold-boot matrix was repeated.

### v0.29.1 TUI-only patch acceptance

This patch changes only TUI layout and help/log visibility, with matching
release metadata and documentation. It does not change the remote protocol,
daemon, audio transport, Ingress, credentials, cards, Core integration, or
advanced-access defaults. Existing v0.29.0 App daemons remain compatible with
v0.29.1 TUI clients; upgrading the App is not required for the display fix.

Require the complete automated and publication checks, then verify a clean
published client installation, observe-only preflight, live updates against
the existing daemon, and the wide physical display's panel placement and
independent `?`/`G` toggles. Record the operator's physical confirmation
separately from automated geometry checks. Preserve the existing App settings
and both production client identities. The broader v0.29.0 acceptance below
is historical evidence, not a claim that its hardware matrix was repeated for
this layout-only patch.

### v0.29.0 release acceptance gate

After the genuine v0.29.0 tag publishes the matching Python and container
artifacts, upgrade the repository-managed App from v0.28.1. Confirm the App
reports 0.29.0 from its matching published multi-architecture image while its
scanner host, MQTT identities, persistent recordings, aggregate and individual
card resources, custom-integration 0.1.5 artifact, media-source behavior, and
ordinary authenticated Ingress remain compatible.

The ordinary upgrade must leave both optional advanced options disabled, both
TCP mappings `null`, and ports 50443 and 8443 closed from the workstation and
Raspberry Pi while preserving scanner RTP UDP port 50000. Recheck live scanner
state, all meaningful hold and navigation controls, browser audio, recording
finalization, saved playback and download, Waterfall, App restart recovery, and
single scanner ownership before enabling any temporary acceptance listener.

For the managed-display acceptance slice, enable only the reviewed private-LAN
daemon-client mapping and create one independent observe-only Pi identity. The
published `display-client-preflight` and installed service template must produce
the same redacted preflight, 100-by-30 `/dev/tty1` layout, cold-boot startup,
temporary network and App-restart recovery, authorization failure after exact
revocation, recovery after restoration or rotation, optional local playback,
and intentional-quit behavior accepted before release. The Pi service must not
receive control scope or store a dashboard password, server private key, scanner
selector, or secret in the unit or journal.

Finish by disabling the temporary remote service and TCP mapping, restarting
the App, revoking the exact acceptance client, confirming both advanced ports
are closed, removing only the exact Pi and workstation release staging, and
restoring the normal physical-console service. Ingress and the scanner must
remain healthy throughout cleanup. The native HTTPS browser kiosk remains
outside v0.29.0 and public or Internet exposure remains unsupported.

### v0.28.1 release acceptance gate

After the genuine v0.28.1 tag publishes the matching Python and container
artifacts, upgrade the repository-managed App from v0.28.0. Confirm that a real
ordinary browser can load the native HTTPS login page, submit its same-origin
password form, receive the secure session redirect, and render the dashboard
without a Home Assistant tab. The login response must preserve the form's real
same-origin `Origin` value while the exact host and origin checks, self-only
form action, no-store policy, HSTS, secure strict-same-site cookie, and denial
of missing, opaque, wrong, or cross-origin requests remain intact.

Repeat the v0.28.0 advanced-access scope, shared-service, revocation, rotation,
restart-recovery, rollback, and cleanup acceptance against v0.28.1. The App
must remain default-closed after an ordinary upgrade, continue to preserve its
scanner, MQTT, recording, Ingress, integration, card, audio, control, and
Waterfall compatibility, and introduce no public or Internet exposure.

### v0.28.0 release acceptance gate

After the genuine v0.28.0 tag publishes the amd64, aarch64, and generic
multi-architecture images, upgrade the repository-managed v0.27.0 App and
record the exact platform, App image, scanner, Raspberry Pi, and workstation
versions used. The release gate must confirm:

- the App reports 0.28.0 and uses the matching published image without a Local
  App, Local integration, retained share, private capture, development-source,
  or unpublished-image ambiguity;
- existing configuration, all twenty-four fixed MQTT Discovery components,
  persistent recordings, Ingress, controls, browser audio, recording
  finalization, saved playback, aggregate and individual card resources, and
  bounded Waterfall behavior survive the upgrade;
- both optional advanced mappings remain disabled and `null` after the ordinary
  upgrade, TCP ports 50443 and 8443 remain closed from private-LAN clients, and
  authenticated Ingress plus scanner-to-App RTP continue normally;
- one separately reviewed configuration enables only exact Supervisor host
  mappings and matching App options, reports the effective private container
  address without secret material, and fails closed for incomplete,
  contradictory, malformed, conflicting, reserved, wildcard, or public state;
- an independently enrolled Raspberry Pi `observe` identity and workstation
  `control` identity authenticate over TLS 1.3, enforce their different scopes,
  and receive status, events, and accepted-PCMU audio plus a shared
  four-frame-per-second Waterfall without another scanner session;
- the password-authenticated native HTTPS dashboard accepts its exact origin,
  supports the scanner dashboard, controls, browser audio, recordings, and
  Waterfall, and omits the Home Assistant tab, bridge-key workflow, and Core-
  integration routes;
- native HTTPS, remote CLI/TUI clients, and authenticated Ingress coexist;
  disconnecting or pausing one consumer does not interrupt another, bounded
  queues recover authoritatively, and App restart recovery requires no manual
  browser reload or second scanner owner;
- selective revocation or rotation rejects only the intended prior client
  identity while an unrelated identity remains authenticated, and no secret
  value appears in App options, Supervisor responses, URLs, browser storage,
  diagnostics, logs, examples, or public evidence;
- rollback restores both optional mappings to disabled `null` values and closes
  ports 50443 and 8443 from the Raspberry Pi and workstation while ordinary
  Ingress, MQTT, recordings, and scanner RTP remain available;
- the optional Core integration remains independently versioned at 0.1.5 and
  does not require installation, replacement, bridge-key rotation,
  reauthentication, Core restart, or Core reload for this release; and
- the repository-managed App remains the only runtime owner of scanner control,
  status polling, Waterfall polling, and RTSP/RTP audio.

Remove any deliberately named release-validation App, integration, credential,
client profile, container, network, volume, recording, resource rollback copy,
or staging path afterward and restore the preferred production configuration.
Retain no private capability, password, certificate private key, client secret,
address, scanner-programming value, recording, or private-derived hash in public
release evidence. Preserve unrelated operator data, production recordings, SSH
credentials, and Home Assistant configuration.

### v0.27.0 release acceptance gate

After the genuine v0.27.0 tag publishes the amd64, aarch64, and generic
multi-architecture images, upgrade the repository-managed v0.26.1 App and
record the exact platform, App image, and scanner versions used. The release
gate must confirm:

- the App reports 0.27.0 and uses the matching published image without a Local
  App, Local integration, retained share, private capture, or development-source
  ambiguity;
- existing configuration, all twenty-four fixed MQTT Discovery components,
  persistent recordings, Ingress, controls, browser audio, recording
  finalization, saved playback, and aggregate plus individual card resources
  survive the upgrade;
- unchanged 60-, 120-, and 240-frame Waterfall cards remain compatible while a
  duration card defaults to 30 seconds and supports the bounded 15-, 30-, and
  60-second choices without stretching delivery gaps or accumulating a paused
  backlog;
- pause, resume, Clear, visibility changes, final-consumer cleanup, App restart,
  and live scanner-span changes preserve one shared scanner-side Waterfall
  session and recover with fresh bounded history rather than stale rows or a
  catch-up burst;
- the optional pointer works across spectrum and history with mouse, touch, and
  keyboard input, follows validated live lower and upper span bounds, remains
  display-only, and does not tune, hold, search, change span, or claim calibrated
  RF power or frequency;
- the optional Core integration remains independently versioned at 0.1.5 and
  does not require installation, replacement, key rotation, reauthentication,
  Core restart, or Core reload for this release; and
- the repository-managed App remains the only runtime owner of scanner control,
  status polling, Waterfall polling, and RTSP/RTP audio.

Remove any deliberately named release-validation component afterward and
restore the published App as sole scanner owner. Retain no private capability,
recording, address, scanner-programming, provider, credential, validation card,
resource mutation, Local source, or browser-cache data in public release
evidence.

### v0.26.1 release acceptance gate

After the genuine v0.26.1 tag publishes the amd64, aarch64, and generic
multi-architecture images, upgrade the repository-managed v0.26.0 App and
record the exact platform, App image, and scanner versions used. This patch does
not change runtime behavior, so the proportionate release gate must confirm:

- the App reports 0.26.1 and uses the matching published image without a Local
  App, Local integration, retained share, private capture, or development-source
  ambiguity;
- the scanner connects through the existing single-owner boundary, Ingress
  opens, all twenty-four fixed MQTT Discovery components remain available, and
  the aggregate plus retained individual first-party card resources still load;
- existing configuration and persistent recordings survive the upgrade, and a
  finalized recording remains available without adding a new scanner or audio
  owner;
- the optional Core integration remains independently versioned at 0.1.5 and
  does not require installation, replacement, key rotation, reauthentication,
  Core restart, or Core reload for this patch; and
- the repository-managed App remains the only runtime owner of scanner control,
  status polling, Waterfall polling, and RTSP/RTP audio.

Remove any deliberately named release-validation component afterward and
restore the published App as sole scanner owner. Retain no private capability,
recording, address, scanner-programming, provider, credential, or browser-cache
data in public release evidence.

### v0.26.0 release acceptance gate

After the genuine v0.26.0 tag publishes the amd64, aarch64, and generic
multi-architecture images, upgrade the repository-managed v0.25.0 App and
record the exact platform, App image, integration artifact, and scanner versions
used. The release gate must confirm:

- the App reports 0.26.0 and uses the matching published image without a Local
  App, Local integration, retained share, private capture, or development-source
  ambiguity;
- all twenty-four fixed MQTT Discovery components remain available, and the
  aggregate `sds200-cards.js` resource registers the compact Scanner, responsive
  Display, and authenticated Waterfall cards from its manifest-declared SHA-
  qualified imports while all three individual compatibility resources remain
  valid;
- duplicate aggregate and individual loading is idempotent, the App does not
  edit Home Assistant resource records, the Waterfall editor normalizes its 60,
  120, and 240-frame choices, and Home Assistant-owned `grid_options` metadata
  does not invalidate an otherwise supported card;
- three simultaneous visible Waterfall cards share one scanner-side session,
  sustain the phase-stable text-GWF schedule without catch-up bursts, expose
  bounded timing telemetry, follow a physical scanner span change through the
  independent GST refresh, and release final demand after removal, navigation,
  or disconnect;
- Waterfall presentation remains explicitly relative and uncalibrated, the
  qualified text `PWF`/`GWF` path remains authoritative, and no binary GW2
  negotiation or undocumented FFT semantics enter the published runtime;
- the optional Core integration remains version 0.1.5, browses
  `media-source://sdsctl/live`, resolves exact `audio/mpeg`, plays on a reachable
  representative media target, stops cleanly, and leaves zero active or
  outstanding playback leases;
- Ingress, System palettes, all six managed web themes, controls, browser audio,
  recording and finalization, saved playback and download, ordered-event
  recovery, persistent recordings, visible lifecycle confirmations, and App
  restart recovery remain healthy; and
- the repository-managed App remains the only runtime owner of scanner control,
  status polling, Waterfall polling, and RTSP/RTP audio.

Remove the release-validation integration and any deliberately named Local App
afterward. Restore the published App as sole owner, perform only the documented
Core restart or reload, verify preserved recordings, and retain no private
capability, recording, address, scanner-programming, provider, or credential
data in public release evidence.

### v0.25.0 release acceptance gate

After the genuine v0.25.0 tag publishes the amd64, aarch64, and generic
multi-architecture images, upgrade or install the repository-managed App and
record the exact platform, App image, integration artifact, and scanner versions
used. The release gate must confirm:

- the App reports 0.25.0 and uses the matching published image without a Local
  App, Local integration, retained share, or development-source ambiguity;
- all twenty-four fixed MQTT Discovery components and all three first-party card
  modules load from their manifest-declared SHA-qualified resource URLs through
  both applicable dashboard origins;
- the responsive Waterfall card creates authenticated demand only while visible,
  renders explicitly relative and uncalibrated data, and releases final demand
  after removal, navigation, or disconnect;
- the optional Core integration reports version 0.1.5, browses
  `media-source://sdsctl/live`, resolves exact `audio/mpeg`, plays on a reachable
  representative media target, stops cleanly, and leaves zero active or
  outstanding playback leases;
- the selected target can reach Home Assistant's configured internal or external
  URL, while no App capability, Ingress identifier, scanner address, Supervisor
  token, or public audio listener is exposed;
- the Ingress-only Home Assistant workspace retains explicit digest confirmation,
  update/rollback/removal behavior, visible two-step destructive confirmation,
  bridge-key protection, Core-restart guidance, and reauthentication guidance;
- System palettes, all six managed web themes, controls, browser audio,
  recording and finalization, saved playback and download, waterfall, ordered-
  event recovery, persistent recordings, and App restart recovery remain healthy;
  and
- the repository-managed App remains the only runtime owner of scanner control,
  status polling, waterfall polling, and RTSP/RTP audio.

The release-validation integration and any deliberately named Local App must be
removed afterward. Restore the published App as sole owner, perform only the
documented Core restart or reload, verify preserved recordings, and retain no
private capability, recording, address, scanner-programming, or credential data
in public release evidence.

### v0.24.0 release acceptance gate

After the genuine v0.24.0 tag publishes the amd64, aarch64, and generic
multi-architecture App images, upgrade or install the repository-managed App and
record the exact platform and scanner versions used. The release gate must
confirm:

- the App reports 0.24.0 and uses the matching published image without a Local
  App or development-source ambiguity;
- all twenty-four fixed MQTT Discovery components, both bundled card modules,
  all six built-in themes, and the responsive six-pane workspace remain healthy;
- the Controls pane retains complete current System, Department, Site, and
  Channel context plus independent held-state text and Previous, desired-state
  Hold/Release, and Next actions for every scope;
- authenticated Waterfall demand and cleanup, semantic controls, browser audio,
  recording, finalized playback, downloads, ordered-event recovery, and
  persistent recordings retain their established behavior; and
- the repository-managed App remains the only runtime owner of scanner control,
  status polling, waterfall polling, and audio.

The local Favorites editor's credentialed RadioReference preview, planning, and
guarded execution workflow is not exposed through Home Assistant Ingress, MQTT,
or the App. No Home Assistant waterfall card or MQTT waterfall entity is part of
v0.24.0; those remain Milestone 29 work. Published-image acceptance remains
required even though the post-v0.23.0 scoped Controls development run passed.

### v0.23.0 release acceptance gate

After the genuine v0.23.0 tag publishes the amd64, aarch64, and generic
multi-architecture App images, upgrade or install the repository-managed App and
record the exact platform and scanner versions used. The release gate must
confirm:

- the App reports 0.23.0 and uses the matching published image without a Local
  App or development-source ambiguity;
- all twenty-four fixed MQTT Discovery components are present, including Screen
  Kind and the v0.22.0 field and Tone-Out sensors;
- all six built-in themes remain available through the responsive six-pane
  workspace, and Auto presentation follows scanning and special scanner modes;
- opening the authenticated Waterfall pane starts explicitly relative,
  uncalibrated data; its display controls remain responsive; and leaving the pane
  releases private daemon demand;
- the waterfall surface reports lifecycle and loss telemetry, recolors with theme
  changes, and recovers after an App restart;
- both bundled card modules, semantic controls, browser audio, recording,
  finalized playback, downloads, ordered-event recovery, and persistent
  recordings remain healthy; and
- the repository-managed App remains the only runtime owner of scanner control,
  status polling, waterfall polling, and audio.

No Home Assistant waterfall card or MQTT waterfall entity is part of v0.23.0.
Managed third-party Home Assistant theme activation remains an explicit host CLI
workflow, and the App must continue installing only its two bundled modules.

### v0.22.0 release acceptance contract

The v0.22.0 tagged repository-managed acceptance contract required the amd64,
aarch64, and generic multi-architecture App images plus exact platform and
scanner-version evidence. It required confirmation that:

- the App reports 0.22.0 and uses the matching published image without a Local
  App or development-source ambiguity;
- all twenty-three fixed MQTT Discovery components are present, including Site,
  Frequency, Modulation, Service Type, Tone-Out Tone A, and Tone-Out Tone B;
- both bundled JavaScript modules install at their established `/local/sds200/`
  URLs and the compact and responsive cards load through their graphical editors;
- the five responsive-card layouts, three palettes, Card fit, and viewport fit
  remain available, with the selected viewport layout fully visible without
  internal scrolling;
- System, Department, Site, and Channel Hold, Previous Channel, Next Channel,
  Reconnect Scanner, Ingress state, browser audio, recording, finalized playback,
  and downloads remain healthy;
- recordings and card resources persist across an App restart or upgrade; and
- the App remains the sole daemon, scanner-control, PSI, and RTSP/RTP owner.

Managed third-party Home Assistant theme activation remains an explicit host CLI
workflow. The App must continue installing only its two bundled modules and must
not scan or activate the managed XDG theme root automatically.

### v0.20.2 release acceptance

After the v0.20.2 tag publishes the amd64, aarch64, and generic
multi-architecture App images, validate the repository-managed App rather than a
previous Local App installation:

- confirm the App reports v0.20.2 and loads the matching documentation;
- confirm the 20.12.1 Configuration-page names and descriptions render for
  `scanner_host`, `mqtt_topic_prefix`, and `recording_directory`;
- confirm the recording-directory description identifies `/media` as its root
  and the default resolves to `/media/sdsctl/recordings`;
- confirm `/local/sds200/sds200-card.js` is installed and can be registered as a
  JavaScript Module;
- confirm **SDS200 Scanner** appears in the card picker, its graphical editor
  works, and the read-only card renders the selected Discovery state entities;
- confirm the SDS200 MQTT device exposes twenty-three total components;
- confirm Site, Frequency, Modulation, Service Type, and Tone-Out Tone A and
  Tone B become unavailable when the current radio state omits them and recover
  on the next applicable state;
- exercise System, Department, Site, and Channel Hold in both meaningful
  desired-state directions and confirm authoritative Home Assistant state;
- exercise Previous Channel and Next Channel while a valid current TGID or
  conventional-frequency selection is available;
- exercise Reconnect Scanner and confirm bounded scanner recovery;
- confirm the App still does not subscribe to the generic
  `<mqtt_topic_prefix>/commands` request-envelope input;
- confirm Ingress scanner state, live browser audio, recording, finalized WAV
  playback, and App restart remain healthy;
- confirm repository-managed recordings persist across App restart or upgrade;
- confirm no second scanner, PSI, RTSP/RTP, or control owner appears; and
- record the Home Assistant OS/Supervisor version and SDS200 firmware used for
  the acceptance evidence.

### Milestone 26.7 development acceptance

Milestone 26.7 development acceptance completed on August 23, 2026, using the
merged `bb2e1af` source archive as the isolated Local App. The test host ran
amd64 Home Assistant OS 18.2, Core 2026.8.3, Supervisor 2026.07.5, and Docker
29.6.2 with a physical SDS200 running firmware 1.26.01. The repository-managed
App remained stopped so the source and runtime boundary stayed unambiguous.

The acceptance run confirmed:

- the Local App built, installed, and started at version 0.21.0 with the existing
  scanner, MQTT-prefix, and media-recording options;
- `/local/sds200/sds200-card.js` remained byte-identical to the merged source,
  while `/local/sds200/sds200-display-card.js` installed and registered as a
  separate JavaScript Module;
- the physical SDS200 device exposed all twenty-one expected components and the
  display card followed live scanner, radio, audio, recording, and daemon state;
- the graphical editor rendered all five layouts, all three palettes, and both
  Card and Viewport fit modes without an invalid-card placeholder;
- the saved Detail/Color/Viewport card remained fully visible without internal
  scrolling at 390x844 phone, 800x480 landscape, and 1920x1080 full-screen
  reference sizes;
- Ingress and ordered scanner updates recovered after a Local App restart; and
- all six pre-existing finalized recordings remained available after restart.

This development run does not replace the tagged repository-managed App test in
the release checklist. Repeat that gate against the published release images
before release completion.

### Milestone 26.9 Tone-Out development acceptance

Milestone 26.9 development acceptance completed on August 24, 2026, using the
Local App built from commit `63f5e5b`. The test host ran amd64 Home Assistant OS
18.2, Core 2026.8.3, Supervisor 2026.07.5, and Docker 29.6.2 with a physical
SDS200 running firmware 1.26.01. The repository-managed App remained stopped,
and the Local App remained the only daemon, scanner-control, PSI, and RTSP/RTP
owner.

The acceptance run confirmed:

- the fixed Tone-Out Tone A and Tone B Discovery entities were available while
  applicable, and optional Site and Service Type stayed correctly unavailable
  when omitted by the Tone-Out radio state;
- a programmed zero-tone entry reported raw entity values `0.0Hz` and `0.0Hz`,
  while both Tone-Out display cards rendered `Detect` for each value;
- programmed nonzero entries preserved and rendered exact scanner text,
  including `1063.0Hz` / `304.7Hz` before restart and `539.0Hz` / `399.8Hz`
  after restart as the scanner advanced through its Tone-Out entries;
- the original compact **SDS200 Scanner** card rendered the live channel plus
  Tone A and Tone B rows through its normal graphical/YAML configuration
  contract;
- the Local App restarted cleanly, Home Assistant restored the two entities,
  both display cards resumed live numeric rendering, and Scanner Connection and
  Daemon State returned to `Connected` and `running`; and
- no scanner programming was changed and the temporary compact-card preview was
  discarded after verification.

This development run validates the physical Milestone 26.9 behavior. It does
not replace the tagged repository-managed App test in the release checklist.

### Milestone 27.1 adaptive screen-profile development acceptance

Milestone 27.1 development acceptance completed on August 25, 2026, using an
isolated Local App built from commit `0fe2e5f`. The test host ran amd64 Home
Assistant OS 18.2, Core 2026.8.3, Supervisor 2026.07.5, Frontend 20260729.7,
and Docker 29.6.2 with a physical SDS200 running firmware 1.26.01. The published
repository App and the older Local App remained stopped, so the acceptance App
was the only daemon, scanner-control, PSI, and RTSP/RTP owner.

The acceptance run confirmed:

- the isolated App built, installed, configured, and started at version 0.22.0,
  and its deployed daemon, dashboard, and display-card files matched the branch
  source digests;
- Home Assistant exposed all twenty-four expected entities, including the fixed
  Screen Kind sensor, which reported the live `scanning`, `search`,
  `close_call`, `weather`, and `tone_out` values;
- the Display card graphical editor exposed Auto plus the Simple and Detail
  scanning fallback, while an unsaved live Auto preview selected Detail for
  scanning, Search / Close Call for both corresponding scanner modes, Weather,
  and Tone-Out without modifying the verification dashboard;
- the web dashboard selected **Now scanning**, **Quick Search**, **Close Call**,
  **Weather**, and **Tone-Out** headings and mode-priority groups while retaining
  the complete shared radio detail;
- configured Tone-Out entries rendered their exact A and B values while a
  `0.0Hz` / `0.0Hz` entry rendered `Detect` / `Detect` in the display card;
- live browser audio received 118 packets with zero queue, overflow, and RTP
  loss, and a short recording finalized as a 39.4 KiB WAV that remained in the
  eight-recording inventory after App restart;
- the App restart restored scanner connection, ordered PSI updates, MQTT state,
  Ingress, audio ownership, and recording inventory; and
- the repository App returned to normal service after the bounded run. The
  isolated acceptance App remains installed but stopped for rollback and was
  not uninstalled or deleted.

This development run validates the physical Milestone 27.1 behavior. It does
not replace a later tagged repository-managed release acceptance.

### Milestone 27.2 waterfall qualification and ownership restoration

Milestone 27.2 physical qualification completed on August 26, 2026, using a
direct isolated branch daemon on the development host against the LAN-connected
SDS200 running firmware 1.26.01. The Home Assistant host ran amd64 Home Assistant
OS 18.2, Core 2026.8.3, Supervisor 2026.07.5, Frontend 20260729.7, and Docker
29.6.2.

The repository-managed App was deliberately stopped before the direct daemon
claimed the scanner, and both installed Local Apps remained stopped. This
preserved one daemon, scanner-control, PSI, and RTSP/RTP owner throughout the
bounded protocol work. The branch daemon validated recurring 240-value GWF
delivery, overlapping local consumers, scanner reconnect, daemon restart,
reverse-order cleanup, and private-socket removal. The scanner was then returned
manually to normal scanning and every temporary host daemon was stopped.

The repository-managed App at version 0.22.0 was restarted after the ownership
guard was clear. Home Assistant reported it running; authenticated Ingress showed
the SDS200 connected on firmware 1.26.01 with the daemon, PSI, audio, scanner
state, controls, recordings, and recent inventory available; and the existing
verification dashboard showed live MQTT entity values with Scanner online,
Audio on, and Daemon running.

This run physically qualifies the branch protocol implementation on the direct
host path and validates safe Home Assistant ownership restoration. The branch
code was not staged or deployed into Home Assistant OS, so this evidence does
not claim that the new waterfall socket or polling code ran inside the 0.22.0
App image. Home Assistant argv parity remains host-tested, and Milestone 27.4
must perform its own branch-image Ingress acceptance before closure.

### Milestone 27.3 responsive web-workspace development acceptance

Milestone 27.3 physical development acceptance completed on August 26–27,
2026, using isolated source-built Local Apps at version 0.22.0. The primary
workspace App came from exact merged commit
`db2e6c0a8ce748b4e84f0dc231c7cbfbdb8f27e5`; the ordered-event repair was then
built from exact closure commit
`dca445e73c8c227c2c35c00ac763f0108c7c8586`. These were development builds, not
the published v0.22.0 repository image. The amd64 host ran Home Assistant OS
18.2, Core 2026.8.3, Supervisor 2026.07.5, Frontend 20260729.7, and Docker
29.6.2 against an SDS200 running firmware 1.26.01. Only the selected acceptance
App ran while physical tests were active, preserving one daemon,
scanner-control, PSI, and RTSP/RTP owner.

The acceptance run confirmed:

- System, LCARS, Matrix-inspired, First Responder, Amateur Radio, and
  Pip-Boy-inspired appeared in deterministic order over the shared Scanner,
  Controls, Audio, Recordings, and Diagnostics panes. System and
  Pip-Boy-inspired were visually inspected through live Ingress; theme, pane,
  and Detail fallback selection survived a complete reload. The deterministic
  Chrome audit, rather than the physical run, covers every one of the 120
  theme-by-viewport-by-pane reference cases;
- Simple and Detail both worked as the scanning fallback. Auto mapped Quick
  Search to normalized `search` and RF, Close Call to `close_call` and RF, raw
  `wx_alert` to normalized `weather` and Special, and Tone-Out to Special. The
  explicit Hierarchy, RF, Identity, and Special views made all 35 field labels
  reachable while applicable live values updated;
- configured nonzero Tone-Out values updated live as the scanner advanced
  between entries. A separate zero-tone entry rendered `Detect` / `Detect`,
  preserving the distinction between configured frequencies and scanner
  tone-identification mode;
- starting prior-residue System, Department, and Site holds were authoritatively
  released. Channel Hold was set on one valid selection, Next moved away,
  Previous returned to the exact selection, and Channel Hold was released.
  Reconnect completed and the final authoritative state had System, Department,
  Site, and Channel holds Off. One request reached the stable
  `control_unavailable` boundary while the scanner selection changed; later
  control and reconnect attempts succeeded;
- browser audio Play delivered advancing packets, Stop released the browser
  client, and daemon-owned audio remained the sole scanner RTSP/RTP session.
  Queue-loss telemetry stayed at zero while limited physical RTP gap telemetry
  remained visible rather than being hidden;
- daemon recording finalized a 1,972,524-byte WAV (1.9 MiB in the UI). It became
  newest in a nine-file, three-page inventory, played and paused through the
  saved-WAV control, and downloaded byte-identical to Home Assistant media
  storage;
- the first App restart repopulated authoritative state through status polling,
  but its EventSource encountered a terminal Ingress failure and ordered events
  resumed only after a full reload. The closure repair replaced native retry
  ownership with one tracked two-second recreation timer. A deliberate stopped-
  App interval longer than ten seconds then forced repeated unavailable-backend
  attempts; after restart, the same untouched Ingress document recovered live
  ordered events and continued applying changing radio state. A second normal
  restart preserved a non-persistent focus marker in that same document and
  recovered without reload. Each shutdown could cancel the one open long-lived
  response at the documented two-second graceful deadline; and
- final cleanup restored the System theme, Auto/Detail scanning presentation,
  normal scanning, all four holds Off, stopped browser audio, idle recording,
  and the repository-managed App as sole owner. Both exact Local Apps remain
  installed but stopped, and the persistent nine-recording inventory remains
  available through the repository App.

This source-built development run validates the physical Milestone 27.3 branch
and closure-repair behavior. It does not establish that the published v0.22.0
repository image contains the unreleased workspace, and it does not replace a
later tagged repository-managed release acceptance.

### Milestone 27.4 authenticated waterfall development acceptance

Milestone 27.4 physical development acceptance completed on August 28, 2026,
using an isolated source-built Local App from exact closure commit
`223303b2bec9a42b48641d90d4f39bc962bcdc0b`. This was a development build at
version 0.22.0, not a published v0.23.0 image. The amd64 host ran Home Assistant
OS 18.2, Core 2026.8.3, Supervisor 2026.07.5, Frontend 20260729.7, and Docker
29.6.2 against an SDS200 running firmware 1.26.01. Only the selected acceptance
App ran during the bounded test, preserving one daemon, scanner-control, PSI,
waterfall-polling, and RTSP/RTP owner.

The acceptance run confirmed:

- the App passed its private `waterfall.sock` path explicitly to the Ingress web
  child, and opening the authenticated Waterfall pane created daemon demand
  without exposing a scanner transport or local socket path to the browser;
- the Ingress route used same-origin event-stream framing that remained
  consumable through the Home Assistant proxy, while the direct route retained
  its bounded newline-delimited compatibility;
- real scanner GWF frames contained exactly 240 hexadecimal source strings and
  the renderer validated and decoded that contract without interpreting the
  values as decimal or publishing raw physical captures;
- the spectrum, rolling history, raw-value line, valid GST frequency context,
  frame rate and age, ordered sequence, queue loss, overflows, poll failures,
  and session transitions updated live while remaining explicitly relative and
  uncalibrated;
- pause/resume froze only display updates, clear-history reset the bounded Canvas
  history, full-screen remained usable, and theme changes recolored the existing
  spectrum and history without restarting the private daemon subscription;
- the Waterfall pane remained fully visible in the tested Ingress viewport,
  leaving and reopening it released and recreated demand, and reconnect and App
  restart restored live rendering through the authenticated path; and
- final cleanup returned the scanner to normal operation, stopped the isolated
  development App, and restored the repository-managed App as the sole daemon,
  scanner-control, PSI, and RTSP/RTP audio owner.

No scanner identifiers, programmed frequencies, raw waterfall captures, audio,
credentials, or private network details are retained in the repository. This
source-built run validates the Milestone 27.4 branch boundary; the later
published v0.23.0 image still requires the separate repository-managed release
acceptance gate above.

### Milestone 29.1 responsive waterfall-card development acceptance

Milestone 29.1 physical development acceptance completed on August 29, 2026,
using an isolated source-built Local App at version 0.24.0 from exact corrected
commit `6f18adb3b168dfef16358200787f2c33013a7587`. This was a development
build, not a newly published repository image. The amd64 host ran Home
Assistant OS 18.2, Core 2026.8.3, Supervisor 2026.07.5, Frontend 20260729.7,
and Docker 29.7.2 against an SDS200 running firmware 1.26.01. Only the selected
acceptance App ran while the physical waterfall tests were active, preserving
one daemon, scanner-control, PSI, waterfall-polling, and RTSP/RTP owner.

The first live card run identified a real Ingress transport defect: requesting
newline-delimited JSON caused Home Assistant's proxy to buffer many frames and
then deliver them as a burst. The corrected card requests the already-supported
same-origin `text/event-stream` representation, parses its bounded `id:` and
`data:` framing, and retains newline-delimited decoding compatibility for the
direct route. Its deployed module matched the corrected repository asset at
SHA-256
`1401fff2bd67bf4583b866d0eae296a3f0e873425fc138baac32675f7cd29fc2`.
Direct unauthenticated App access returned HTTP 403.

The corrected acceptance run confirmed:

- two simultaneously visible cards consumed one shared daemon-side demand while
  advancing independently at approximately three frames per second. Each frame
  contained the expected 240 relative bins, current frequency context, bounded
  age and cadence telemetry, and zero client or daemon queue loss;
- a standard, theme-following card and a compact cyan card rendered side by
  side. Removing one card expanded the remaining card into the available width,
  exercising independent density, palette, history, and responsive-width
  behavior on physical Home Assistant OS. The deterministic Chrome matrix
  remains the coverage source for every desktop, wall-display, and phone size;
- pausing one card froze only its presentation while its sequence and current
  frame age continued advancing. Resume restored live painting, and Clear
  History rebuilt only that card's bounded history without altering the second
  card;
- restarting the Local App moved both cards through an authenticated waiting
  state and back to fresh ordered frames without a page reload or reconnect
  storm. Removing the second card left the first healthy; navigating away from
  the final card released its lease, after which no further scanner-side
  waterfall polling appeared;
- returning the scanner to normal scanning restored live System, Department,
  Site, and Channel state as applicable, with scanner controls ready. The
  existing Home Assistant connection entity and bundled display cards remained
  online and updating through MQTT Discovery, with daemon and audio ownership
  on and recording capture idle; and
- the persistent ten-recording WAV and metadata inventory remained present.
  The published v0.24.0 App then restarted as the sole scanner owner with its
  authenticated dashboard, MQTT state, existing cards, media storage, and
  normal scanner state healthy.

Final cleanup stopped the Local App, disabled its Ingress panel, restored the
packaged waterfall resource URL, removed the
temporary validation view, and left the published App running as the sole
owner. No scanner identifiers, programmed frequencies, raw waterfall frames,
audio, credentials, ingress identifiers, or private network details are
retained in the repository.
