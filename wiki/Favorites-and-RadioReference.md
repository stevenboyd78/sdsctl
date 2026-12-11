# Favorites and RadioReference

Use the browser editor to keep and revise named Favorites profiles on the
server. Use the local Textual editor when you need a reviewed write to a
copied directory or an explicitly selected scanner USB volume.

## Work with server-side profiles in a browser

With Favorites editing enabled in the native HTTPS dashboard, sign in as an
operator and choose **Menu → Favorites editor**. Choose a saved profile or
import a Favorites copy. Each profile has an **SDS100**, **SDS200**, or
**Shared** compatibility setting, so you can keep different lists for each
scanner and reopen them from another device.

For a USB import, connect the scanner to the computer running the browser,
choose Mass Storage, and select its `BCDx36HP/favorites_lists` folder. A
configured SDS200 FTP source is also available for read-only imports. Edits
save as new server-side profile revisions. Use **Download saved revision**
to keep an exact ZIP copy. Home Assistant Ingress provides read-only
previews when enabled.

See the [Favorites web editor guide](https://github.com/stevenboyd78/sdsctl/blob/main/docs/favorites-web-workspace.md)
for server setup and supported operations.

## Start with a copied tree

Copy the scanner's Favorites directory to a working location and open that
copy in the local editor:

```bash
sdsctl favorites edit \
  --copied-tree /absolute/path/to/favorites_lists
```

Browsing, search, diagnostics, provenance, and raw detail are read-only. Edits
remain immutable and in memory until the exact write plan is reviewed and its
full target-bound confirmation token is entered in a separate step.

Success evidence includes the primary operation, backup, staging evidence,
rollback manifest, operation report, and exact readback. Keep those artifacts
until the resulting Favorites tree has been independently verified.

## Work with a mounted scanner

On Linux, use a freshly mounted and explicitly selected scanner target only
after validating the copied-tree workflow:

```bash
sdsctl favorites edit --usb /absolute/path/to/scanner-mount
```

The editor qualifies the exact mount and supported storage shape before it can
execute a reviewed plan. Never point it at `/`, a home directory, or an
unverified removable volume. Safely eject the scanner after the operating
system has completed writes.

## RadioReference-assisted import

RadioReference refresh is explicit and credentialed. Credentials are supplied
only through the named environment variables requested by the command; do not
put them in a command line, document, screenshot, Favorites tree, or repository.

The classified preview does not write. Every supported observation needs an
explicit decision, prepared-import evidence, separate exact-plan review, and a
full confirmation token before the existing verified executor can run.
Unresolved decisions or conflicts remain blockers.

Automatic background synchronization, silent conflict resolution, scraping,
and unsupported-field guessing are not implemented.

## Detailed reference

Read the
[Favorites Workspace editor guide](https://github.com/stevenboyd78/sdsctl/blob/main/docs/favorites-workspace-editor.md)
for supported fields, keyboard operation, backup and rollback, USB host-state
rules, warnings, provenance, and recovery. The
[RadioReference research](https://github.com/stevenboyd78/sdsctl/blob/main/docs/radioreference-interface-research.md)
and [external-data research](https://github.com/stevenboyd78/sdsctl/blob/main/docs/favorites-external-data-research.md)
record the provider and mapping boundaries.
