# Gatefinch 本地双身份演示

一台机器运行一个 Gateway 和工单、构建两个独立上游。它们都只监听回环地址。演示数据完全合成，无需真实业务账号。开发者有两个工具，访客只能读工单。

首次使用请从[一张工单的接入指南](quickstart.md)开始。下文提供本机编译、手动配置以及预期答案。需要独立 Gateway 时，可参考[直接接入方式](../../docs/configuration.zh-CN.md#单独使用-gateway)。

已有本地预构建试用包时，按[包内说明](../../packaging/trial.md)启动。制作与自动化验证方法见[验收记录](../../docs/acceptance.md#本地试用包)。

## 在本机运行

在项目根目录准备 Rust 1.91 和 Python 3.10 或更高版本。Linux 还需 pkg-config 和 OpenSSL 开发包。

```sh
cargo build --locked
python3 examples/demo/start.py
```

保留这个终端，复制第一条输出的 `mcpServers` 配置到支持 stdio 的客户端。脚本为本次运行生成绝对路径和独立的临时会话目录。日志写到 stderr，配置 JSON 写到 stdout。按 Ctrl+C 停止进程并清理临时目录。再次运行会重新生成目录，需更新路径。

默认演示身份为开发者。也可以运行 `python3 examples/demo/start.py --account guest` 直接从访客开始。要在同一会话切换，用当前终端输出中 `--demo` 后的路径替换下方的目录，在另一终端执行命令，然后再次调用 `open_login`。

```sh
printf '%s\n' guest > "/path/to/session/account"
```

演示仅供本机开发者验证流程。能够访问演示目录的操作系统用户也能切换账号。团队身份隔离需使用独立的 OIDC 部署。

## 使用 Docker Compose

推荐运行 `sh examples/demo/quickstart.sh up`。脚本按项目目录分别命名 Compose 项目，输出客户端 JSON。使用 `sh examples/demo/quickstart.sh down` 清理。[首次接入指南](quickstart.md)提供 Codex 临时命令行参数、Codex TOML、已加载的镜像及身份切换。

两个示例服务的回环 `GET /ready` 只返回状态码。重启后，使用旧会话访问 `/mcp` 返回 404。新会话完成 `tools/list` 后就绪检查才能返回 204。两个 Python 示例容器通过镜像自带的 Bash 执行 [ready.sh](ready.sh)，仅请求本容器回环上的固定路径。健康检查有 2 秒总超时，读取状态行最多等 1 秒。此检查用于单网关演示，防止旧工具目录掩盖上游重启。它不会发送业务请求或重试写入。

### 手动管理 Compose

以下命令使用固定项目名，仅适合一份副本。请勿与上面的脚本命令混用。

从项目根目录运行以下命令。Compose 中的两个示例服务共享 Gateway 的网络命名空间，没有对外映射端口。Sidecar 由客户端通过 `docker compose exec -T` 启动。

```sh
docker compose up -d --build --wait
docker compose exec -T gateway sh -c 'echo developer > /tmp/demo/account'
```

将 [compose-client.json](compose-client.json) 中的路径替换为项目根目录下 `compose.yaml` 的绝对路径，再注册该 stdio 客户端。先以开发者完成下方两步查询，再运行以下命令选中访客。

```sh
docker compose exec -T gateway sh -c 'echo guest > /tmp/demo/account'
```

在当前客户端调用 `open_login`，确认访客只能查看工单。完成验证后再清理。

```sh
docker compose down
```

## 查询工单与构建

Agent 初始只看到 5 个工具。首次使用可直接从表中的工单搜索开始。演示脚本已在本机选好身份，第一次搜索或 `doctor` 会读取该选择。单独调用 `status` 或 `run` 不会自动登录。首次启动上游可能稍晚于 Gateway，若目录为空，可在 3 秒后执行一次 `doctor` 刷新。

**最短查询路径**　调用一次 `search_capabilities`，参数为 `{"queries":[{"resource":"工单","action":"详情"},{"resource":"构建","action":"失败"}]}`。按 `results` 中的顺序选择工具，分别执行下表的两次 `run`。第二次调用使用第一次返回的构建编号。合并的只有目录搜索。

需要检查登录状态或输入字段时，可分步验证。

| 调用 | 参数 | 开发者预期结果 |
| --- | --- | --- |
| status | `{}` | 未登录，全程无需网络 |
| open_login（仅切换时需要） | `{}` | 载入本机选定身份，清除前一个会话和目录 |
| doctor | `{}` | 验证当前会话并列出可见工具数 2 |
| search_capabilities | `{"resource":"工单","action":"详情"}` | 命中 issues.get，摘要列出必填项 id |
| search_capabilities | `{"name":"issues.get"}` | 输入 schema 要求 id |
| run | `{"name":"issues.get","arguments":{"id":"OPS-42"}}` | 关联构建 B-17 |
| search_capabilities | `{"query":"构建失败","source":"builds"}` | 命中 builds.get |
| run | `{"name":"builds.get","arguments":{"id":"B-17"}}` | unit-tests 失败，预期 42，实际 41 |

访客再次执行最后两步时，搜索结果为空，直接调用返回 denied。工具返回的 `_meta["gatefinch/requestId"]` 可以关联 Gateway 审计。为避免误写，超时后先核验结果，Sidecar 和 Gateway 都不会自动重放。

## 自动验证

```sh
python3 tests/sidecar.py
python3 tests/codex_demo.py
```

第一条从空目录启动临时会话，验证直连和 Sidecar 的权限、目录分页、变更通知、故障隔离和延迟写入。第二条需要支持 MCP 工具调用的 Codex CLI。它使用临时的 Codex 配置，通过 app-server 显式发起 MCP 调用，不发起模型对话。

可以直接在上游配置的 `aliases` 为工具增加多语言关键词。搜索结果默认最多 5 项，精确工具名才返回输入 schema。搜索索引按会话隔离，收到目录变更通知后下一次查询重新发现，最长缓存 60 秒。上游更新不会改变 Sidecar 的 5 个工具定义。

### 验证首次接入脚本

```sh
python3 tests/check_quickstart.py
python3 tests/onboarding.py --image --codex-cli
```

第一条使用模拟协议响应。第二条使用真实本机 Docker、预载候选镜像与两份临时项目，校验客户端配置、首查、身份切换、停止上游与恢复。脚本要求 Python 3.11+ 和 Docker 可挂载的临时目录。可用 `--temp-root` 指定该目录，使用 `--archive` 从已验证的本地源码包解压两份副本。省略 `--image` 会从源码构建两份独立项目。`--codex-cli` 通过临时参数接入 Codex app-server 并检查配置文件未生成。改用 `--codex` 可验证持久化 TOML 格式。省略两者时两份都用脚本客户端。只有自动测试需要宿主机 Python。

### 一次性 Compose 验证

```sh
python3 tests/compose_demo.py --codex
python3 tests/compose_demo.py --codex --image gatefinch:0.0.1-rc.14
```

第一条从源码构建。第二条用于已加载的 Linux amd64 镜像，需预先拉取同平台的 python:3.12-slim-bookworm。脚本使用唯一项目名，结束时只关闭本次创建的项目。去掉 `--codex` 可以独立验证协议客户端。测试不发起模型对话。

人工作业从已安装 Docker 和 MCP 客户端的机器开始，每人使用新目录独立完成 Compose 启动、客户端注册、首次登录和两步查询。从开始阅读说明计时，记录第一次正确查到工单和第二步查到失败步骤的用时，以及遇到的阻碍。两人的首次正确查询均需在 10 分钟内完成。见[独立验收表](../../docs/acceptance.md)。
