#!/bin/sh
# Entry point at the root of the local trial archive.
set -eu
unset CDPATH
cd -P "$(dirname "$0")"
script=examples/demo/quickstart.sh
case "$*" in
    up) exec sh "$script" up --bundle ;;
    codex)
        command -v codex >/dev/null || {
            echo "Codex CLI not found. Use sh demo.sh up with another MCP client." >&2
            exit 1
        }
        sh "$script" up --bundle >/dev/null
        demo=$(sh "$script" config --codex-cli)
        exec codex -s read-only -c "$demo"
        ;;
    check|guest|developer|down|config|"config --codex"|"config --codex-cli")
        exec sh "$script" "$@"
        ;;
    *)
        echo "Usage: sh demo.sh {codex|up|check|guest|developer|config [--codex|--codex-cli]|down}" >&2
        exit 2
        ;;
esac
