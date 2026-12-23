# Gatefinch

[English](README.md) · [下载](https://github.com/pandaailabs/gatefinch/releases) · [Apache 2.0](LICENSE)

面向团队的自托管 MCP 网关。统一接入工具，按角色授权。增删服务、修改权限都无需重启客户端。

- **推荐用 Sidecar**。它负责浏览器登录、凭据续期和工具检索，Agent 通过 stdio 只看到 5 个工具。
- **也可以直连**。支持 OAuth 的客户端通过 Streamable HTTP 连接 `/mcp`，直接获取已授权工具。
- **内置连接器**支持 [MySQL 和 Redis](examples/dev.yaml)，非生产环境可按需开启写入。[Loki、Elasticsearch 和 OpenSearch](docs/logs.md) 提供只读日志查询。

## 快速开始

在 macOS 或 Linux 上用 Docker Compose 启动本地演示。首次启动会构建镜像。

```sh
git clone https://github.com/pandaailabs/gatefinch.git
cd gatefinch
sh examples/demo/quickstart.sh up
```

把输出的 `mcpServers` 配置加入客户端，或用下面的命令临时接入 Codex。

```sh
demo=$(sh examples/demo/quickstart.sh config --codex-cli) && codex -s read-only -c "$demo"
```

> 查一下工单 OPS-42，根据关联构建找出哪个测试失败了，原因是什么？

构建 `B-17` 中的 `test_cart_total` 预期为 42，实际为 41。退出客户端后执行 `sh examples/demo/quickstart.sh down` 清理。

[团队部署](examples/team/README.md) · [配置与热更新](docs/configuration.zh-CN.md) · [安装与回退](packaging/README.md) · [参与贡献](.github/CONTRIBUTING.md)
