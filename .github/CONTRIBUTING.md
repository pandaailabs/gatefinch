# Contributing

Open a pull request against `main`. Include the change, how you tested it, and any operational risks or rollback steps. Resolve review threads and wait for **Gatefinch CI**. Use synthetic fixtures only.

Run the main checks locally with Rust 1.91 and Python 3.12.

```sh
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --workspace --locked
cargo build --workspace --locked --bins --examples
python3 -B -m unittest discover -s tests -p 'check_*.py'
python3 -B tests/sidecar.py
```

## Releases

Update the workspace version and lockfile in a PR. Once merged, tag the tested commit on `main` with `v` followed by the exact workspace version and push that tag. The [workflow](workflows/ci.yml) repeats the tests, builds the Linux amd64 Gateway and Sidecar and the macOS arm64 Sidecar, tests installation and rollback, and checks dependency notices.

PRs and pushes to `main` produce downloadable artifacts only. A matching version tag on the history of `main` publishes the three archives, installer and SHA-256 checksums to GitHub Releases. A version with a prerelease suffix is marked as a prerelease. Container images remain local builds.
