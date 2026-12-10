# Web Dashboard

> [!IMPORTANT]
> The repository's
> [web dashboard guide](https://github.com/stevenboyd78/sdsctl/blob/main/docs/web-dashboard.md)
> is the authoritative reference for configuration, security boundaries, and
> exact behavior. This page is a visual task-oriented introduction.

The daemon-backed dashboard provides Scanner, Controls, Waterfall, Audio,
Recordings, and Diagnostics panes in one responsive browser workspace. It remains a client of
the existing daemon and does not open a second scanner-control or RTSP/RTP audio
connection.

To compare dashboard styles, [browse the theme gallery](#theme-gallery).

## Open the dashboard

For local standalone use, install the web extra, start the daemon, and start the
loopback web service in another terminal:

```bash
python -m pip install "sds200[web]"
sdsctl --log-level INFO --host SCANNER_IP daemon
sdsctl web
```

Open `http://127.0.0.1:8000/` on the same host. Home Assistant OS users normally
open the same workspace through authenticated Home Assistant Ingress. An
explicit private-LAN mode is also available; review the canonical guide before
enabling it.

## Use the workspace

Select a pane with a pointer or move through the tablist with Left Arrow, Right
Arrow, Home, and End. The browser remembers the selected pane. In the Scanner
pane, **Auto** follows Search/Close Call, Weather, and Tone-Out screens;
**Hierarchy**, **RF**, **Identity**, and **Special** provide explicit inspection,
and Simple or Detail controls the normal-scanning fallback.

The Controls pane places the current System, Department, Site, or Channel
directly above its Hold or Release action. Each action row also reports
**Held**, **Not held**, or **Unavailable**, with Previous and Next navigation
available for that same System, Department, Site, or Channel.

## Theme gallery

Select a theme to open its preview page. The core themes cover Full HD,
desktop, compact landscape, and portrait phone. The Cinematic collection
shows Full HD previews.

### Core themes

- <a name="system"></a>[System](Web-Dashboard-Theme-System)
- <a name="lcars"></a>[LCARS](Web-Dashboard-Theme-LCARS)
- <a name="matrix-inspired"></a>[Matrix-inspired](Web-Dashboard-Theme-Matrix)
- <a name="first-responder"></a>[First Responder](Web-Dashboard-Theme-First-Responder)
- <a name="amateur-radio"></a>[Amateur Radio](Web-Dashboard-Theme-Amateur-Radio)
- <a name="pip-boy-inspired"></a>[Pip-Boy-inspired](Web-Dashboard-Theme-Pip-Boy-Inspired)

### Cinematic collection

- <a name="mission-control"></a>[Mission Control](Web-Dashboard-Theme-Mission-Control)
- <a name="cyberpunk-night"></a>[Cyberpunk Night](Web-Dashboard-Theme-Cyberpunk-Night)
- <a name="synthwave-outrun"></a>[Synthwave Outrun](Web-Dashboard-Theme-Synthwave)
- <a name="cold-war-radar"></a>[Cold War Radar](Web-Dashboard-Theme-Cold-War-Radar)
- <a name="dieselpunk-command"></a>[Dieselpunk Command](Web-Dashboard-Theme-Dieselpunk-Command)
- <a name="steampunk-telegraph"></a>[Steampunk Telegraph](Web-Dashboard-Theme-Steampunk-Telegraph)
- <a name="retro-arcade"></a>[Retro Arcade](Web-Dashboard-Theme-Retro-Arcade)
- <a name="y2k-media-center"></a>[Y2K Media Center](Web-Dashboard-Theme-Y2K-Media)
- <a name="mecha-operations"></a>[Mecha Operations](Web-Dashboard-Theme-Mecha-Operations)
- <a name="comic-book"></a>[Comic Book](Web-Dashboard-Theme-Comic-Book)
- <a name="wizarding-archive"></a>[Wizarding Archive](Web-Dashboard-Theme-Wizarding-Archive)
- <a name="gothic-cathedral"></a>[Gothic Cathedral](Web-Dashboard-Theme-Gothic-Cathedral)
- <a name="fantasy-cartographer"></a>[Fantasy Cartographer](Web-Dashboard-Theme-Fantasy-Cartographer)
- <a name="desert-empire"></a>[Desert Empire](Web-Dashboard-Theme-Desert-Empire)
- <a name="carrier-air-wing"></a>[Carrier Air Wing](Web-Dashboard-Theme-Carrier-Air-Wing)
- <a name="motorsport-pit-wall"></a>[Motorsport Pit Wall](Web-Dashboard-Theme-Motorsport-Pit-Wall)
- <a name="noir-detective"></a>[Noir Detective](Web-Dashboard-Theme-Noir-Detective)
- <a name="art-deco-radio"></a>[Art Deco Radio](Web-Dashboard-Theme-Art-Deco-Radio)
- <a name="solarpunk-communications"></a>[Solarpunk Communications](Web-Dashboard-Theme-Solarpunk)
- <a name="national-parks-ranger"></a>[National Parks Ranger](Web-Dashboard-Theme-National-Parks)
- <a name="galactic-operations"></a>[Galactic Operations](Web-Dashboard-Theme-Galactic-Operations)
- <a name="tactical-field"></a>[Tactical Field](Web-Dashboard-Theme-Tactical-Field)

## Choose a theme

Theme choice is browser-local presentation state. It does not change daemon or
scanner state. All 28 built-in choices share the same panes, controls, fields,
keyboard behavior, and security boundary.

Open **Menu > Appearance > Rotation** to rotate a selected set of themes on an
unattended display. Rotation is off by default and requires at least two
selected themes. Choose a 5-1440 minute interval and either sequential or
shuffled order; shuffled rotation does not repeat the current theme
immediately. The policy is stored only in the current browser profile.

A scheduled change does not reload the dashboard, move focus, contact the
scanner, or replace the saved manual theme. Manual theme changes become the new
restoration choice, and turning rotation off restores that choice. Rotation
pauses while its settings are open or the page is hidden, and operator input
restarts the interval. Theme rotation can vary screen color, but it does not
guarantee burn-in prevention because much of the dashboard geometry remains
static; retain any display-provided pixel shift, dimming, sleep, or power
schedule.

**Menu > Appearance > Live effects** controls scanner-driven theme reactions.
Full is the default, Subtle reduces the response, and Off freezes those effects
without changing ordinary dashboard data. The browser-local preference honors
reduced-motion and forced-colors settings and pauses while the page is hidden.
Effects reuse the radio state already delivered to the dashboard; they do not
add scanner polling. Fifteen built-in themes currently react in distinct ways:
Mission Control meters, First Responder beacon, Amateur Radio and Art Deco
Radio instruments, Pip-Boy phosphor, LCARS rails, Matrix data rain, Cold War
Radar sweep, Motorsport timing rails, Cyberpunk equalizer, Synthwave horizon,
Galactic bridge, Carrier Air Wing instruments, Tactical Field map, and
Wizarding Archive instrumentation.

Every theme is audited at 1920x1080 Full HD, 1366x768 desktop, 800x480 compact
landscape/Raspberry Pi display, and 390x844 portrait phone at DPR2. The visual
gallery retains all four references for the established themes and one
authoritative Full-HD Scanner reference for each Cinematic theme. At normal
zoom the workspace fits every audited reference size. Compact LCARS panes can
scroll internally to keep fields and controls reachable without shrinking
them. When text enlargement or browser zoom needs more room, content
reachability takes priority and conventional scrolling returns.

The captures show theme-default typography, using locally bundled fonts where
available; no internet font service is required. Appearance controls are centered
above the workspace and wrap onto a centered row at narrower sizes. See the
[typography guide](https://github.com/stevenboyd78/sdsctl/blob/main/docs/theme-typography.md)
for the available pairings and readable/system-font alternatives.

At phone width, one compact brand row sits above a shared connection-status and
theme-selector row. The supporting subtitle and visible `Theme` label are
omitted from that narrow presentation while the selector retains its accessible
name, leaving more height for the active workspace without abbreviating theme
names.

## Cinematic layouts

These 22 original project-owned themes evoke broad genres and operational
settings without using franchise names, logos, characters, screenshots,
proprietary typefaces, copied interface geometry, or remote resources. Each
Full HD reference uses the same fictional held-channel scanner fixture. Six are
independent panoramic environments; the other 16 are distinct colorway
treatments intended for compact and general-purpose displays.

Carrier Air Wing, Tactical Field, Wizarding Archive, Galactic Operations,
Mission Control, and Cyberpunk Night are the headline panoramic environments,
not re-themed instances of one template. They use distinct flight-deck,
map-console, illuminated archive, bridge-command, annunciator-switchbank, and
asymmetric neon architectures, with their own materials, instruments, motion,
and held-state reactions. A panorama activates only at a CSS viewport of at
least 1280x720 and an aspect ratio of at least 3:2. If any condition is false,
the theme returns to its compact colorway and the shared horizontal navigation.
Reduced-motion mode keeps the full static scene and all state indications.

Across every theme, the Scanner hierarchy remains one stable two-by-two live
matrix: System and Department on the first row, then Channel and Site on the
second. Decorative panoramic reactions supplement those semantic fields; they
never replace the visible held-field state.

## Waterfall references

The Waterfall pane uses the daemon-owned private waterfall service only while a
visible authenticated browser consumer exists. Its spectrum and rolling history
are relative and uncalibrated; they do not claim dB, RF-power, or documented FFT
magnitude semantics.

- <a name="system-waterfall-at-1920x1080"></a>[System Waterfall at 1920×1080](Web-Dashboard-Theme-System#waterfall)
- <a name="pip-boy-inspired-waterfall-at-800x480"></a>[Pip-Boy-inspired Waterfall at 800×480](Web-Dashboard-Theme-Pip-Boy-Inspired#waterfall)

## Security boundary

- Standalone operation remains loopback-only unless private-LAN mode is
  explicitly configured.
- Home Assistant App access normally uses authenticated Ingress.
- Browser clients consume daemon fanout and do not become independent scanner or
  RTSP/RTP owners.
- Theme packages are presentation-only and cannot add scanner controls or remote
  resources.

See the canonical
[web dashboard guide](https://github.com/stevenboyd78/sdsctl/blob/main/docs/web-dashboard.md)
for authentication, TLS, Ingress, audio, recording, managed-theme, and recovery
details.
