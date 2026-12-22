# Release process

This checklist prepares a GitHub release. First agree the scope and version
below, then set `VERSION` to that exact package version before running commands.

## 0. Choose release scope and version

Milestone numbers identify development and acceptance work; release versions
identify installable artifacts. They are independent: one release can include
several milestones or named slices, and one milestone can span several releases.
Do not renumber milestones or skip release numbers just to make them match.

For new pre-1.0 releases, use this project convention:

- Increment the minor version for a feature release and reset the patch to zero.
- Increment the patch version for focused fixes or maintenance of that release
  line; an urgent fix need not wait for the active milestone to finish.
- Describe compatibility, configuration migration and experimental-feature
  limits explicitly. A `0.y.z` version does not promise a stable public API.
- Treat v1.0 readiness and its separately agreed acceptance criteria as a
  stability decision, not a milestone-number target. From v1.0 onward, follow
  [Semantic Versioning](https://semver.org/) for public-API compatibility.

This is a forward-looking convention, not a reason to relabel historical
releases. Never move a published tag or replace the contents of a published
version. The Python package/import/CLI and Home Assistant App versions must
remain aligned as checked below; separately versioned Core integration and card
artifacts retain their own reviewed version contracts.

Maintain the [milestone-to-release index](release-tracking.md) alongside the
roadmap and changelog. Before a version bump, prepare a reviewed scope record:

```text
Release version: unassigned until scope/version review
Release title: sdsctl vVERSION — short user-facing summary
Candidate commit: exact revision once prepared
Included: roadmap milestone or named slice, PR, and user-visible change
Deferred: remaining slices and any acceptance gates not met
Experimental: shipped code whose support claims remain limited
Validation: required automated, artifact and physical acceptance
Publication: pending, partial, or verified, with artifact/evidence links
```

Use `Unreleased` until a release is selected. A target version is a plan, not
proof of publication. A completed slice or merged PR does not close an entire
milestone unless its remaining acceptance gates are also complete. Code may
ship as explicitly experimental without qualifying its production use.

In release preparation, carry the included/deferred/experimental scope into
the versioned changelog and release notes. Once required publication and
installed-release acceptance succeed, record **Released in vX.Y.Z** with a
release link against the applicable roadmap items and update the index. If
publication is partial, record exactly which artifacts are available and what
failed; do not mark full release closure or erase that history after recovery.

## 1. Prepare the repository

For an explicitly approved maintenance release, use its protected release branch
instead of `main` throughout this checklist. For v0.29.5 that branch is
`release/0.29`, based on published v0.29.4 with only the reviewed TUI backport.
Open its PR against that maintenance branch and require the same CI and CodeQL
gates. Never merge the older maintenance tree over newer development on main.

Keep the public App catalog on the existing image until all matching maintenance
images are published and verified. Then merge a separate main-based catalog,
version and documentation follow-up that preserves unreleased work, publish
only the reviewed changed wiki pages, and complete installed-release acceptance
before creating the GitHub Release. This maintenance ordering is an explicit
exception to publishing wiki source before tagging; it avoids advertising an
App image that does not exist yet. No version tag may be moved or reused.

- Confirm the default branch is clean and current.
- Confirm `pyproject.toml` and `sds200.__version__` both contain the intended release version.
- Confirm `home-assistant/sds200/config.yaml` contains that same release version.
- Confirm the README Project status names that same release version and describes
  the current release rather than an earlier feature slice.
- Confirm the Home Assistant App changelog contains that release version.
- Confirm `sdsctl -V` and `sdsctl --version` report that same version.
- Update `CHANGELOG.md` and leave a fresh `Unreleased` section.
- Reconcile the milestone-to-release index with the reviewed scope. Keep
  unshipped slices `Unreleased` or deferred; do not infer their release version
  from the current package metadata or the milestone number.
- Audit every repository Markdown file for stale release, milestone, installation,
  security, and deferred-feature wording.
- Update reviewed wiki source under `wiki/` whenever a user-facing workflow changed.
- Verify README examples against the current CLI.
- Confirm no traces, scanner identifiers, private IP details, or credentials
  were committed accidentally.
- Update the GitHub repository About description to:

  > Python control for Uniden SDS100, SDS150, and SDS200 scanners over USB and SDS200 Ethernet.

- Suggested repository topics:
  `uniden`, `sds100`, `sds150`, `sds200`, `radio-scanner`, `python`, `serial`, `udp`.

Before release validation, run a semantic search for stale version and feature
language in addition to the normal broken-link checker. Historical changelog and
roadmap references may remain when they accurately describe older releases.

Third-party workflow actions must use full 40-character commit SHAs with a
nearby reviewed release-version comment. Resolve both the release tag and commit
from the action's authoritative upstream repository before changing a pin; do
not copy an unverified SHA from an issue or review. Dependabot continues to
propose GitHub Actions updates, but each proposed commit and version comment
still requires review.

Each Dockerfile must preserve the readable `python:3.15-slim` tag and pin its
verified multi-architecture OCI index digest. Inspect the digest-form reference
and confirm both `linux/amd64` and `linux/arm64` before accepting an update.
Dependabot monitors the generic and Home Assistant Dockerfile roots separately.

The public dependency ranges in `pyproject.toml` are compatibility declarations,
not a transitive reproducibility lock. Do not replace them with a single-host
`pip freeze` or describe CI and container resolution as fully locked. A future
lock design must cover every supported Python version, build isolation, optional
extras, hashes, regeneration, and automated maintenance.

The supported-Python badge, classifiers, CI matrices, package/release
interpreters and release containers must remain aligned with the accepted
[Python 3.15 qualification](python-3.15-qualification.md). A permissive
`requires-python` lower bound and successful dependency resolution alone are
not a runtime support declaration.

## 2. Run validation

Install Node.js 24 or newer as well as the Python development dependencies. The
browser audit and deterministic screenshot generator share the repository's
dependency-free Chrome DevTools Protocol client; screenshot capture verifies the
exact requested CSS width, height, and DPR instead of relying on Chrome
outer-window dimensions.

```bash
python -m pip install -e ".[dev]"

ruff check .
mypy src/sds200
pytest --cov=sds200 --cov-report=term-missing
python scripts/check_docs.py
python scripts/generate_web_dashboard_screenshots.py --verify-gallery
node scripts/audit_web_dashboard_browser.mjs --startup-timeout-ms 90000 --timeout-ms 30000
python scripts/generate_web_dashboard_screenshots.py --verify-repeatability \
  --only theme-system-1920x1080.png \
  --only theme-system-waterfall-1920x1080.png \
  --only theme-pip-boy-inspired-waterfall-800x480.png
git diff --check

python -m pytest -q tests/test_home_assistant_app_packaging.py

rm -rf build dist
python -m build
python scripts/generate_web_dashboard_screenshots.py --verify-sdist dist
python -m twine check dist/*
```

The representative repeatability gate captures the System scanner reference and
both desktop and compact Waterfall references twice with the same Chrome
executable and runner, using temporary profiles and output directories. It
detects nondeterminism within one release environment without comparing pixels
across Chrome versions or rewriting checked-in images.
The source-distribution check then requires unique regular-file copies of the
verified gallery, its canonical documentation and wiki references, and the web
dashboard generator, internal CDP capture bridge, and browser-audit scripts;
their archived bytes must exactly match the checkout used for the build.

Inspect the built wheel:

```bash
python -m zipfile -l dist/sds200-VERSION-py3-none-any.whl
```

Confirm it contains:

- `sds200/`
- `sds200/py.typed`
- Package metadata
- The MIT license

## 3. Hardware smoke tests

Run over USB for each available model:

```bash
sdsctl --model SDS100 info
sdsctl --model SDS150 info
sdsctl --model SDS200 info
sdsctl scanner-info
sdsctl monitor
```

For an SDS100, run `sdsctl --model SDS100 battery` and verify it reports the
optional GSI value or `unavailable` without sending `GCS`. For an SDS150, run
`sdsctl --model SDS150 battery` and verify the detailed charge fields are plausible.

Run over SDS200 Ethernet:

```bash
sdsctl --host SCANNER_IP info
sdsctl --host SCANNER_IP scanner-info
sdsctl --host SCANNER_IP monitor
sdsctl discover --network SCANNER_SUBNET --network-only
```

For a v0.15 or later release, run the Textual interface on the intended Raspberry
Pi or workstation terminal, including an opt-in audio destination:

```bash
rm -f /tmp/sds200-tui-release.wav
sdsctl --host SCANNER_IP tui \
  --audio-output /tmp/sds200-tui-release.wav
```

Verify the compact 64 by 20 and standard 80 by 24 layouts, press `?` to open and
close keyboard help, switch themes with `T`, reconnect with `C`, and smoke-test
hold, navigation, volume, and squelch controls. Press `R` to start and stop a
recording, confirm live audio and RTP counters update without delaying scanner
controls, and verify the finalized file is 8 kHz mono signed 16-bit PCM. Repeat
while quitting with `Q` during an active recording and confirm the WAV is finalized
without leaving PSI, control, or audio threads running. Remove the temporary file
after validation.

For a release that changes the managed Raspberry Pi display, repeat the
documented [`display-client-preflight`](managed-pi-display.md) and
`tui --managed-display` workflow with an independent observe-only identity.
Validate the physical 100-column by 30-row `/dev/tty1` console, a cold boot,
temporary network and daemon restart recovery, explicit credential revocation,
restoration or rotation only after preflight, optional local playback, and an
intentional `Q`. Confirm the service never retries permanent authentication or
authorization failure, never gains scanner controls, never logs private
connection or credential material, and returns the Pi to its normal console
during exact cleanup.

Exercise automatic stale-PSI recovery with persistent logging. Use accelerated
thresholds for the test, temporarily block inbound UDP control replies from the
scanner, and then restore them:

```bash
rm -f /tmp/sdsctl-recovery.log /tmp/sds200-recovery-test.wav
sdsctl --log-level INFO --log-file /tmp/sdsctl-recovery.log \
  --host SCANNER_IP tui \
  --stale-after 3 \
  --psi-recover-after 5 \
  --psi-recovery-cooldown 10 \
  --audio-output /tmp/sds200-recovery-test.wav
```

While recording, block only authorized test traffic using the host firewall.
Confirm the TUI reports stale PSI and rate-limited recovery failures while audio
packet and sample totals continue increasing. Remove the rule, then confirm a later
attempt restores live PSI without pressing `C` or restarting audio. The log must
show every reconnect retaining the configured PSI interval, followed by
`PSI stream recovered`. Verify the WAV is 8 kHz mono signed 16-bit PCM, the
firewall rule is removed, and no `sdsctl` process remains after exit. Remove the
temporary files after recording the release evidence.

Record and play a native WAV file, then run the five-minute audio soak:

```bash
sdsctl --host SCANNER_IP audio \
  --output /tmp/sds200-release-audio.wav \
  --duration 30 \
  --force

sdsctl --host SCANNER_IP audio \
  --output /tmp/sds200-release-audio-soak.wav \
  --duration 300 \
  --force
```

Confirm both WAV files are 8 kHz mono signed 16-bit PCM and play successfully.
For the soak, inspect packet loss, duplicate, late, malformed, and timestamp
counters. Record all nonzero values in the release notes and investigate them
before publishing. Remove the temporary audio files after validation.

Check profile and health paths:

```bash
sdsctl profile list
sdsctl profile repair PROFILE --network SCANNER_SUBNET --dry-run
sdsctl --profile PROFILE health --history
sdsctl --profile PROFILE events --json
sdsctl --profile PROFILE --recover-preferred health
```

For a fallback profile, test preferred recovery in both directions when the
SDS200 USB and Ethernet endpoints are available. Start with one preferred
endpoint unavailable, confirm fallback activation, restore it, and verify two
validated `MDL` probes precede a seamless recovery. Repeat with the opposite
preference. Confirm an active PSI stream resumes after promotion.

For a long-running reliability check, leave `events --json` and
`health --watch 5 --history --json` running while disconnecting and restoring
USB and Ethernet in turn. Confirm backoff, failover, preferred recovery, anti-flapping behavior, PSI restart, and clean
shutdown behavior.

Record the scanner model, firmware, Python version, operating system,
transports tested, audio soak duration, packet count, sample count, and RTP
reliability counters in the release notes. Do not publish private channel,
recorded audio, or network data.

## 4. Publish reviewed wiki source

If the release changes files under `wiki/`, merge the release-preparation pull
request first, then publish those reviewed files to the separate GitHub Wiki
repository using [Publishing the Wiki](../wiki/Publishing.md).

Verify that the published Home page, sidebar, installation guide, and
troubleshooting guide match the merged repository source before creating the
release tag.

## 5. Tag and publish through release workflows

The `pypi` GitHub environment and PyPI Trusted Publisher must match
`.github/workflows/release.yml`. No long-lived PyPI token is stored in the
repository.

Configure the repository Actions variable `DOCKERHUB_USERNAME` as
`theboyd78`. Configure the repository Actions secret named `DOCKERHUB_TOKEN`
with the Docker Hub publication credential; never record or expose its value in
repository files, commands, logs, or release evidence. Only the publishing job
in `.github/workflows/docker-hub-image.yml` consumes that secret.

For releases that contain the Home Assistant App,
`.github/workflows/home-assistant-app-image.yml` must also be present on the
tagged commit. The App version, package version, and `vVERSION` tag must match.

```bash
git switch main
git pull --ff-only
git status
git tag -a vVERSION -m "sdsctl vVERSION"
git push origin vVERSION
```

The genuine matching release-tag push starts three publication paths:

- the Python release workflow verifies the tag, runs the release checks, builds
  the distributions, and publishes them to PyPI through GitHub OIDC; and
- the Home Assistant App image workflow verifies that the package and App
  versions match the tag, publishes amd64 and aarch64 GHCR images, and creates
  the generic multi-architecture image manifest; and
- the generic Docker Hub workflow verifies the tag exactly matches the package
  version, verifies `sds200.__version__`, and publishes the `linux/amd64` and
  `linux/arm64` image as `theboyd78/sdsctl:VERSION` and
  `theboyd78/sdsctl:latest`.

Wait for all three publication workflows to pass before creating the GitHub
release. Do not create a synthetic release tag for workflow testing: pull
requests, `main` pushes, and manual dispatches already exercise the generic
multi-platform build without authentication or publication.

Before merging or tagging, also review the repository's open code-scanning
alerts. A successful CodeQL workflow means analysis completed, not that no
security findings exist. Resolve relevant findings in code and confirm the new
analysis marks the branch instance fixed; do not dismiss an alert merely to
make the release appear clean. Check the main-branch alert state again after
merge. If any publication path fails, report partial publication explicitly
and hold the GitHub release/Latest promotion until recovery is verified.

## 6. Verify published container images

Before creating the GitHub release, perform read-only public verification of the
generic Docker Hub image:

```bash
docker buildx imagetools inspect theboyd78/sdsctl:VERSION
docker buildx imagetools inspect theboyd78/sdsctl:latest
```

Confirm both references resolve to the newly published release manifest and
that the manifest includes `linux/amd64` and `linux/arm64`. Pull the exact
version without repository-development credentials when host capacity permits.
Do not log in, mutate tags, or publish during verification.

## 7. Verify Home Assistant repository installation

Before creating the GitHub release, validate the public Home Assistant
distribution path on Home Assistant OS.

1. Confirm the tagged amd64 and aarch64 images and generic multi-architecture
   GHCR image were published.
2. Confirm the image can be pulled without repository-development credentials.
3. In Home Assistant, open **Settings > Apps > App store**, open the top-right
   three-dot menu, choose **Repositories**, and add
   `https://github.com/stevenboyd78/sdsctl`.
4. Confirm the **sds200** App appears as repository-managed rather than Local and
   shows the release version and matching documentation.
5. Install or upgrade the repository App, set `scanner_host`, and start it.
6. Confirm the Configuration page renders the translated scanner host, MQTT topic
   prefix, and recording-directory names/descriptions; verify the default
   recording directory resolves below `/media`.
7. Confirm the three manifest-declared, digest-qualified card URLs and the
   digest-qualified `/local/sds200/sds200-cards.js` aggregate URL are available.
   Register or update the complete aggregate URL as one JavaScript Module and
   verify **SDS200 Scanner**, **SDS200
   Display**, and **SDS200 Waterfall** appear in the card picker with working
   graphical editors and read-only rendering. Exercise all five explicit display
   layouts, Auto
   with every supported Screen Kind and both scan fallbacks, all three palettes,
   and both fit modes; confirm viewport fit has no internal overflow at 390-pixel
   phone, 800x480, and 1920x1080 reference sizes. Exercise one and multiple live
   waterfall cards at all three sizes, each bounded density and palette,
   compatible frame-count and explicit elapsed-time history, opt-in pointer,
   touch and keyboard inspection, pause, resume, clear, hidden and removed-card
   cleanup, final-lease release, and App restart recovery. Also verify the three
   individual resource URLs remain
   supported selective-registration paths, that duplicate aggregate/individual
   loading is harmless, and that the App never edits Home Assistant resource
   records. Confirm exactly one running App is required and no private
   Ingress value, URL, credential, or scanner address enters card configuration.
8. Confirm the discovered SDS200 device exposes thirty-eight components, with
   twenty-two default read-only entities, nine disabled-by-default diagnostics,
   four Hold switches, and Previous Channel, Next Channel, and Reconnect Scanner
   buttons. Enable PSI Activity, Weather Mode (Last Reported), Close Call Screen
   (Last Reported), Channel Type (Last Reported), Scanner Mute (Last Reported),
   Scanner Volume (Last Reported), Scanner Squelch (Last Reported), and
   Configured Audio Outputs on the test device. Enable Daemon Started At
   (Last Reported) and verify that the next snapshot after a daemon restart
   shows the new start time. Confirm the same start time after an MQTT or
   scanner reconnect without a daemon restart. Check PSI Activity on after a
   confirmed update, off after update loss with the scanner still connected,
   and unavailable on disconnect. Confirm Close
   Call reports the literal `cc_searching` or `close_call` screen ID and becomes
   unavailable on unqualified screens and disconnect. Check literal Weather mode
   text and unavailable state after leaving the Weather screen or disconnecting.
   Check scanner-reported `Mute` and `Unmute` and its unavailable state after
   disconnecting. Verify the reported volume at zero and a nonzero level. Confirm
   Scanner Squelch starts disabled and preserves reported zero. Check the output count
   with known committed destinations and with an empty configuration. Confirm the optional Site,
   Channel Number, Frequency, Modulation, Service Type, and configured Tone-Out
   Tone A and Tone B sensors follow field availability. Check that Talkgroup ID
   and Unit ID retain literal prefixes and leading zeroes, P25 status and battery
   remain raw, Screen Kind falls back to `unknown`, and zero tones render as
   `Detect` in both entity cards.
9. Exercise all four Hold scopes when meaningful, Previous and Next with a valid
   current channel selection, and Reconnect Scanner. Confirm Home Assistant state
   remains authoritative after each action and the App does not enable the
   generic `<prefix>/commands` request-envelope input.
10. Validate Ingress loading, live scanner state, browser audio, recording, saved
    playback, App restart, and continued single-owner scanner/PSI/RTSP-RTP/control
    behavior.
11. Confirm recordings expected to persist across repository App restart or
    upgrade are still available.
12. Record the Home Assistant OS/Supervisor version and SDS200 firmware used for
    the smoke test in the release evidence.

Do not assume data from a previously staged Local App belongs to the
repository-managed App. Preserve any recordings or configuration needed from
the development installation before replacing it.

## 8. Create the GitHub release

- Create a release from tag `vVERSION`.
- Title it `sdsctl vVERSION — short user-facing summary`, keeping the tag
  exactly `vVERSION`. A maintenance summary should identify the focused fix.
- For a normal versioned release, leave **pre-release** and **draft** unchecked.
- Mark a release as a pre-release only when the version is intentionally being
  published for prerelease testing.
- Use the matching version section of `CHANGELOG.md` as the starting release notes.
- Include links to the included milestone items or named slices, and retain
  deferred work and experimental-support limits from the scope record. Never
  describe a partly delivered milestone as fully released.
- State that the API is alpha and may change before 1.0.
- Include the tested scanner firmware and transports.
- Attach the wheel and source distribution from `dist/` if desired.
- Confirm GitHub marks the newest normal release as **Latest**.
- After the required artifact and installed-release checks pass, complete the
  roadmap's `Released in` links and the milestone-to-release index. A GitHub
  Release page alone does not prove that every required artifact was published.

## 9. Verify the published package

Managed Raspberry Pi display upgrades use the separate
[clean release replacement procedure](managed-display-release-upgrades.md).
Treat the versioned application payload as replaceable, but preserve portable
manifests, protected configuration and identities, recordings, dedicated
browser state, service integration and the stable release selector. Do not
permanently delete the accepted payload until the clean candidate passes its
one-host-at-a-time functional and cold-boot gates.

Install the exact release in a clean environment after the Trusted Publishing workflow succeeds:

```bash
python -m venv /tmp/sds200-release-check
source /tmp/sds200-release-check/bin/activate
python -m pip install --upgrade pip
python -m pip install --no-cache-dir sds200==VERSION
sdsctl --help
sdsctl --version
python -c "import sds200; print(sds200.__version__)"
deactivate
rm -rf /tmp/sds200-release-check
```

Do not reuse or move a tag after PyPI has accepted that version. PyPI
filenames and release versions are immutable.
