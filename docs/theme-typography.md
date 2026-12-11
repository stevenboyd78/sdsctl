# Built-in WebUI typography

The Theme picker still defaults to System. The other built-in themes now offer
locally bundled typography; no internet connection or operating-system font
installation is needed. The browser falls back to system fonts if loading fails.

| Theme | Default | Other font pairings |
| --- | --- | --- |
| LCARS | Antonio | Its existing LCARS / Readable mix / System selector |
| First Responder | Barlow Condensed headings, controls and scanner names; IBM Plex Mono readouts; system explanatory text | None |
| Amateur Radio | Orbitron headings and controls, Atkinson Hyperlegible Next names/body, Atkinson Hyperlegible Mono readouts | Audiowide headings/controls, or Atkinson readability-first |
| Pip-Boy-inspired | Share Tech Mono | None |
| Matrix | IBM Plex Mono | JetBrains Mono or Source Code Pro |

For the four non-LCARS themed layouts, **Typography** offers:

- **Theme fonts:** the pairing above.
- **Readable mix:** themed headings with system-font controls, names and body
  text, and native monospace readouts.
- **System fonts:** native sans-serif with native monospace readouts throughout.

**Font pairing** appears only where there are alternatives. Ordinary non-native
dashboards keep the responsive overview placement described above. Authenticated
operator and display-only native dashboards instead keep Theme, palette and
typography together in the **Menu** drawer at every viewport size.
The drawer overlays the workspace, scrolls internally when space is short and
retains full-sized touch controls. It moves the canonical controls rather than
copying them, so resizing and reopening preserve the same nodes, selections and
preferences. A theme with no font alternatives hides Font pairing.
Preferences are independent for each theme and stored only in this browser under
`sdsctl.web.theme-typography.v1`. Switching themes does not overwrite the previous
theme's choices. Invalid values fall back to defaults; blocked browser storage
does not prevent changes for the current page.

Compact panes reserve space for taller bundled fonts: phone recording actions
sit beside the filename and metadata together, and short-landscape Waterfall
telemetry uses tighter vertical padding. These are spacing changes, not smaller
fonts, hidden fields, or reduced control sizes.

On wide displays, Wizarding Archive uses IM Fell English for the Hierarchy
heading and field names. The values use the theme's regular serif face, and
Georgia serves as the fallback if the bundled font cannot load.

Noir Detective's wide scanner report pairs Courier-style field labels with
bundled Patrick Hand for entered values. Georgia is the value fallback.

Rapid Response and OCR-A are not bundled or offered. Matrix readouts disable
ligatures and decorative text shadows. Mimic-SDS retains its scanner-oriented
field fonts; this does not change the TUI terminal font, Home Assistant cards,
scanner configuration or daemon behavior. LCARS retains its existing separate
preferences and stable `lcars` identity; see [LCARS v2](lcars-v2.md).

## Offline assets and attribution

These are unmodified original TrueType files distributed under the SIL Open
Font License 1.1, not under the application's MIT license. Each family includes
its original copyright and complete OFL text alongside the font, and those
licenses also appear in wheel/distribution license metadata. Files are renamed
for stable asset URLs only; no glyphs, font metadata or internal family names
have been changed.

[The provenance manifest](theme-font-sources.json) records the pinned Google
Fonts source revision, exact original URLs, byte lengths and SHA-256 hashes for
every added font and license. Antonio's attribution is in the LCARS document.
Assets are same-origin with explicit display-only GET authorization; third-party
font hosting and broader filesystem access are not enabled. `font-display: swap`
allows readable fallback immediately and only fonts in use are requested.

### Maintainer synchronization

The dashboard never downloads fonts at runtime. Maintainers can verify the
bundled assets and provenance manifest without network access:

```console
python scripts/sync_theme_fonts.py --check
```

Updating the pinned source is an explicit review operation. Choose an exact
40-character lowercase commit from the official `google/fonts` repository,
then run:

```console
python scripts/sync_theme_fonts.py --sync --revision <google-fonts-commit-sha>
python scripts/sync_theme_fonts.py --check
```

The synchronizer accepts only exact HTTPS `raw.githubusercontent.com` URLs
under that pinned commit's `google/fonts` OFL tree. It rejects redirects,
moving refs, credentials, query strings, unsafe paths, duplicate sources,
unrecognized font or license payloads, and files larger than 16 MiB. Every
asset is downloaded and validated before any tracked file changes. Asset and
manifest writes are atomic; a write or post-write verification failure rolls
the complete set back to its prior contents.

Review the resulting font binaries, license files and
[`theme-font-sources.json`](theme-font-sources.json) together before commit.
The regular CI check runs only `--check`; it never uses the network or changes
the pinned revision. Cloning the full Google Fonts repository is therefore not
required for builds or installations.
