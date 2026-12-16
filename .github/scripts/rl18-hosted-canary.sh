#!/usr/bin/env bash
set -euo pipefail

if [[ ${GITHUB_ACTIONS:-} != true || ${RUNNER_ENVIRONMENT:-} != github-hosted ||
    ${GITHUB_EVENT_NAME:-} != workflow_dispatch ||
    ${GITHUB_REF:-} != refs/heads/codex/rl18-diagnostic-canary-469 ||
    ${RUNNER_ARCH:-} != X64 || -n ${DOCKER_HOST:-} || -n ${DOCKER_CONTEXT:-} ]]; then
    echo 'This diagnostic requires its dedicated GitHub-hosted amd64 workflow.' >&2
    exit 1
fi

source_head=2a3a8aa5f95251752efe2e13a2f6c87d413bbe7d
source_tree=abaaddf822f086dfb6084524f1ca5b84cfe8a19b
candidate=${GITHUB_WORKSPACE:?}/candidate
tools_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
state_dir=${RUNNER_TEMP:?}/sdsctl-rl18-canary
builder=sdsctl-rl18-canary
container=buildx_buildkit_${builder}0
buildkit_image=moby/buildkit:buildx-stable-1
buildkit_config=sha256:8f17a666aa5457a275573a11207bd7501790b4d73360029c16a7ea499976236e
buildx_checksum=903090816da68f8bc1a2ff5346dd163a5adacfce4548d003c75df42cd47a9bf4

case "$1" in
    prepare)
        test "$(git -C "$candidate" rev-parse HEAD)" = "$source_head"
        test "$(git -C "$candidate" rev-parse 'HEAD^{tree}')" = "$source_tree"
        git_status=$(git -C "$candidate" status --porcelain)
        test -z "$git_status"
        test "$(docker context inspect --format '{{(index .Endpoints "docker").Host}}')" = unix:///var/run/docker.sock
        docker_versions=$(docker version --format '{{.Client.Version}} {{.Client.GitCommit}} {{.Server.Version}} {{.Server.GitCommit}}')
        test "$docker_versions" = '28.0.4 b8034c0 28.0.4 6430e49'
        test "$(docker info --format '{{.Driver}}')" = overlay2
        runtime_versions=$(docker info --format '{{.ContainerdCommit.ID}} {{.RuncCommit.ID}} {{.InitCommit.ID}}')
        test "$runtime_versions" = 'b7a25261e029d68978bbf290df0a62fc819b3c51 v1.5.3-0-g46365c62 de40ad0'
        umask 077
        mkdir -p "$state_dir/docker/cli-plugins"
        export DOCKER_CONFIG="$state_dir/docker"
        printf 'DOCKER_CONFIG=%s\n' "$DOCKER_CONFIG" >> "${GITHUB_ENV:?}"
        curl --disable --no-netrc --proto '=https' --proto-redir '=https' --fail --silent --show-error \
            --location --max-time 60 --max-filesize 68296864 \
            'https://github.com/docker/buildx/releases/download/v0.39.1/buildx-v0.39.1.linux-amd64' \
            --output "$DOCKER_CONFIG/cli-plugins/docker-buildx"
        printf '%s  %s\n' "$buildx_checksum" "$DOCKER_CONFIG/cli-plugins/docker-buildx" | sha256sum --check
        chmod 700 "$DOCKER_CONFIG/cli-plugins/docker-buildx"
        docker buildx version | grep -F 'v0.39.1 334b63fe2bb0f0e89a8fd067704a0d113f57ec25'

        # The hosted VM has preloaded images. Point its daemon at an empty
        # job-owned directory without deleting the original image store.
        cold_root=$(sudo mktemp -d /var/lib/sdsctl-rl18-canary.XXXXXX)
        printf '%s\n' "$cold_root" > "$state_dir/data-root"
        config=/etc/docker/daemon.json
        if sudo test -f "$config"; then
            sudo cat "$config" > "$state_dir/original-daemon.json"
        else
            printf '{}\n' > "$state_dir/original-daemon.json"
        fi
        jq -e --arg root "$cold_root" '. + {"data-root": $root, debug: true}' \
            "$state_dir/original-daemon.json" > "$state_dir/cold-daemon.json"
        sudo dockerd --validate --config-file "$state_dir/cold-daemon.json"
        sudo install -m 0600 "$state_dir/cold-daemon.json" "$config"
        sudo systemctl restart docker.service
        test "$(docker info --format '{{.DockerRootDir}} {{.Driver}} {{.Images}} {{.Containers}}')" = "$cold_root overlay2 0 0"
        volumes=$(docker volume ls --quiet)
        test -z "$volumes"
        systemctl show docker.service --property=MainPID --value > "$state_dir/dockerd-pid"
        echo 'Cold Docker inventory verified: 0 images, 0 containers, 0 volumes.'
        ;;
    measure)
        test "$(systemctl show docker.service --property=MainPID --value)" = "$(cat "$state_dir/dockerd-pid")"
        test "$(docker info --format '{{.DockerRootDir}} {{.Images}} {{.Containers}}')" = "$(cat "$state_dir/data-root") 0 0"
        volumes=$(docker volume ls --quiet)
        test -z "$volumes"
        test -f "${BUILDX_CONFIG:?}/buildkitd.default.toml"
        cp "$BUILDX_CONFIG/buildkitd.default.toml" "$state_dir/candidate-buildkit.toml"
        { printf 'debug = true\n'; cat "$state_dir/candidate-buildkit.toml"; } > "$BUILDX_CONFIG/buildkitd.default.toml"
        start=$(date -u '+%Y-%m-%d %H:%M:%S UTC')
        docker buildx create --name "$builder" --driver docker-container
        bootstrap_status=0
        timeout 120s docker buildx inspect --bootstrap "$builder" > "$state_dir/bootstrap.log" 2>&1 || bootstrap_status=$?
        sudo journalctl --since "$start" --unit docker.service --no-pager --output=cat > "$state_dir/docker.log"
        python3 -B "$tools_dir/rl18-trace-projection.py" docker "$state_dir/docker.log"
        printf 'Docker bootstrap exit: %s\n' "$bootstrap_status"
        test "$bootstrap_status" = 0
        test "$(docker image inspect --format '{{.Id}}' "$buildkit_image")" = "$buildkit_config"
        test "$(docker inspect --format '{{.Image}}' "$container")" = "$buildkit_config"
        docker buildx du --builder "$builder" --format '{{.ID}}' > "$state_dir/content-before.log"
        test ! -s "$state_dir/content-before.log"
        echo 'Fresh BuildKit content inventory verified: no cache records.'
        start=$(date -u --iso-8601=ns)
        cd "$candidate"
        build_status=0
        timeout 600s docker buildx build --builder "$builder" --platform linux/amd64 \
            --file home-assistant/sds200/Dockerfile --pull --no-cache --progress plain \
            --output type=cacheonly --build-arg BUILD_ARCH=amd64 --build-arg BUILD_VERSION=0.34.0 \
            . > "$state_dir/build.log" 2>&1 || build_status=$?
        docker logs --since "$start" "$container" > "$state_dir/buildkit.log" 2>&1
        python3 -B "$tools_dir/rl18-trace-projection.py" buildkit "$state_dir/buildkit.log"
        python3 -B "$tools_dir/rl18-trace-projection.py" progress "$state_dir/build.log"
        printf 'Native cache-only App build exit: %s\n' "$build_status"
        test "$build_status" = 0
        ;;
    cleanup)
        if [[ -n ${BUILDX_CONFIG:-} ]]; then
            if docker buildx inspect "$builder" >/dev/null 2>&1; then
                timeout 30s docker buildx rm "$builder"
            fi
            remaining_containers=$(docker ps -aq --filter "name=^/$container$")
            remaining_volumes=$(docker volume ls --quiet --filter "name=^${container}_state$")
            test -z "$remaining_containers"
            test -z "$remaining_volumes"
            echo 'Diagnostic container and state volume are absent.'
        fi
        ;;
    *) exit 2 ;;
esac
