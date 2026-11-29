# Milestones and releases

A **milestone** describes development and acceptance work. A **release** is a
version someone can install. Their numbers do not need to match. Use this index
to find the relationship, the [roadmap](../ROADMAP.md) for detailed work and
acceptance history, and the [changelog](../CHANGELOG.md) for versioned changes.
The [release policy and checklist](releasing.md#0-choose-release-scope-and-version)
define version selection and the required publication gates.

## Reading the status

- **Planned/deferred:** work or acceptance remains; no release is promised.
- **Merged, unreleased:** source is integrated, but is not yet a published change.
- **Targeted for vX.Y.Z:** included in a reviewed release plan, not yet released.
- **Partial publication:** some artifacts were published, or final release
  acceptance/closure failed. Read the specific limitation before installing.
- **Released in vX.Y.Z:** publication and the applicable release acceptance are
  recorded. This does not broaden the feature's documented support boundary.

Treat implementation, physical acceptance and publication as separate facts.
When only a slice ships, name that slice instead of marking the parent milestone
complete. Existing historical milestone IDs remain unchanged.

## Latest release — v0.34.0

**Released in [v0.34.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.34.0)**
on November 25, 2026. The reviewed [release scope and acceptance
record](release-0.34.0.md) includes the universal Menu layout,
deterministic live-data Matrix rain, selectable theme rotation, theme-specific
live telemetry, the rebuilt Synthwave panorama, explicit native-LAN display
audio and Diagnostics consolidation, optional display-kiosk automatic audio,
special-mode identity, optional display-only automatic Waterfall following,
portable service manifests, and bounded recording/CI/audit fixes.

The Home Assistant App advances in lockstep with the package while retaining
the exact nine-field options/schema contract. Native-LAN display audio remains
an explicit default-off server option and is not an App option. The release
includes bounded Favorites-workspace and compatibility-qualification
foundations, not a browser editor, physical Favorites write, Python 3.15
support declaration, or completed firmware 1.27 qualification. It does not add
unattended login or automatic deployment. The immutable tag, PyPI
distributions, generic multi-platform image, Home Assistant App image, and
installed-release gates were independently verified before the normal GitHub
Release became Latest.

## Previous release — v0.33.0

**Released in [v0.33.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.33.0)**
on November 12, 2026. The reviewed [release scope and acceptance
record](release-0.33.0.md) includes the expanded Full-HD dashboard, held-field
presentation, 22 Cinematic choices with six bespoke panoramas, 2×2 scanner
hierarchy, health instrument, and responsive Display & session drawer.

The immutable tag, PyPI distributions, generic multi-platform images, Home
Assistant App images, and exact release identities were independently verified
before the normal GitHub Release became Latest. Publication did not authorize
automatic browser login, display audio, scanner programming, or deployment.

## Earlier release — v0.32.0

**Released in [v0.32.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.32.0)**
on November 3, 2026. The reviewed [release scope and acceptance
record](release-0.32.0.md) includes the privileged manual operator kiosk,
configurable Mimic-SDS TUI startup, verified additive-only Favorites FTP
executor, and bounded presentation/lifecycle corrections.

The immutable tag, PyPI distributions, generic multi-platform images, Home
Assistant App images, clean public installation, and repository-managed App
upgrade were independently verified before the normal GitHub Release became
Latest. Publication did not authorize a physical Favorites write, unattended
browser authentication, or automatic target activation.

## Earlier release — v0.31.0

**Released in [v0.31.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.31.0)**
on October 7, 2026. The reviewed [release scope and acceptance
record](release-0.31.0.md) includes Mimic-SDS
presentations, installed display-profile administration and only the physically
qualified SDS200 Version 1.26.01 one-press Menu boundary behind a default-off
App option. It also carries the other merged changes listed in the versioned
changelog while preserving their experimental/deferred labels.

The release pairs the new empty `scanner_display_config` and false
`qualified_sds200_menu_control_enabled` catalog defaults with the matching
runtime, schema, translations, documentation and upgrade/rollback gates. Source
and private-candidate acceptance did not establish publication: immutable-tag,
public-artifact, repository-managed App, managed-Pi, system-installation and
physical-display evidence passed separately before the normal GitHub Release.

## Earlier release — v0.30.0

**Released in [v0.30.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.30.0)**
on September 14, 2026. The [release scope and acceptance record](release-0.30.0.md)
records verified Python/container publication and installed-release acceptance
on both bench Pi displays and the Home Assistant App. The low-priority endpoint
identity/duration follow-up stays deferred. Earlier private validation wheels
remain distinct from the published artifacts.

| Work item | Development status | Release/support boundary |
| --- | --- | --- |
| [TUI local date/time presentation](../ROADMAP.md#low-priority-tui-usability-follow-up) | Released in v0.30.0; PR #253 | Local RFC-style header/status dates accepted on both Pi geometries; not measured connection uptime |
| [Web Diagnostics remote-client connection ages](../CHANGELOG.md#0300---2026-09-14) | Released in v0.30.0 | Human-readable elapsed time, preserving the oldest-current-connection meaning |
| [LCARS content layering](../ROADMAP.md#managed-display-enrollment-and-unattended-recovery) | Released in v0.30.0; PR #250 | Scoped presentation fix; does not qualify browser enrollment |
| [Recording-event continuity and theme spacing](release-0.30.0.md#published-release-and-installed-upgrade-acceptance--september-14-2026) | Released in v0.30.0; PR #255 | Remote TUIs stay live during recording; corrected dashboard header spacing |
| [Deferred public API loading](../CHANGELOG.md#0300---2026-09-14) | Released in v0.30.0; PR #250 | Preserve exports while focused helpers avoid loading unrelated APIs |
| [Managed-browser continuation and sign-out](browser-device-continuation-acceptance.md) | Released in v0.30.0; PR #250 | Experimental; scoped acceptance does not qualify secure unattended keyring, abrupt power-loss or cross-build recovery |
| [Remote daemon version and actual connection duration](next-milestone-work-packets.md#1-tui-time-and-endpoint-identity) | Planned follow-ups | No release target; separate metadata/lifecycle and physical-layout gates |

The v0.30.0 release scope records included slices, deferred work and support limits.
Publication closed only the included slices, not the remaining managed-browser
qualification or parent milestone. The later v0.31.0 release does not relabel
v0.30.0 or private validation artifacts. Never reuse a published tag.

## Recent milestone-to-release history

This is a selected navigation index starting at v0.25.0, not a replacement for
the full changelog or a claim that every part of a broad milestone shipped.
Unnumbered maintenance and presentation follow-ups intentionally have no new
milestone number.

| Milestone or named slice | Release | Publication and scope notes |
| --- | --- | --- |
| [29.3 release closure](../ROADMAP.md#closed-milestone-293--v0250-release-and-publication-closure) | [v0.25.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.25.0) | Released; see the linked closure for exact Home Assistant scope |
| [29.4–29.6 card/cadence/research work; 29.7 closure](../ROADMAP.md#closed-milestone-297--v0260-release-and-publication-closure) | [v0.26.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.26.0) | Released; GW2 research did not establish a supported binary acquisition path |
| [30.1 installation experience; 30.2 closure](../ROADMAP.md#closed-milestone-302--v0261-installation-release-and-publication-closure) | [v0.26.1](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.26.1) | Released; beginner documentation and the checked `sds200[all]` extra |
| [31.1 Waterfall history/pointer; 31.2 closure](../ROADMAP.md#closed-milestone-312--v0270-release-and-publication-closure) | [v0.27.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.27.0) | Released; duration-based history and display-only frequency inspection |
| [32.5 release candidate](../ROADMAP.md#closed-milestone-325--v0280-release-candidate-publication) | v0.28.0 | Artifacts published; final native-login acceptance failed and GitHub Release was withheld; superseded by v0.28.1 |
| [32.1–32.5 remote-client work; 32.6 correction/closure](../ROADMAP.md#closed-milestone-326--v0281-native-dashboard-login-correction-and-publication-closure) | [v0.28.1](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.28.1) | Released with the native-login correction; earlier immutable artifacts retained |
| [33.1 compact TUI; 33.2 managed display; 33.3 closure](../ROADMAP.md#closed-milestone-333--v0290-release-and-publication-closure) | [v0.29.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.29.0) | Released; transport-aware compact TUI and managed Raspberry Pi display |
| [Wide TUI layout follow-up](../ROADMAP.md#closed-v0291--wide-tui-production-display-follow-up) | [v0.29.1](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.29.1) | Released; no new milestone number |
| [TUI application header follow-up](../ROADMAP.md#closed-v0292--tui-application-header-and-production-acceptance) | [v0.29.2](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.29.2) | Released; no new milestone number |
| [34.1 manual-login kiosk and scoped 34.2 HDMI qualification](../ROADMAP.md#closed-milestone-341--display-only-native-browser-kiosk) | [v0.29.3](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.29.3) | Partial publication: containers and GitHub Release published, Python publication failed; not a complete Python release |
| [Manual-login kiosk publication recovery](../ROADMAP.md#closed-milestone-341--display-only-native-browser-kiosk) | [v0.29.4](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.29.4) | Released; does not qualify unattended production browser login |
| [Managed-TUI outage waiting screen](../ROADMAP.md#v0295-maintenance-release) | [v0.29.5](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.29.5) | Released from the maintenance line; newer browser enrollment on main is excluded |
| [Display improvements, recording continuity and experimental browser foundations](release-0.30.0.md) | [v0.30.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.30.0) | Released; published Pi/App upgrades and audio/recording acceptance passed; unattended browser qualification remains separate |
| [Mimic-SDS displays and installed profiles](release-0.31.0.md) | [v0.31.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.31.0) | Released; public artifacts, repository App, managed Pi displays and approved system installations accepted; unattended browser enrollment remains excluded |
| [Operator kiosk and controlled Favorites writes](release-0.32.0.md) | [v0.32.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.32.0) | Released; public artifacts and repository App upgrade passed; Favorites physical writes and automatic kiosk activation remain excluded |
| [Cinematic dashboards and responsive session controls](release-0.33.0.md) | [v0.33.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.33.0) | Released; immutable tag and public Python/container/App artifact identities verified; automatic login, display audio and deployment remained excluded |
| [Adaptive dashboards and portable displays](release-0.34.0.md) | [v0.34.0](https://github.com/stevenboyd78/sdsctl/releases/tag/v0.34.0) | Released; immutable tag, public Python/container/App artifacts, and installed-release acceptance verified; deferred boundaries remain explicit |

## Keeping the mapping current

For each release, update this index and the corresponding roadmap items from
the same reviewed scope record. Link back to the applicable milestone or named
slice from the versioned changelog/release notes. Record `Released in vX.Y.Z`
only after the release guide's required publication and acceptance gates pass;
until then retain the planned, unreleased or partial-publication status.

If an existing release contains only a foundation, label that foundation and
keep later work separate. Preserve failed-publication notes and original tags
when a subsequent version corrects them. Do not backfill uncertain historical
mappings by matching similar-looking version and milestone numbers.
