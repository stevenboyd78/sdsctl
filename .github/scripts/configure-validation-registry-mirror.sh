#!/usr/bin/env bash
set -euo pipefail

if [[ ${GITHUB_ACTIONS:-} != true || ${RUNNER_ENVIRONMENT:-} != github-hosted || ${RUNNER_OS:-} != Linux ]]; then
    echo 'The validation mirror requires a GitHub-hosted Linux runner.' >&2
    exit 1
fi

docker_socket=unix:///var/run/docker.sock
docker_context_host=$(docker context inspect --format '{{(index .Endpoints "docker").Host}}')
if [[ ${DOCKER_HOST:-$docker_context_host} != "$docker_socket" || "$docker_context_host" != "$docker_socket" ]]; then
    echo 'The validation mirror requires the runner-local Docker daemon.' >&2
    exit 1
fi

mirror=https://mirror.gcr.io
daemon_config=/etc/docker/daemon.json
buildx_config=$(mktemp -d "${RUNNER_TEMP:?}/sdsctl-buildx.XXXXXX")

# The Docker daemon pulls the bootstrap and QEMU images. BuildKit resolves the
# Dockerfiles' pinned base separately. Buildx loads this default before setup.
cat > "$buildx_config/buildkitd.default.toml" <<'TOML'
[registry."docker.io"]
mirrors = ["mirror.gcr.io"]
TOML

runner_config=$(sudo mktemp /etc/docker/.sdsctl-validation.XXXXXX)
trap 'sudo rm -f -- "$runner_config"' EXIT
if sudo test -L "$daemon_config" || { sudo test -e "$daemon_config" && ! sudo test -f "$daemon_config"; }; then
    echo 'The runner Docker daemon configuration must be a regular file.' >&2
    exit 1
fi
if sudo test -f "$daemon_config"; then
    sudo cat "$daemon_config"
else
    printf '{}\n'
fi | python3 -c '
import json
import sys


def unique_fields(pairs):
    fields = {}
    for name, value in pairs:
        if name in fields:
            sys.exit("Duplicate field in Docker daemon configuration.")
        fields[name] = value
    return fields


config = json.load(sys.stdin, object_pairs_hook=unique_fields)
if not isinstance(config, dict):
    sys.exit("Expected a JSON object for Docker daemon configuration.")
mirrors = config.get("registry-mirrors", [])
if not isinstance(mirrors, list) or any(not isinstance(entry, str) for entry in mirrors):
    sys.exit("Expected a list of strings for Docker daemon registry mirrors.")
mirror = sys.argv[1]
config["registry-mirrors"] = [mirror, *(entry for entry in mirrors if entry.rstrip("/") != mirror)]
print(json.dumps(config, indent=2, allow_nan=False))
' "$mirror" | sudo tee "$runner_config" > /dev/null

sudo dockerd --validate --config-file "$runner_config"
sudo mv -T -- "$runner_config" "$daemon_config"
sudo systemctl kill --kill-whom=main --signal=HUP docker.service

for attempt in {1..10}; do
    if mirrors=$(docker info --format '{{json .RegistryConfig.Mirrors}}') &&
        jq -e --arg mirror "$mirror" '(.[0] // "") | rtrimstr("/") == $mirror' <<< "$mirrors" > /dev/null; then
        printf 'BUILDX_CONFIG=%s\n' "$buildx_config" >> "${GITHUB_ENV:?}"
        exit 0
    fi
    sleep 1
done
echo 'The runner Docker daemon did not report the configured validation mirror.' >&2
exit 1
