# Changelog

## Unreleased

- Discover **PSI Activity**, a read-only diagnostic binary sensor disabled by
  default. It uses the existing MQTT scanner-info state.
- Discover **Close Call Screen (Last Reported)**, a read-only diagnostic
  disabled by default.
- Discover **Scanner Volume (Last Reported)**, a read-only diagnostic
  disabled by default.
- Discover **Scanner Mute (Last Reported)**, a read-only diagnostic
  disabled by default.
- Discover **Configured Audio Outputs**, a read-only count of committed daemon
  destinations, disabled by default.
- Discover a read-only last-reported Weather mode diagnostic, disabled by
  default. Enable it from the SDS200 device's entity list.

## 0.34.0

- Package the universal Menu layout, deterministic Matrix rain, meaningful
  Weather/Tone-Out/Search/Close Call identity, and optional display-only
  automatic Waterfall following in the matching Ingress dashboard and Display
  card.
- Package selectable browser-local theme rotation, theme-specific live scanner
  effects, and the rebuilt Synthwave panorama in Ingress without adding App
  options, scanner polling, or another scanner owner.
- Consolidate browser audio source/packet/loss telemetry into a distinct Live
  audio Diagnostics card and remove the redundant Audio workspace tab.
  Native-LAN `--lan-display-audio` playback is a separately authenticated
  server opt-in and is deliberately not a Home Assistant App option.
- Keep automatic kiosk audio, portable display-service manifests, and native
  kiosk profile preferences outside the App runtime and its option schema.
- Preserve the exact v0.31.0-v0.33.0 nine-field option/schema contract, App
  slug/image identity, MQTT identities, credentials, ports, recordings,
  ordinary Ingress, disabled advanced services, and independently versioned
  Core integration artifacts.
- Include bounded recording-arm and CI/browser-audit reliability fixes without
  expanding scanner ownership, control, recording, or publication authority.
- Show Weather and Tone-Out numbered channel identity and use active frequency
  for unnamed Search and Close Call activity in the packaged dashboard and
  Home Assistant Display card.

## 0.33.0

- Package the expanded Full-HD dashboard shell, 22 Cinematic choices, six
  bespoke panoramas, 2×2 scanner hierarchy, held-field treatments, and
  stateful scanner-health instrument in the matching Ingress dashboard.
- Add the responsive Display & session drawer over the existing theme,
  palette, typography, session-status, logout, and display-only navigation
  controls. It reorganizes existing browser behavior and does not grant a role
  or replace manual login.
- Preserve compact/mobile fallbacks, reduced-motion and forced-colors behavior,
  repository-local scene assets, and the safe network-inert source preview.
- Preserve the exact v0.31.0/v0.32.0 nine-field option/schema contract, App
  slug/image identity, MQTT identities, credentials, ports, recordings,
  ordinary Ingress, disabled advanced services, and independently versioned
  Core integration artifacts.

## 0.32.0

- Package the corrected Mimic-SDS alert rails, inactive treatment and
  signal-qualified Modulation presentation in the matching App/card bundle.
- Include the bounded audio, Waterfall and PSI lifecycle reliability fixes while
  retaining one daemon-owned scanner, recording and RTP service set.
- Preserve the v0.31.0 nine-field option/schema contract exactly. Operator kiosk
  selection is a separate native-dashboard client role; it is not an App option,
  does not enable automatic sign-in and does not expose a new listener.
- Preserve the App slug/image identity, MQTT identities, credentials, ports,
  recordings, ordinary Ingress, disabled advanced services and independently
  versioned Core integration artifacts.

## 0.31.0

- Add the optional Mimic-SDS display-profile deployment and authenticated
  Ingress administrator workflow. The configured source, durable accepted
  source/revision, source-copy state and acquisition/acceptance/inspection
  times remain separate and survive an App restart.
- Install the Mimic-SDS card with the existing aggregate resource. It is an
  additional read-only presentation driven by the accepted profile and current
  daemon frames; it does not create another scanner owner or MQTT control path.
- Add `scanner_display_config`, empty by default, and the separate
  `qualified_sds200_menu_control_enabled` switch, false by default. The latter
  exposes only the physically qualified SDS200 Version 1.26.01 one-press Menu
  boundary after fresh Trunk Scan rechecks; it enables no other key, sequence,
  held gesture or retry.
- Preserve the App slug/image identity, scanner and recording ownership, MQTT
  identities, credentials, ports, recordings, ordinary Ingress, disabled
  advanced services and independently versioned Core integration artifacts.

## 0.30.0

- Show connected-client ages in Diagnostics as hours/minutes/seconds and elapsed
  days instead of a raw seconds count; retain the oldest-current-connection meaning.
- Correct the LCARS scanner metadata decoration so it cannot cover field text.
- Keep header text and controls clear of LCARS decorations and separate the
  First Responder and Amateur Radio overview labels from their header dividers.
- Keep remote TUI clients live while another interface starts or stops a
  recording, without exposing private recording events or hiding real event loss.
- Include the opt-in experimental managed-browser implementation and its scoped
  continuation/sign-out fixes. The repository App keeps the existing seven-field
  option schema and disabled-by-default advanced access; it does not expose
  experimental enrollment options or enable automatic browser sign-in.
- Retain scanner ownership, MQTT identities, persistent recordings, ordinary
  Ingress/manual dashboard login, remote TUI credentials, port defaults and the
  independently versioned cards and Core integration.
- The client-side local date/time improvement requires upgrading each TUI
  client. It does not report a remote daemon application version or socket uptime.

## 0.29.5

- Track the focused sdsctl managed-TUI outage-screen patch. Update remote Pi
  clients to 0.29.5 to use the waiting screen; an existing 0.29.4 App daemon is
  compatible and does not require upgrading for this client-side improvement.
- Preserve the published 0.29.4 App option schema and defaults, credentials,
  ports, recordings, cards and Core integration. Later experimental browser
  enrollment changes from `main` are not part of this patch.

## 0.29.4

- Track the sdsctl patch that repairs DNS, IPv4, and IPv6 certificate tests
  across OpenSSL versions after the partial v0.29.3 publication.
- Repair interruption recovery in the experimental browser-enrollment code and
  require an explicit TLS minimum in its test fixture. Production launchers do
  not enable that experimental path; existing credentials, configuration,
  recordings and advanced-access defaults remain compatible.

## 0.29.3

- Add a separate native display-only password and read-only kiosk workflow;
  sign-in remains manual after session expiry or a web-service restart.
- Support exact split-DNS names as advanced TLS identities without enabling
  listeners, changing port mappings or replacing private destination checks.
- Include experimental browser-enrollment foundations, not an installable
  unattended-login feature. Existing production TUI profiles are unchanged.
- Publication was partial: App/container images were published, but the Python
  package publication failed. Prefer the fully published recovery version.

## 0.29.2

- Track the sdsctl TUI header patch: the top header identifies the application
  and its version, while Scanner retains model and firmware. Short terminals
  retain a compact Scanner summary without scrolling the 100-by-30 dashboard.
- Preserve daemon, Ingress, audio, credentials, MQTT identities, recordings,
  independently versioned cards and Core integration, and advanced-access
  defaults. Existing 0.29.0 App daemons remain compatible with 0.29.2 TUI
  clients; upgrading the App is not required for this client-side improvement.

## 0.29.1

- Track the sdsctl v0.29.1 TUI layout patch: wide remote displays place Live
  PSI directly beneath Scanner State, show full-width Logs, and allow Keyboard
  Reference and Logs to remain open independently.
- Preserve the v0.29.0 daemon, Ingress, credentials, MQTT identities, recordings,
  independently versioned cards and Core integration, and advanced-access
  defaults. Existing 0.29.0 daemons remain compatible with 0.29.1 TUI clients;
  an App upgrade is not required to obtain the client-side layout improvement.

## 0.29.0

- Show connected remote-daemon clients in Ingress Diagnostics, with client IDs,
  access scopes, service counts, and connection ages; exclude secrets and keep
  the inventory inaccessible to remote clients and native-dashboard visitors.
- Detect silent remote TCP failures using per-connection keepalive and supported
  user timeouts without requiring activity from a healthy quiet scanner.
- Track the sdsctl v0.29.0 release while preserving the App name, slug, image
  identity, MQTT identities, scanner ownership, persistent recordings, custom-
  integration 0.1.5 artifact, and installed first-party custom elements.
- Include the transport-aware compact TUI, proactive serial PSI renewal, and
  managed Raspberry Pi display commands used by separately authenticated
  private-LAN clients without changing the App's ordinary Ingress workflow.
- Keep the authenticated daemon-client and native HTTPS dashboard options and
  TCP mappings disabled by default. An ordinary upgrade continues to expose no
  advanced TCP service and preserves scanner RTP UDP port 50000.

## 0.28.1

- Allow an ordinary browser to submit the native HTTPS dashboard's own login
  form with the exact same-origin value required by its CSRF protection.
- Preserve the v0.28.0 advanced-access feature boundary, disabled defaults,
  independently scoped clients, private-LAN restriction, and separately
  authenticated non-Ingress dashboard.

## 0.28.0

- Track the sdsctl v0.28.0 release while preserving the App name, slug, image
  identity, MQTT identities, scanner ownership, persistent recordings, custom-
  integration 0.1.5 artifact, and installed first-party custom elements.
- Keep both advanced TCP mappings disabled with `null` defaults. An upgrade
  alone continues to expose only authenticated Ingress and the existing SDS200
  RTP input; it does not publish the daemon-client or native-dashboard service.
- Add explicit, independently enabled private-LAN mappings for authenticated
  daemon clients on container port 50443 and the password-authenticated native
  HTTPS dashboard on container port 8443. Startup requires matching options,
  valid Supervisor mappings, and the exact assigned private container address
  before either listener is constructed.
- Add an Ingress-only advanced-access workspace for App-owned TLS identity,
  native-dashboard password, and multiple named `observe` or `control` client
  credentials with explicit one-time reveal, download, granular revocation,
  and rotation lifecycles.
- Serve native HTTPS without the Home Assistant tab, bridge-key controls, or
  Core-integration routes while the same App continues to serve authenticated
  Ingress, Raspberry Pi displays, and other scoped remote clients from one
  daemon-owned scanner, audio, event, recording, and Waterfall service set.
- State the Supervisor exposure boundary directly: an enabled mapping is
  published on Home Assistant host interfaces and is supported only on a
  trusted private LAN protected by host firewall rules. Internet exposure,
  router forwarding, wildcard binding, and trusted proxy mode remain
  unsupported.

## 0.27.0

- Track the sdsctl v0.27.0 release while preserving the App name, slug, image
  identity, MQTT identities, scanner ownership, persistent recordings, custom-
  integration 0.1.5 artifact, and installed first-party custom elements.
- Add an explicit elapsed-time alternative to the Waterfall card's compatible
  60-, 120-, and 240-frame history settings. The 15-, 30-, and 60-second modes
  remain capped at 240 frames and retain delivery gaps rather than stretching
  old data into a continuous trace.
- Add an opt-in display-only frequency pointer to the Waterfall spectrum and
  history. Pointer, touch, and keyboard input interpolate only validated live
  span metadata and never send scanner commands or claim calibrated frequency.

## 0.26.1

- Track the sdsctl v0.26.1 installation and documentation release while
  preserving the App name, slug, image identity, MQTT identities, scanner
  ownership, persistent recordings, custom-integration 0.1.5 artifact, and
  installed first-party custom elements.
- Retain the complete v0.26.0 scanner, daemon, web, audio, recording, MQTT,
  Waterfall, and Home Assistant runtime boundary. This patch publishes the
  concise beginner documentation and aggregate Python runtime extra without
  changing App configuration or behavior beyond the synchronized version.

## 0.26.0

- Track the sdsctl v0.26.0 release while preserving the App name, slug, image
  identity, MQTT identities, scanner ownership, persistent recordings, custom-
  integration 0.1.5 artifact, and installed first-party custom elements.
- Keep recurring text-GWF requests on the daemon's phase-stable 250 ms schedule,
  expose bounded round-trip and scheduler telemetry, and refresh typed GST span
  metadata independently without interrupting frames after a failed refresh.
- Follow live scanner span changes in the Waterfall card by applying the
  daemon's current typed GST status carried with bounded GWF records. A missed
  status refresh retains the last valid frequency scale without interrupting
  waterfall delivery.
- Install one digest-qualified `sds200-cards.js` aggregate entry point after the
  three independently packaged first-party card modules. New installations can
  register one resource while existing individual URLs remain compatible; App
  startup does not add, update, or remove Home Assistant resource records.
- Normalize the Waterfall card graphical editor's exact string-serialized 60,
  120, and 240-frame history selections to the existing bounded numeric
  capacities, and accept Home Assistant's host-owned `grid_options`
  section-layout metadata, instead of rejecting valid dashboard selections.
- Retain the qualified text `PWF`/`GWF` Waterfall path after a bounded physical
  SDS200 firmware 1.26.01 LAN research candidate returned `ERR\r` for
  `GW2,1,ON` and established no binary framing or production negotiation
  contract.

## 0.25.0

- Track the sdsctl v0.25.0 release while preserving the App name, slug, image
  identity, MQTT identities, scanner ownership, persistent recordings, and
  installed first-party custom elements.
- Add the 21 System web palettes as per-card graphical-editor choices in the
  compact Scanner, scanner-style Display, and Waterfall cards. Existing Home
  Assistant theme-following and specialized Display/Waterfall presets remain
  compatible, and card palette selection stays presentation-only.
- Keep the live daemon-event status right-aligned and single-line when a
  non-System theme hides the System palette selector instead of leaving the
  message in the selector's narrow center track.
- Add the System web theme's responsive, browser-local palette selector to the
  Ingress dashboard. Follow-device remains the default; the full 21-scheme
  Textual TUI list is available only while System is active and changes
  presentation without exposing App configuration, credentials, or scanner
  control state.
- Add an authenticated Ingress-only Home Assistant workspace for protected HAOS
  installations, where a host Docker CLI is intentionally unavailable. The
  dedicated tab keeps integration lifecycle, Core-restart guidance, and private
  live-audio bridge controls out of read-only Diagnostics and is omitted from
  every non-Ingress dashboard. Compact controls and bounded pane scrolling keep
  the final restart and reauthentication guidance reachable without allowing the
  surrounding dashboard to clip it.
  Exact-digest installation, update, rollback, removal, rollback discard, and
  bridge-key rotation retain their existing atomic and explicit boundaries;
  bridge-key reveal is concealed, `no-store`, and cleared after 60 seconds.
- Package the versioned first-party `sdsctl` Home Assistant custom integration
  and its explicit digest-confirmed install, update, rollback, recoverable
  removal, and permanent rollback-discard commands. Normal App startup never
  writes or activates the integration and never restarts Home Assistant Core.
- Add the private protocol-versioned Core-to-App live-audio service and the
  browsable `media-source://sdsctl/live` item. Home Assistant resolves one
  signed, bounded Core proxy URL with exact `audio/mpeg` type; one-time App
  capabilities and one shared daemon-owned MP3 encoder remain hidden from the
  target, MQTT, entities, diagnostics, and browser storage.
- Install the first-party `/local/sds200/sds200-waterfall-card.js` resource. The
  read-only responsive card uses Home Assistant-authenticated App Ingress to
  render the existing daemon's relative, uncalibrated waterfall stream with
  bounded history, presentation controls, lifecycle telemetry, independent
  per-card demand leases, and deterministic cleanup without another scanner
  connection or high-rate MQTT entities.

## 0.24.0

- Track the sdsctl v0.24.0 release while preserving the App name, slug, image
  identity, MQTT identities, installed card resources, and single-owner
  boundary. The local Favorites editor and its explicit RadioReference workflow
  are not exposed through Home Assistant or MQTT.
- Package the redesigned authenticated Controls pane with complete current
  System, Department, Site, and Channel context, independent held-state text,
  and Previous, desired-state Hold/Release, and Next actions for every scope.
  Existing typed daemon operations, browser audio, recording, Waterfall,
  responsive themes, and both bundled card modules retain their established
  interfaces.

## 0.23.0

- Track the sdsctl v0.23.0 release while preserving the App name, slug, image
  identity, MQTT identities, installed card resources, and single-owner
  boundary.
- Add the authenticated Home Assistant Ingress path for the demand-driven
  Waterfall pane and private daemon waterfall service. The responsive web
  workspace renders exact hexadecimal GWF records as explicitly relative,
  uncalibrated spectrum and history data without adding MQTT waterfall entities,
  scanner tuning, or a Home Assistant waterfall card.
- Package the responsive six-pane web workspace, the original
  Pip-Boy-inspired built-in web theme, ordered-event recovery, and managed-theme
  source-snapshot hardening. Scanner controls, browser audio, recording,
  finalized playback, and downloads retain their established interfaces.
- Add one fixed read-only Screen Kind MQTT Discovery sensor and an opt-in Auto
  SDS200 Display layout. Auto selects Search/Close Call, Weather, or Tone-Out
  presentation from the normalized scanner state and uses a configured Simple
  or Detail fallback for scanning, missing, unavailable, unknown, or future
  values. Existing explicit layouts and the compact card remain unchanged.

## 0.22.0

- Track the sdsctl v0.22.0 release while preserving the compatibility-sensitive
  Home Assistant App name, slug, image identity, MQTT identities, and bundled
  custom elements. Managed third-party Home Assistant modules remain outside
  the App's automatic installation path and require explicit digest-confirmed
  operator activation.

- Package the unchanged compact SDS200 Scanner and SDS200 Display modules under
  separate `themes/home-assistant/<theme-name>/` directories with versioned
  manifests and a validated built-in registry. Installed filenames,
  `/local/sds200/` resource URLs, manual registration, card configuration, and
  rendering remain unchanged.
- Add fixed read-only configured Tone-Out Tone A and Tone B MQTT Discovery
  sensors plus matching optional selectors in both bundled Lovelace cards.
  Numeric zero tones render as `Detect` while preserving raw entity state.
- Add the separately registered `/local/sds200/sds200-display-card.js` resource
  with five scanner-style layouts, three palettes, a viewport-bounded 4:3 mode,
  and a graphical editor compatible with existing fourteen-entity configurations.
- Add fixed read-only Site, Frequency, Modulation, and Service Type MQTT
  Discovery sensors plus matching optional bundled Lovelace card selectors.
  Existing entity identities and controls remain unchanged, and a nullable
  mode-dependent sensor becomes unavailable when its current field is absent.

## 0.21.0

- Track the sdsctl v0.21.0 release while preserving the compatibility-sensitive
  Home Assistant App name, slug, image identity, and Python distribution name
  as `sds200`.
- Repository and documentation links use the canonical
  `stevenboyd78/sdsctl` project identity. The existing Home Assistant MQTT
  Discovery, scanner-control, Ingress, audio, and recording ownership model
  remains unchanged by release preparation.

## 0.20.2

- Home Assistant MQTT Discovery now includes seven bounded scanner-control
  entities alongside the existing ten state/diagnostic entities: System,
  Department, Site, and Channel Hold switches plus Previous Channel, Next
  Channel, and Reconnect Scanner buttons. The App keeps generic daemon MQTT
  commands disabled; dedicated QoS 0 non-retained control topics translate into
  fresh internal typed daemon requests and preserve the daemon as sole scanner
  owner.
- The App now installs a bundled read-only SDS200 Lovelace card under Home
  Assistant `www`, available as `/local/sds200/sds200-card.js`; users register
  the module once through the normal Home Assistant dashboard Resources page,
  then configure the card through Home Assistant's built-in graphical entity
  selectors.
- Configuration fields now have user-facing names and descriptions, including
  explicit guidance that `recording_directory` is relative to Home Assistant
  `/media` and that the default resolves to `/media/sdsctl/recordings`.

## 0.20.1

- Recordings now use writable Home Assistant media storage, defaulting to
  `/media/sdsctl/recordings`, with a configurable media-relative
  `recording_directory`.
- Existing v0.20.0 files under `/data/recordings`, including metadata sidecars
  and nested library paths, migrate safely without overwriting destination
  conflicts.
- The dashboard groups daemon runtime with scanner connection, moves scanner
  reconnect into that panel, separates active capture from recent recordings,
  and gives the finalized library more vertical room.
- The Home Assistant sidebar panel requests the `mdi:radio-tower` icon.

## 0.20.0

- Project-consistent Home Assistant App icon and logo presentation assets.
- Initial Home Assistant App packaging for the existing SDS200 daemon and web
  dashboard.
- Supervisor MQTT service adaptation with ten read-only MQTT Discovery entities.
- Authenticated Ingress dashboard with live scanner state, controls, browser
  audio, recording, and saved-recording playback.
- Persistent recordings under `/data/recordings`.
- Fixed UDP `50000` publication for inbound SDS200 RTP without host networking.
- amd64 and aarch64 image build/publishing workflow.
