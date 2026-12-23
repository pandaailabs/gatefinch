#!/bin/sh
# Usage: packaging/build.sh [x86_64-unknown-linux-gnu|aarch64-apple-darwin]
set -eu
cd "$(dirname "$0")/.."
target=${1:-$(rustc -vV | awk '/^host:/ {print $2}')}
case "$target" in
  aarch64-apple-darwin) set -- -p gatefinch-sidecar ;;
  x86_64-unknown-linux-gnu) set -- --workspace --bins --examples ;;
  *) echo "unsupported candidate target" >&2; exit 2 ;;
esac
sep=$(printf '\037')
export CARGO_ENCODED_RUSTFLAGS="--remap-path-prefix=$HOME=/home/builder${sep}--remap-path-prefix=$(pwd)=/build"
cargo build --locked --release --jobs 3 --target "$target" "$@"
