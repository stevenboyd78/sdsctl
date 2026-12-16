"""Project public resolver diagnostics without printing raw request data."""
from pathlib import Path
import re
import shlex
import sys
from urllib.parse import urlsplit

phase, filename = sys.argv[1:]
if phase not in {"docker", "buildkit", "progress"}:
    raise SystemExit("Unknown trace phase")

HOSTS = {"mirror.gcr.io", "registry-1.docker.io", "registry.docker.io", "auth.docker.io"}
PATH = re.compile(r"/v2/(library/python|moby/buildkit)/(?:blobs|manifests)/(sha256:[0-9a-f]{64})")
BOOTSTRAP = re.compile(r"Trying to pull (?:docker.io/)?moby/buildkit(?:[^ ]*) from (https://\S+)")
MOBY_LAYER = re.compile(r"pulling blob \"?(sha256:[0-9a-f]{64})")
MOBY_COMPLETE = re.compile(r"Downloaded ([0-9a-f]{12}) to tempfile\b")
SIZE = r"[0-9]+(?:\.[0-9]+)?(?:B|kB|MB|GB)"
SECONDS = r"[0-9]+(?:\.[0-9]+)?s"
PROGRESS = re.compile(rf"^#[0-9]+ (sha256:[0-9a-f]{{64}}) ({SIZE}) / ({SIZE})(?: {SECONDS})?( done)?(?:\s|$)")
COMPLETION = re.compile(rf"^#[0-9]+ (sha256:[0-9a-f]{{64}})(?: {SECONDS})? done\s*$")


def log_fields(line):
    try:
        parts = shlex.split(line)
    except ValueError:
        return {}
    return {key: value for key, delimiter, value in (part.partition("=") for part in parts)
            if delimiter}


def endpoint(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
    except ValueError:
        return ["unparsed-registry-endpoint"]
    if parsed.scheme != "https" or parsed.username is not None or parsed.password is not None:
        return ["unparsed-registry-endpoint"]
    if host not in HOSTS:
        return ["other-registry-host"]
    match = PATH.fullmatch(parsed.path)
    return [host, *match.groups()] if match else [host]


def project(line):
    if phase == "progress":
        match = PROGRESS.match(line)
        if match:
            digest, loaded, size, done = match.groups()
            return ["build-progress", digest, loaded, size, "done" if done else "partial"]
        if match := COMPLETION.match(line):
            return ["build-progress-done", match[1]]
        return []
    fields = log_fields(line)
    message = fields.get("msg", "")
    if phase == "docker":
        if match := BOOTSTRAP.match(message):
            return ["bootstrap-endpoint", *endpoint(match[1])]
        if match := MOBY_LAYER.match(message):
            return ["bootstrap-layer", match[1]]
        if match := MOBY_COMPLETE.match(message):
            return ["bootstrap-layer-downloaded", match[1]]
        return []
    event = {
        "do request": "resolver-request",
        "fetch response received": "resolver-response",
        "fetch": "resolver-fetch",
    }.get(message)
    if event is None:
        return []
    result = [event]
    urls = {fields[key] for key in ("url", "request.url") if fields.get(key)}
    if len(urls) == 1:
        result.extend(endpoint(urls.pop()))
    elif urls:
        result.append("ambiguous-registry-endpoint")
    if method := fields.get("request.method"):
        if method in {"GET", "HEAD"}:
            result.append(method)
    if status := re.match(r"[1-5][0-9]{2}\b", fields.get("response.status", "")):
        result.append(status[0])
    if length := fields.get("response.header.content-length"):
        if re.fullmatch(r"[0-9]{1,12}", length):
            result.append(length)
    for name, pattern in (("spanID", r"[0-9a-f]{16}"), ("traceID", r"[0-9a-f]{32}")):
        value = fields.get(name, "")
        if re.fullmatch(pattern, value):
            result.append(f"{name}={value}")
    return result


count = 0
with Path(filename).open(errors="replace") as log:
    for line in log:
        if fields := project(line):
            print(phase, *fields)
            count += 1
            if count == 800:
                raise SystemExit("Trace exceeded its bounded log budget")
print(phase, "records", count)
