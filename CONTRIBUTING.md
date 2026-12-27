# Contributing

Thank you for helping improve `sdsctl`.

The project is hardware-facing alpha software, so contributions should preserve
a clear separation between transport behavior, protocol parsing, scanner state,
and user interfaces.

## Before opening an issue

Search existing issues and review [SUPPORT.md](SUPPORT.md). Include the project
version, Python version, operating system, scanner firmware, connection type,
and a minimal reproduction.

Remove private or location-sensitive information from traces before posting.
Scanner output can contain system names, channel names, IP addresses, and unit
identifiers.

Security vulnerabilities should follow [SECURITY.md](SECURITY.md), not a public
issue.

## Development setup

```bash
git clone https://github.com/stevenboyd78/sdsctl.git
cd sdsctl

python3 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

## Required checks

Run these before submitting a pull request:

```bash
ruff check .
mypy src/sds200
pytest
python scripts/check_docs.py
python -m build
python -m twine check dist/*
```

The automated test suite must run without scanner hardware.

### Conservative selective CI

The ordinary CI workflow classifies each pull request before selecting tests.

- **Documentation only.** Changes confined to `docs/`, `wiki/`, or
  Markdown/reStructuredText files run the Documentation and package job. The
  Python and browser namespace jobs report a short scope check to preserve the
  required check names. Real-Chrome Dashboard, Mimic and Favorites acceptance
  are skipped for these pull requests.
- **Favorites only.** Changes confined to the recognized Favorites source,
  assets, tests, fixtures, and documentation may include an entry in the
  root `CHANGELOG.md`. The Python 3.11–3.15 matrix runs Ruff, MyPy, Favorites
  tests and the shared web boundary tests. The browser namespace jobs report
  their scope checks and the Documentation and package job still runs.
- **Full.** All pushes, manual dispatches, empty or unresolved comparisons,
  and other mixed or unrecognized edits run the complete Python 3.11–3.15
  and browser namespace matrices. Shared runtime, CI, packaging, dependency,
  and configuration changes require this scope.

The Documentation and package job checks links, fonts, the screenshot gallery,
screenshot repeatability and built distributions for every scope. It runs the
Real-Chrome Dashboard and Mimic audits for Full validation and for Favorites
changes outside the four dedicated editor assets (appearance script, profiles
script, workspace stylesheet, and workspace HTML). A change confined to these
assets may also include a root changelog entry and still skip the two shared
audits. All Favorites and Full validation runs retain the separate Real-Chrome
Favorites acceptance job with temporary HTTPS fixtures and a loopback-only
network namespace. The classifier checks both sides of a rename. An unresolved
comparison selects full CI, and a classifier job failure blocks CI.

The selective policy applies only to the ordinary CI workflow. Release and image
validation/publication workflows retain their existing independent gates. Test
the classifier directly with:

```bash
python scripts/classify_ci_changes.py \
  --event pull_request \
  --base <base-commit> \
  --head <head-commit>
```

### Linux browser process-isolation checks

The browser recovery-launch, paused-guard-release, continuation-intent and retained-history
tests use real Linux PID
namespaces with a fictional browser executable. They require a non-root test
user, Linux `pidfd` support, and working `bubblewrap` (`bwrap`). They do not
authenticate to a dashboard or replace real Chromium/display acceptance.

On a compatible Debian/Ubuntu development machine, install `bubblewrap` with
the system package manager. The tests may skip when these platform prerequisites
are unavailable locally. Separate GitHub namespace jobs for Python 3.11–3.15
install `bubblewrap` and require all four modules to execute without skips; a green
result must not depend on silently omitting these checks. Reproduce this gate with:

```bash
namespace_evidence=$(mktemp -d /tmp/sdsctl-namespace-check.XXXXXX)
python scripts/run_browser_namespace_tests.py --report="$namespace_evidence/results.xml"
python scripts/check_browser_namespace_results.py "$namespace_evidence/results.xml"
```

The runner launches two independent pytest processes on the same machine: the
launch, guard-release and continuation-intent modules form one batch, and retained
history forms the other. Every module still runs in full. Both batches must exit
successfully, with no skipped, failed, duplicate or missing-module results, before
the runner publishes the combined report. It preserves individual logs and reports
in the printed evidence directory and never overwrites an earlier report. Leave
`PYTEST_ADDOPTS` unset; hidden selection options are refused.

This scheduling keeps the existing 25-minute CI job limit, with a 23-minute limit
for the two batches together. It does not extend test deadlines or weaken the
namespace prerequisite checks. The separate result check must follow a successful
runner invocation and use that invocation's report.
If namespace creation is blocked by host policy, report the prerequisite failure;
do not disable AppArmor, relax kernel settings, run the tests as root, or bypass
browser sandboxing to make the gate pass. This execution requirement is separate
from the project's coverage-percentage target.

The same namespace-capable job also executes the fixed App native preflight,
operator, original service, recording/recovery and dispatch fixtures on all four
Python versions. A separate JUnit report is checked with
`scripts/check_browser_namespace_results.py --profile native-recording`; skipped,
failed or missing required modules cannot pass. These are disposable local peers
and processes, not scanner or installed Home Assistant acceptance. The fixture
stages the package at the pinned App image's Python 3.14 path even when the test
interpreter is Python 3.11–3.13, without rewriting the fixed command or relaxing
source-origin checks. The overall 25-minute job limit remains unchanged.

The full-suite/coverage jobs remain on `ubuntu-latest`. Its current hosted image
refuses unprivileged `bwrap` UID mapping even after the package is installed, so
the browser namespace and Favorites acceptance jobs use `ubuntu-22.04` and retain
the runner's default security policy. [GitHub's runner
notice](https://github.com/actions/runner-images/issues/14254) schedules brownouts
from 2027-03-23 and removal on 2027-04-17. Qualify a replacement for both jobs
before the first brownout.

## Project structure

- `src/sds200/transport.py`: transport contract and USB serial transport
- `src/sds200/network.py`: UDP transport and network XML datagram handling
- `src/sds200/fallback.py`: ordered control-transport activation and failover
- `src/sds200/audio.py`: control-independent audio lifecycle contracts
- `src/sds200/scanner.py`: model names, aliases, capabilities, and limits
- `src/sds200/commands.py`: typed command objects
- `src/sds200/parser.py`: CR-delimited response parsing
- `src/sds200/xml_protocol.py`: scanner-information XML parsing
- `src/sds200/state.py`: synchronized state and change detection
- `src/sds200/cli.py`: command-line interface
- `tests/`: hardware-independent regression tests
- `examples/`: focused usage examples
- `docs/`: architecture and operational guidance

## Adding protocol support

When adding or changing a scanner command:

1. Preserve the raw protocol response in a trace or sanitized fixture.
2. Add a typed command or response model when practical.
3. Keep transport-specific framing out of high-level command code.
4. Add positive, malformed-response, timeout, and validation tests.
5. Document hardware validation separately from simulated tests.
6. Avoid assuming that USB and UDP return identical framing.

Do not add tests that require a live scanner or a specific LAN.

## Hardware validation

A pull request may include optional manual validation notes:

```text
Scanner: SDS100 / SDS150 / SDS200
Firmware: ...
Python: 3.14.x
Transport: USB / UDP (SDS200 only)
Commands tested: ...
Observed result: ...
```

Sanitize system, department, channel, unit, and network information before
sharing logs publicly.

## Pull requests

Keep pull requests focused. Describe:

- What changed
- Why it changed
- Tests added or updated
- Local check results
- Hardware validation, when applicable
- Compatibility or security implications

Update documentation and `CHANGELOG.md` when behavior or public APIs change.

By participating, you agree to follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
