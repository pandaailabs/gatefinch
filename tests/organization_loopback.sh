#!/bin/sh
# Run without sudo in an ephemeral Linux user, mount and network namespace.
set -eu
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy
exec unshare --user --map-root-user --mount --propagation private --net --fork -- \
  sh -eu -c '
    ip link set lo up
    hosts=$(mktemp)
    trap "rm -f -- \"\$hosts\"" EXIT
    printf "127.0.0.1 localhost accounts.google.com login.microsoftonline.com\n" > "$hosts"
    mount --bind "$hosts" /etc/hosts
    cmp "$hosts" /etc/hosts
    python3 -B tests/organization_loopback.py "$@"
  ' gatefinch-loopback "$@"
