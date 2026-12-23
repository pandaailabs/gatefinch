#!/bin/sh
# Local demo only. No changes to Docker contexts, global client settings or login stores.
set -eu
umask 077
unset CDPATH
export COMPOSE_DISABLE_ENV_FILE=1
usage() {
    echo "Usage: sh examples/demo/quickstart.sh {up [--image|--bundle]|config [--codex|--codex-cli]|check|developer|guest|down}" >&2
    exit 2
}
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
case "$1/${2-}" in
    up/|up/--image|up/--bundle|config/|config/--codex|config/--codex-cli|check/|developer/|guest/|down/) ;;
    *) usage ;;
esac

cd -P "$(dirname "$0")/../.."
root=$(pwd -P)
if [ "${2-}" = --bundle ]; then
    [ -f trial/image.tar ] && [ -f trial/image.id ] && [ -f SHA256SUMS ] || {
        echo "The trial archive is incomplete. Extract a verified trial copy." >&2
        exit 1
    }
    # A truncated checksum list can still be valid to sha256sum.
    LC_ALL=C awk '
        length($1) != 64 || $1 !~ /^[a-f0-9]+$/ || $0 != $1 "  " $2 ||
        $2 !~ /^[A-Za-z0-9_-][A-Za-z0-9._\/-]*$/ || $2 ~ /(^|\/)\.\.(\/|$)/ ||
        seen[$2]++ { bad=1 }
        END { exit (bad || !seen["trial/image.tar"] || !seen["trial/image.id"]) }
    ' SHA256SUMS || {
        echo "Invalid trial checksums. Extract a verified trial copy." >&2
        exit 1
    }
    if command -v sha256sum >/dev/null; then
        sha256sum -c SHA256SUMS >/dev/null
    elif command -v shasum >/dev/null; then
        shasum -a 256 -c SHA256SUMS >/dev/null
    else
        echo "Install sha256sum or shasum before loading the trial image." >&2
        exit 1
    fi
fi
docker=$(command -v docker) || { echo "Install Docker with the Compose plugin." >&2; exit 1; }
"$docker" compose version >/dev/null || { echo "Docker Compose is unavailable." >&2; exit 1; }
endpoint=${DOCKER_HOST-}
if [ -n "${DOCKER_CONTEXT-}" ] || [ -z "$endpoint" ]; then
    endpoint=$("$docker" context inspect --format '{{.Endpoints.docker.Host}}')
fi
case "$endpoint" in
    unix://*) ;;
    *) echo "Select a local Docker engine with a Unix socket for this demo." >&2; exit 1 ;;
esac
"$docker" info --format '{{.ServerVersion}}' >/dev/null || { echo "Start the local Docker engine." >&2; exit 1; }
project=gatefinch-demo-$(printf '%s' "$root" | cksum | cut -d ' ' -f 1)
compose() {
    "$docker" compose -p "$project" -f "$root/compose.yaml" "$@"
}
start_failed() {
    echo "Compose startup failed. For a bind mount or missing /demo file, put this project in a directory shared with Docker and retry." >&2
    exit "$1"
}

# A second checkout must never take over, switch or stop the first checkout.
ids=$("$docker" ps -aq --filter "label=com.docker.compose.project=$project")
for id in $ids; do
    owner=$("$docker" inspect --format '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}' "$id")
    [ "$owner" = "$root" ] || { echo "This Compose project belongs to another directory." >&2; exit 1; }
done
if [ "$1" = down ]; then
    compose down --timeout 5
    exit
fi
if [ "$1" = up ]; then
    if [ "${2-}" = --image ] || [ "${2-}" = --bundle ]; then
        override="$root/examples/demo/candidate.yaml"
        image=$(compose -f "$override" config --images gateway)
        if [ "${2-}" = --bundle ]; then
            expected=$(cat trial/image.id)
            printf '%s\n' "$expected" | grep -Eq '^sha256:[0-9a-f]{64}$' || exit 1
            # An engine error must not be mistaken for a missing tag.
            existing=$("$docker" image ls --no-trunc --quiet "$image")
            if [ -z "$existing" ]; then
                "$docker" load -i trial/image.tar >&2
            fi
            actual=$("$docker" image inspect "$image" --format '{{.Id}}')
            [ "$expected" = "$actual" ] || {
                echo "Another image uses $image. Choose an isolated local Docker engine." >&2
                exit 1
            }
        fi
        "$docker" image inspect "$image" >/dev/null 2>&1 || {
            echo "Load the verified local $image archive first, or use up without --image to build." >&2
            exit 1
        }
        compose -f "$override" up -d --no-build --wait --wait-timeout 100 >&2 || start_failed "$?"
    else
        compose up -d --build --wait --wait-timeout 100 >&2 || start_failed "$?"
    fi
elif [ -z "$ids" ]; then
    echo "This demo is not running. Start it with sh examples/demo/quickstart.sh up." >&2
    exit 1
fi

# Reuse the exact Python image running the demo. No Docker socket, files,
# credentials or network are made available to the temporary client.
running=$(compose ps --status running --services)
for service in gateway issues builds; do
    printf '%s\n' "$running" | grep -Fxq "$service" || {
        echo "The $service service is offline. Run up again." >&2
        exit 1
    }
    container=$(compose ps -q "$service")
    health=$("$docker" inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$container")
    [ "$health" = healthy ] || {
        echo "The $service service is not ready. Wait for MCP discovery and run check again." >&2
        exit 1
    }
done
issues=$(compose ps -q issues)
python_image=$("$docker" inspect --format '{{.Image}}' "$issues")
client() {
    "$docker" run --rm -i --pull never --network none --read-only --user 65532:65532 \
        "$python_image" python -I -B -u -c "$(cat examples/demo/quickstart.py)" "$@"
}
config() {
    client "$1" "$docker" "$endpoint" "$project" "$root/compose.yaml" </dev/null
}
case "$1" in
    config) config "${2:-json}"; exit ;;
    up|developer|guest)
        compose exec -T gateway sh -eu -c '
            if [ "$1" = up ] && [ -f /tmp/demo/account ]; then exit 0; fi
            umask 077
            file=$(mktemp /tmp/demo/account.XXXXXX)
            printf "%s\n" "$2" > "$file"
            mv "$file" /tmp/demo/account
        ' demo "$1" "$(if [ "$1" = guest ]; then echo guest; else echo developer; fi)" </dev/null
        ;;
esac

# Two private pipes let a real stdio client wait for initialize before tools/list.
work=$(mktemp -d)
trap 'rm -f "$work/in" "$work/out"; rmdir "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkfifo "$work/in" "$work/out"
compose exec -T gateway timeout 45 gatefinch-sidecar --demo /tmp/demo <"$work/in" >"$work/out" &
side=$!
result=0
client check >"$work/in" <"$work/out" || result=$?
wait "$side" || result=1
if [ "$result" -ne 0 ]; then
    echo "Check Docker and the demo services, then rerun quickstart.sh check." >&2
    exit 1
fi
case "$1" in
    up) config json ;;
    guest|developer) echo "Call open_login in your existing MCP client to switch to $1." >&2 ;;
esac
