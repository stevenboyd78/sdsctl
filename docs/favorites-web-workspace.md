# Favorites web workspace

Use the Favorites web workspace to preview named profiles stored on your
server. Profile previews are available with authenticated native HTTPS or
trusted Home Assistant Ingress when enabled.

To make changes, sign in as a native HTTPS operator on a dashboard with
Favorites editing enabled and open **Menu → Favorites editor**.

- [Import a Favorites copy](#import-a-copied-favorites-directory) from the
  computer running the browser, including a scanner mounted over USB.
- [Edit supported settings and review changes](#edit-a-saved-profile) before
  saving a new revision on the server.
- [Browse revision history](#browse-revision-history) or
  [download a saved revision](#download-a-saved-revision) as a ZIP.

Use the [local Favorites Workspace editor](favorites-workspace-editor.md) for
reviewed writes to an offline directory or a qualified scanner USB volume.

## Persistent named profiles

`FavoritesProfileStore` is the separate durable foundation for browser profile
selection. It keeps exact `FavoritesStorageSnapshot` values in one private
owner-only SQLite database. Every profile has a user-facing name and one
explicit compatibility value: `sds100`, `sds200`, or `shared`. Names are
unique without case ambiguity, while opaque profile identifiers—not names or
filesystem paths—are the stable application identity.

Creation publishes immutable revision 1. A later save must provide the exact
current revision that its caller reviewed; a stale save is rejected before any
new bytes are committed. An accepted change appends one immutable revision and
atomically selects it as current. The exact catalog bytes, ordered HPD names and
bytes, compatibility, name, content digest, sizes, and timestamps for earlier
revisions remain readable. Repeating the exact current snapshot and metadata is
idempotent and does not invent another revision.

The configured directory must be canonical, non-symbolic, owned by the current
account, and mode `0700`; the database must be one owner-only mode-`0600`
regular file. Profile, revision, document, snapshot-byte, and name limits fail
closed without evicting or partly publishing another profile. The store uses a
full-synchronous transaction and serializes operations within one process;
SQLite write locking plus the exact-revision check also protects concurrent
store instances.

An opt-in read-only adapter may expose the current path-free summaries to an
existing authenticated dashboard operator. It lists summaries and retrieves
one current summary; it never returns catalog bytes, document names or bytes,
filesystem paths, older revisions, drafts, or confirmation tokens. Native-LAN
display identities cannot use it, and Home Assistant access still requires the
trusted Ingress peer. Every response is no-store, malformed and unknown
identifiers share one generic unavailable response, and store failures fail
closed. The adapter has no CLI or configuration wiring, so ordinary dashboard
construction does not create the routes.

The same opt-in also makes an authenticated `/favorites` shell and its three
fixed same-origin assets available. The shell lists path-free summaries and
opens the selected profile's current revision by default.
[Revision history](#browse-revision-history) can open an earlier saved revision
in the same bounded, process-local read-only preview. The preview renders
path-free hierarchy names and aggregate counts. Every node advertises rename,
duplicate and delete as false.
Use **Scanner compatibility** to show all profiles or only those for an SDS100
or SDS200. Shared profiles appear for both models. Changing the filter keeps
the current preview if the profile still matches. Otherwise the page opens the
first matching profile or clears the preview when there are no matches.
Use **Refresh profiles** to retrieve the current summaries and reopen the
selected profile. Refresh keeps your scanner compatibility filter and any
earlier revision you are viewing. Use **Back to current revision** in
[Revision history](#browse-revision-history) to open the latest saved version.
If the selected profile is gone, the page opens the first matching profile
when one exists.
It does not receive catalog bytes, HPD filenames or bytes, accept a mutation,
store a profile or draft in browser storage, or enable its review and execution
controls. Native display identities cannot load the shell, assets or preview
routes. A strict no-store policy, same-origin resource policy, restrictive CSP
and permissions policy apply to the page, assets and DTO responses. When the
store is not explicitly supplied, the page, assets, summary API and preview API
do not exist.

The daemon-backed `sdsctl web` command can explicitly own this read-only
surface with `--favorites-profile-directory /absolute/private/directory`.
Activation requires either authenticated native HTTPS or trusted Home Assistant
Ingress; ordinary loopback mode and generic container exposure reject it. The
directory is opened through the same owner-only profile-store checks before the
web server starts, and the store is synchronously closed when server execution
returns or startup fails. Omitting the option preserves the existing dashboard
and creates no profile directory or routes. This option alone does not create,
import, mutate, export, or write a profile and does not add Home Assistant App
packaging configuration.

## Import a copied Favorites directory

With Favorites editing enabled, a native HTTPS operator can expand
**Import a Favorites copy** in the editor. The file picker opens on the computer
running the browser, even when another machine serves the editor.

- For a USB-connected SDS100 or SDS200, choose Mass Storage on the scanner.
  After the operating system mounts the scanner's drive, select its
  `BCDx36HP/favorites_lists` folder.
- For an offline copy, select its `favorites_lists` folder.

If the browser offers a file picker, select `f_list.cfg` and its matching HPD
files together. Enter a unique profile name and choose **SDS100**, **SDS200**,
or **Shared**. The source files stay on the browser's computer until you choose
**Import as new profile**. That action reads the selected files and creates
revision 1 of a new server-side profile. The browser supports up to 256 HPD
files and 16 MiB of catalog and document data combined.
See [Uniden's Mass Storage instructions](https://support.uniden.com/support/solutions/articles/153000265378-how-to-use-uniden-s-sentinel-software-basics).

You can also run the import on the host that serves the editor. Use the same
operating-system account that runs `sdsctl web`.

```sh
sdsctl favorites import-profile \
  --copied-tree /path/to/copied/favorites_lists \
  --favorites-profile-directory /absolute/private/profiles \
  --name "Portable radio" \
  --compatibility sds100
```

Choose `sds100`, `sds200`, or `shared` for compatibility. Use the same
`--favorites-profile-directory` for the web server. The import creates
revision 1 under a unique profile name. It preserves the exact catalog
and HPD bytes and reads the copied directory without changing it. The
profile store directory must be outside the copy. An import with missing
or ambiguous catalog references, symbolic links among the input files,
or an existing profile name is rejected.

After a command-line import, use **Refresh profiles** to see the new profile
in an open editor. The CLI can import while the web server is stopped.
Browser import sends only the selected file names and bytes to the profile
store. A matching profile name is rejected by both import methods.

## Configure a read-only SDS200 FTP source

A native HTTPS Favorites editor can also import a new profile from one
SDS200 source configured by the web server administrator. On a trusted LAN
or VPN, give the server a dedicated read-only FTP account. Supply its password
through the named environment variable of the process that runs `sdsctl web`.
The browser receives the source label and SDS200 compatibility.

Create an absolute, regular TOML file with permission mode `0600`.
For example, `/etc/sdsctl/favorites-source.toml` could contain the following.

```toml
version = 1

[source]
label = "home-sds200"
host = "scanner.example"
favorites_directory = "/BCDx36HP/favorites_lists"
username = "reader"
password_environment_variable = "SDSCTL_FAVORITES_READER_PASSWORD"
```

Add `--favorites-ftp-source-config /etc/sdsctl/favorites-source.toml`
to a `sdsctl web` invocation that already uses `--authenticated-lan`,
`--favorites-profile-directory`, and `--favorites-profile-editing`.
The optional `port` defaults to `21`, and `timeout` gives the per-operation
FTP timeout in seconds with a default of `10`. The source is contacted when
an operator requests an import or comparison. The web server ends a configured read after
30 seconds across all FTP operations. A successful import creates an SDS200
profile at revision 1 and keeps the scanner files intact.

To check a saved SDS200 or Shared profile, open the revision you want to
check and choose **Compare with SDS200**. The result shows whether the
Favorites catalog changed and counts the saved-only, changed, and
scanner-only Favorites files. Comparing files leaves the scanner and
all saved revisions intact.

## Edit a saved profile

Add `--favorites-profile-editing` to the existing `sdsctl web` invocation
with `--authenticated-lan` and `--favorites-profile-directory /absolute/private/path`.
Sign in as an operator and choose **Favorites editor** from the dashboard
**Menu**. You can also open `/favorites` directly. The editing flag is separate
from enabling profile previews. Home Assistant Ingress supports read-only
previews through its shared admission context.

1. Select the profile and choose **Edit profile**.
2. Choose **Edit** on a conventional or trunked channel to rename it,
   duplicate it with a new name, or remove it from the draft. For supported
   records, choose **Change frequency** to enter MHz with up to six decimal
   places, **Change talkgroup ID** to enter a plain decimal ID, or
   **Change Avoid** to set the saved channel to **On** or **Off**. Choose
   **Change attenuation** to switch the saved attenuator or **Change delay**
   to select the saved scan delay in seconds on a supported conventional
   channel or a standard P25 talkgroup. P25 talkgroups offer **0**, **1**,
   **2**, **3**, **4**, **5**, **10**, and **30** seconds. For conventional
   channels, zero adds no wait after a transmission. Negative values force
   scanning to resume after that many seconds, even during a transmission.
   See the channel settings in the
   [Easier to Read SDS100/200 Digital Scanner Manual](https://new.marksscanners.com/SDS/100_200.shtml).
   Choose **Change Priority** to set the saved channel priority to **On** or
   **Off** on a supported conventional or trunked channel. Choose
   **Change modulation** to select **AUTO**, **AM**, **NFM**, or **FM** for a
   supported conventional channel. Choose **Change audio option** to save
   **All**, **Analog Only / Tone Search**, or a listed fixed **CTCSS** tone or
   **DCS** code on an unbound standard NFM channel that already uses one of
   those values. Review shows fixed CTCSS in Hz and DCS as a three-digit code
   with any leading zeros. The editor preserves tone-lockout, digital and
   unknown values during import and export.
   [Uniden Sub Audio table](https://info.uniden.com/twiki/pub/UnidenMan4/SDS100FirmwareUpdate/SDS_Series_File_Specification_V2_00.pdf#page=54).
   Choose **Change volume offset** to set a saved conventional channel or
   standard P25 talkgroup's volume offset from **−3** to **+3**. Zero
   leaves the volume at its normal level. Choose **Change alert tone** to
   select **Off** or one of nine alerts for when a supported conventional
   channel becomes active. Choose **Change alert volume** to save **Auto**
   or a level from **1** to **15**, including while the tone is **Off**.
   **Change alert volume** also applies to standard unbound P25 talkgroups
   with documented saved alert tone and volume values.
   Changing the tone preserves the saved volume.
   **Change alert tone** also applies to standard unbound P25 talkgroups
   when their saved tone and alert volume both use documented values.
   Choose **Change number tag** to assign a saved channel shortcut from
   **0** through **999** or clear it with **Off**. This applies to supported
   conventional channels and talkgroups. A number tag is the channel part
   of the scanner's Favorites List, System, and Channel navigation shortcut.
   [Uniden SDS100/150/200 file specification](https://info.uniden.com/twiki/pub/UnidenMan4/SDS100FirmwareUpdate/SDS_Series_File_Specification_V2_00.pdf#page=16) ·
   [SDS100 number-tag controls](https://www.uniden.info/download/ompdf/SDS100om.pdf#page=30).
   Choose **Change TDMA slot** to save **Any**, **Slot 1**, or **Slot 2** on a
   supported standard P25 talkgroup. **Any** allows the scanner to use either slot.
   Other hierarchy entries offer **Rename**.
   Names must contain 1–64 printable
   ASCII characters. The editor offers tuning changes only for the documented
   conventional channel and plain decimal talkgroup record shapes. It keeps
   all other fields and source bytes in the saved profile. Avoid editing
   applies to the documented conventional and trunked channel shapes with
   an existing On or Off setting. Attenuation editing applies to standard
   conventional rows with blank ID fields and an existing On or Off setting.
   Delay editing requires a supported existing delay. For P25, the talkgroup
   must also be a standard unbound record in a standard P25 department.
   Priority editing applies to standard rows with blank ID fields and an
   existing On or Off priority flag.
   Modulation editing applies to standard conventional rows with blank ID
   fields, a supported frequency and a documented saved modulation. Volume
   offset editing applies to standard conventional rows with a supported
   frequency and standard unbound talkgroups in a P25 Standard department.
   Both require a documented saved offset. Alert tone and alert volume
   editing apply to those channel shapes when both saved audio alert settings
   use documented values. With a documented saved color and pattern, choose
   **Change alert color** to select a color or turn the light **Off**. This
   keeps the saved pattern and audio alert settings. While a color is
   selected, **Change alert
   pattern** offers **On**, **Slow Blink**, and **Fast Blink**. These edits
   create a saved profile revision after review.
   Open **Saved channel settings** in the draft entry form to see the saved
   Service type ID, alert color, and alert pattern on supported conventional
   channels and talkgroups. The read-only view shows the values as stored.
   See the C-Freq and TGID record tables in the
   [Uniden SDS100/200 File Specification](https://info.uniden.com/twiki/pub/UnidenMan4/SDS200FirmwareUpdate/SDSx00_File_Specification_V1_08.pdf#page=17).
   **Change service type** is available for standard conventional channels and
   talkgroups with a named saved ID. Choose a category by name and review the
   old and new names and IDs before saving. Entries with reserved or unknown
   IDs retain their current values. [Uniden Service Type Table](https://info.uniden.com/twiki/pub/UnidenMan4/SDS200FirmwareUpdate/SDSx00_File_Specification_V1_08.pdf#page=54).
   To add a new channel to a supported conventional department, choose **Edit**
   and **Add conventional channel**. Enter a name and a positive frequency in
   MHz with up to six decimal places, then choose a service type. The new
   channel follows the existing channels in that department. Review shows the
   destination, frequency, selected service type, and all the saved settings.
   The editor preset uses AUTO modulation, all audio types, a two-second
   delay, no volume offset, and disables Avoid, attenuation, alerts, number tag,
   and priority. It stores Auto alert volume and the On alert pattern as the
   settings to use if an alert is later enabled.
   In a supported P25 Standard department, choose **Add P25 talkgroup**.
   Enter a name, an ordinary decimal talkgroup ID from **1** through **65534**,
   and a service type. The editor uses digital audio, either TDMA slot, a
   two-second delay, and the same volume, alert, Avoid, number tag, and priority
   settings as the conventional preset. Review shows all saved settings.
   This option supports standard Favorites rows with blank source IDs and
   does not apply to other system types or special call IDs.
   [Uniden SDS Series HPD specification](https://info.uniden.com/twiki/pub/UnidenMan4/SDS100FirmwareUpdate/SDS_Series_File_Specification_V2_00.pdf#page=7) ·
   [P25 talkgroup assignments](https://oec.wi.gov/state-of-wisconsin-interoperable-communications-field-operations-guide/).
   To populate an empty department, choose **Edit** and **Copy channel here**
   when a compatible source channel is available from another department in the
   same system. Choose the source and enter a new name. A blank frequency or
   talkgroup ID keeps the source value. Review shows the destination, the source
   channel, and the settings carried into the new record.
3. Make any other changes. Use **Undo last change** to undo one edit, or
   choose **Review changes** to see each operation and its place in the
   hierarchy.
4. Choose **Save new revision** to append the reviewed changes. Refresh saved
   profiles from another browser to open the new current revision. Earlier
   revisions stay in the store and are available under **Revision history**.

Each sign-in can have one draft. Reopening the same
profile revision resumes that draft. Starting a draft for a different
profile replaces the previous draft. Discarding the draft, logging out,
expiry, or restarting the server drops the unsaved change. If another
operator saves first, discard the stale draft and refresh to work from the
latest revision. When a review blocks saving, the editor shows any recognized
reason, such as an invalid source-file format or a missing list file. Use
**Undo last change** to remove a draft edit or **Discard draft** to return to the
saved revision.

Draft routes require a native operator session and an exact workspace
revision. Changes require same-origin JSON requests. Review creates an opaque
approval for the owner, draft, and revision. An edit, undo, or new review
invalidate the prior approval. Save uses the original profile ID and checks
its base revision atomically before appending the exact reviewed snapshot.
Draft and review responses are no-store. Payloads use opaque identifiers,
path-free profile and hierarchy data, and review metadata.

## Browse revision history

Select a profile with earlier revisions and expand **Revision history**.
Enter a revision from the indicated range and choose **Open revision**. The
preview shows the hierarchy, profile name, scanner compatibility and saved
time from that immutable revision. **Refresh profiles** reopens the selected
earlier revision when the profile is still available. Use **Back to current revision** to
refresh the profile and open the latest saved version. The editing controls
apply to the current revision. History is available wherever read-only
profile previews are enabled.

## Download a saved revision

With `--favorites-profile-editing` enabled, sign in as a native HTTPS operator.
Open the current profile or choose an earlier revision under **Revision
history**, then select **Download saved revision ZIP**. The download is a ZIP with
one `favorites_lists` directory containing the exact saved `f_list.cfg` and
Favorites documents. Extract it to a normal local directory to keep an offline
copy. You can also use that extracted directory with
[`sdsctl favorites import-profile`](#import-a-copied-favorites-directory).
Choose the profile name and scanner compatibility again on reimport.

The download represents the displayed immutable revision. Unsaved renames
stay in the draft. Preview-only sessions and Home Assistant Ingress do not
offer downloads. Archives contain no profile store paths or credentials. If
filenames would collide during extraction or are unsupported across operating
systems, the editor refuses the download and keeps the original filenames.

## Read-only profile workspace previews

`FavoritesProfileWorkspacePreviews` is the first internal bridge between a
durable profile and the bounded process-local workspace model. A trusted
server-side caller provides an already-authorized owner secret, one opaque
profile identifier, and the exact current profile revision it reviewed. A
stale revision is rejected before a workspace is created. The immutable
snapshot is loaded only inside the process and published into a read-only
workspace with the existing owner, capacity, idle-expiry, absolute-expiry and
opaque navigation-ID boundaries.

The returned summary identifies the opaque profile and exact source revision;
navigation nodes force every rename, duplicate and delete capability to false.
The adapter itself exposes only open, summary, nodes, discard, owner-discard,
expiry purge and close. The underlying workspace also rejects mutation and
review calls for a read-only snapshot, including no-op undo or reset. Logout or
revocation can discard every preview owned by that server-derived secret, and
closing previews does not close the separately owned profile store.

The opt-in HTTP adapter exposes exactly three operations: same-origin creation
of one exact-revision preview, retrieval of its path-free summary, and retrieval
of its revision-bound path-free navigation nodes. Creation requires a JSON
content type, an explicit same-origin Fetch Metadata value and a dedicated CSRF
header. Request bodies, worker concurrency and worker admission wait are
bounded. A new preview replaces the owner's previous preview instead of
silently accumulating browser state. The browser opens one preview at a time
and keeps the latest pending selection when a user switches profiles quickly.
Only the current selection can render hierarchy data. Use **Find a name**
under **Hierarchy** to search the displayed names. The browser keeps the
matching entries and their parent folders in the original order. It clears
the search when a profile or revision is opened or refreshed. Searches run on
the loaded preview and make no network requests. In the unfiltered hierarchy,
select a parent row to collapse or expand its descendants. Search shows matches
and their parents even inside collapsed groups. Clearing the search restores
the previous groups, and opening or refreshing a preview starts with all groups
expanded. Every DTO response is
no-store and same-origin, and no PUT, PATCH or DELETE route exists.

Native HTTPS derives the owner only from the server-held operator-session
digest and discards that owner's preview on explicit logout or observed session
revocation. Home Assistant Ingress remains its existing single trusted peer
boundary and receives one process-local owner secret that is never sent to the
browser; opening another Ingress preview replaces the previous one. Idle and
absolute expiry and application shutdown discard remaining previews. Neither
admission mode returns its owner secret, and display-only identities remain
denied.

The bridge does not return catalog bytes, HPD filenames or bytes, accept
filesystem paths, persist drafts, open scanners, discover local or remote USB
devices, use FTP, review a write plan, or execute a write. The saved-profile
draft routes use a separate authorization and review contract.

## Ownership and source selection

`FavoritesWebWorkspaces` receives administrator-configured
`FavoritesWebWorkspaceSource` entries. Each entry maps a short public label to
one absolute copied-tree directory. Future browser requests may choose only a
configured label; they cannot submit or discover filesystem paths. Summaries
and errors do not expose the configured path.

Every operation requires both:

- the opaque workspace identifier; and
- a server-derived owner secret associated with an already-authorized session.

The workspace identifier alone is never authority. The manager retains only a
SHA-256 digest of the owner secret and compares it in constant time. A wrong
owner, malformed identifier, unknown workspace, expired workspace, or unknown
source label produces the same unavailable result so callers do not gain an
enumeration oracle.

The owner secret stays on the server. It is not placed in JavaScript, URLs,
browser storage, form fields, logs, or exported workspace data. Native preview
routes derive it from the existing authenticated session context and discard
that owner's workspaces on logout or observed revocation. Trusted Ingress uses
only its process-local shared admission secret and bounded replacement/expiry
policy because the app receives no individual Home Assistant user identity.

## Bounded lifetime and capacity

The process-local manager has explicit limits for:

- total active workspaces and workspaces per owner;
- documents, records, and immutable source bytes per workspace;
- accepted mutations per workspace;
- idle lifetime; and
- absolute lifetime.

Expired workspaces are discarded. Restarting the process also discards every
workspace. Capacity exhaustion fails closed and never evicts another active
editor. Authorized reads refresh only the idle deadline; no request extends the
absolute deadline.

The manager is synchronous and serialized. A future ASGI integration must use
the web service's existing bounded worker admission for copied-tree I/O and
parsing. It must not create unbounded background threads.

## Revisioned editing

Each mutation carries the exact revision the browser reviewed. A stale revision
is rejected before mutation. The initial foundation exposes renderer-neutral
operations already supported by `FavoritesEditorSession`:

- rename one supported record;
- duplicate one supported leaf;
- delete one supported leaf;
- undo one accepted mutation; and
- reset to the immutable baseline.

Accepted mutations increment the workspace revision and mutation count. A
no-op undo or reset does not. Search/navigation projections also require an
exact revision so a future renderer cannot present results from a different
editor state.

The manager returns path-free summaries containing bounded counts, validation
status, revision, dirty/undo state, and expiry deadlines. Navigation results
are separate safe DTOs containing an opaque revision-bound node identifier,
kind, display name, parent relationship, child count, and supported-operation
flags. They never contain a `FavoritesNavigationNode`, source record,
filesystem path, source filename, or raw record bytes. Mutation calls consume
the opaque node identifier instead of a browser-supplied navigation path. All
node identifiers are invalidated after an accepted mutation, and an unknown,
malformed, cross-owner, colliding, or stale node identifier fails closed.

## Review boundary

`review()` delegates to the existing exact Favorites review contract, but the
internal immutable `FavoritesWritePlan` never crosses the web presentation
boundary. The returned DTO contains only the current workspace and revision,
the separate full confirmation token, blocker values, changed-source and
ambiguity counts, aggregate record-change counts, and aggregate validation
rule/severity counts. The token is excluded from object representations and a
future HTTP adapter must additionally send it only in a no-store response,
never log it, and never persist it in browser storage. Review does not execute
the plan.

Future routes must use the explicit field-by-field functions in
`favorites_web_presentation.py`. Those functions return JSON primitives for
summaries, nodes, and aggregate reviews and reject arbitrary objects. Do not
replace them with `dataclasses.asdict()`, a generic JSON encoder, `repr()`, or
direct serialization of editor/navigation/comparison/schema objects; those
internal objects retain exact source provenance by design.

A later write packet must remain separately reviewed. At minimum it must bind
the selected configured source and exact workspace revision to an authorized
operator, requalify the target, preserve backup and recovery evidence, execute
through an existing verified executor, perform exact readback, and close the
workspace after success or logout. This foundation must not be expanded into a
generic PATCH endpoint or raw file-replacement API.

## Deliberate exclusions

The current workspace omits:

- access to raw snapshots outside the explicit saved-revision download;
- browser-supplied filesystem paths;
- autosave or durable draft persistence;
- implicit source or write-target discovery;
- generic record or raw-text replacement;
- RadioReference credential use or network access;
- FTP, USB, copied-tree, or scanner write execution; or
- display-session access.

The current interactive editor and its verified write boundaries remain
documented in [Favorites Workspace editor](favorites-workspace-editor.md).

## Browser appearance requirement

The future browser editor must support three explicit appearance modes:
`Auto`, `Light`, and `Dark`. `Auto` is the default and follows the browser's
`prefers-color-scheme` value, including a color-scheme change while the editor
is open. A user-selected Light or Dark override may be retained locally because
it contains no Favorites or authentication data; editor drafts, workspace
identifiers, confirmation tokens, and owner state still must not be placed in
browser storage.

The selected mode must be applied by a small same-origin bootstrap before the
first rendered paint so opening the editor at night cannot produce a bright
white flash. The document must declare the supported `color-scheme` values and
use semantic color tokens rather than one-off component colors. Both palettes
must preserve clearly distinguishable focus, selection, changed, warning,
error, disabled, and success states without relying on color alone. Native
form controls, scrollbars, dialogs, overlays, code/raw-value presentations, and
empty/loading/error screens are included in this requirement.

Dark mode should use a low-luminance neutral surface rather than forcing pure
black everywhere, while still providing WCAG AA contrast for ordinary text and
interactive controls. Light mode must receive equivalent contrast and state
testing. Browser acceptance must include both explicit modes, Auto under light
and dark system settings, a live Auto transition, reduced-motion and
forced-colors checks, and proof that no light background flashes before the
chosen palette is applied.

### Browser appearance shell

The package contains the profile browser and an exact asset allowlist.
The blocking same-origin appearance
bootstrap runs before the stylesheet and supports only `Auto`, `Light`, and
`Dark`. `Auto` follows live `prefers-color-scheme` changes; the one selected
appearance value may use browser-local storage. Semantic tokens cover ordinary,
muted, selected, success, warning, error, disabled, and focus states across
responsive one-, two-, and three-panel layouts, reduced motion, and forced
colors.

The shell consumes summary and preview routes by default. Operator sessions
with the editing flag can also access the draft routes. The shell validates
responses before rendering and uses safe DOM text nodes. Workspace
identifiers and approvals are kept in memory while the page is open.

## Acceptance before device or file execution

The read-only slice retains focused proof for owner isolation, expiry,
logout/revocation cleanup, capacity, stale-revision refusal, path and secret
non-disclosure, CSRF/same-origin enforcement, operator-only authorization, safe
DOM rendering and existing Favorites regression behavior. The draft workflow
also tests exact review binding and concurrent saves. Before adding a device
or file target, extend that proof to target requalification, backup, exact
readback, recovery, and explicit execution confirmation for the selected
target.
