# Gatefinch

[简体中文](README.zh-CN.md) · [Releases](https://github.com/pandaailabs/gatefinch/releases) · [Apache 2.0](LICENSE)

A self-hosted MCP gateway for teams. Connect your tools once, grant access by role, and change permissions or servers without restarting clients.

- **Sidecar (recommended)** handles browser sign-in, token refresh and tool discovery. Your agent sees five tools over stdio.
- **Direct access** exposes authorized tools over Streamable HTTP at `/mcp` for clients that handle OAuth.
- **Built-in connectors** support [MySQL and Redis](examples/dev.yaml) with opt-in writes outside production, plus read-only [Loki, Elasticsearch and OpenSearch](docs/logs.md).

## Quickstart

On macOS or Linux, start the local demo with Docker Compose. The first run builds the image.

```sh
git clone https://github.com/pandaailabs/gatefinch.git
cd gatefinch
sh examples/demo/quickstart.sh up
```

Add the printed `mcpServers` entry to your MCP client, or start a temporary Codex session.

```sh
demo=$(sh examples/demo/quickstart.sh config --codex-cli) && codex -s read-only -c "$demo"
```

> Look up ticket OPS-42. Follow the linked build and tell me which test failed and why.

Build `B-17` should report that `test_cart_total` expected 42 and got 41. Exit the client and run `sh examples/demo/quickstart.sh down` to clean up.

[Team setup](examples/team/README.md) · [Remote MCP servers](examples/remote.yaml) · [Install and rollback](packaging/README.md) · [Test coverage and limitations](docs/acceptance.md)
