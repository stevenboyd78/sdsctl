# sds200

The sds200 Home Assistant App runs the existing single-owner SDS200 daemon and
web dashboard under Home Assistant Supervisor.

For a published release, add
`https://github.com/stevenboyd78/sdsctl` as a third-party repository from
**Settings > Apps > App store > Repositories**, then install **sds200** from that
repository. Local `/addons` staging is intended only for development.

It provides:

- the full scanner dashboard through authenticated Home Assistant Ingress;
- live scanner status and semantic scanner controls;
- browser audio from the daemon-owned SDS200 RTP stream;
- daemon-owned recordings stored in Home Assistant media, defaulting to
  `/media/sdsctl/recordings`;
- automatic use of the Supervisor-provided MQTT service;
- Home Assistant MQTT Discovery with twenty-two default read-only entities,
  including fixed Screen Kind and mode-dependent Site, Channel Number, Frequency,
  Modulation, Service Type, configured Tone-Out Tone A and Tone B, literal
  Talkgroup ID and Unit ID, reported P25 status, and raw battery sensors, plus
  eight disabled-by-default diagnostics: PSI Activity, Weather Mode (Last
  Reported), Close Call Screen (Last Reported), Channel Type (Last Reported),
  Scanner Mute (Last Reported), Scanner Volume (Last Reported), Scanner Squelch
  (Last Reported), and Configured Audio Outputs. It also provides
  seven bounded scanner-control entities: four Hold switches and Previous
  Channel, Next Channel, and Reconnect Scanner buttons; and
- four optional read-only Lovelace presentations: the compact SDS200 Scanner
  card; a responsive 4:3 SDS200 Display card with five explicit layouts, opt-in
  automatic layout selection, and scanner palettes; and an authenticated
  responsive SDS200 Waterfall card with bounded relative spectrum history; plus
  Mimic-SDS, a read-only reconstruction of accepted display-profile layout and
  live PSI data. All four also offer the 21 System web palettes as per-card
  presentation choices; one aggregate resource can register all four while the
  individual resources remain supported for selective and existing installations.

v0.31.0 adds two matching catalog/runtime options. The qualified SDS200 Menu
boundary defaults off, and the administrator-managed display-profile deployment
path defaults empty. Ordinary upgrades preserve current behavior; neither option
creates automatic profile import, Favorites List synchronization or a broader
front-panel control surface.

v0.32.0 retains that exact nine-field catalog/runtime option contract. It adds
no App switch for the privileged browser-kiosk operator role: operator access is
a separate native-dashboard client role with manual login and its own private,
role-bound browser profile. The release also does not expose the additive
Favorites write executor as an App action or authorize a physical scanner write.

v0.33.0 also retains the exact nine-field contract. Its Full-HD dashboard,
Cinematic collection, 2×2 hierarchy, held-field styling, scanner-health
instrument, and responsive Menu drawer are packaged presentation
changes. They do not add automatic login, theme rotation, display-kiosk audio,
a Favorites editor, another listener, or another scanner owner.

v0.34.0 retains the same contract while packaging the universal Menu,
deterministic Matrix rain, selectable theme rotation, theme-specific live
effects, the rebuilt Synthwave panorama, meaningful special-mode identity,
optional display-only automatic Waterfall following, and the three-card
Diagnostics layout. Native-LAN display audio and automatic kiosk audio are
separate authenticated native-dashboard opt-ins and are not App options;
Ingress does not gain native login or playback authority.

The App requires a LAN-connected SDS200 and publishes UDP port `50000` for the
scanner's inbound RTP audio. It does not enable host networking or expose the
daemon's private Unix-domain client sockets.

See the App Documentation tab for configuration, networking, storage, security,
and troubleshooting details.
