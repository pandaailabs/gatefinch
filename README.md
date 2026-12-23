# Gatefinch

**One self-hosted MCP gateway for your team.** Manage tools and permissions in a single Rust process. Agents can connect over Streamable HTTP or use the local stdio Sidecar for browser sign-in, credential renewal and tool discovery.

[中文说明](#中文说明) · [Quickstart](#try-it-locally) · [Downloads](https://github.com/pandaailabs/gatefinch/releases) · [Configuration examples](examples) · [Apache-2.0](LICENSE)

## Try it locally

On macOS or Linux with Docker Compose and a stdio MCP client, clone the repository and start the demo. The first run builds a local image. The demo uses synthetic tickets and builds, and requires no identity provider or database.

```sh
git clone https://github.com/pandaailabs/gatefinch.git
cd gatefinch
sh examples/demo/quickstart.sh up
```

Add the printed `mcpServers` entry to your client. For a temporary Codex CLI session, use this command instead of editing the client configuration.

```sh
demo=$(sh examples/demo/quickstart.sh config --codex-cli) && codex -s read-only -c "$demo"
```

Ask the agent to look up ticket `OPS-42`, follow its linked build and explain which test failed. It should find `B-17` and report that `test_cart_total` expected 42 and got 41.

To try the same request with fewer permissions, run `sh examples/demo/quickstart.sh guest` in another terminal. Ask the agent to call `open_login`, fetch the ticket again and use `run` to call `builds.get`. The guest can read the ticket. The Gateway denies the build request before it reaches the upstream. Exit the client and run `sh examples/demo/quickstart.sh down` to clean up.

## Choose how to connect

| Path | What the client sees | When to use it |
| --- | --- | --- |
| [Sidecar](docs/sidecar.md) | Five tools over stdio, including `search_capabilities` and `run` | Let the Sidecar manage sign-in, refresh and the local catalog. |
| [Gateway](examples/team/README.md) | The caller's authorized tools at `/mcp` | Connect directly when the client already handles OAuth and tool discovery. |

The Gateway checks access on every call. Changes to upstream servers and permissions take effect without restarting clients. If a reload fails, the last valid configuration stays active. Verify the applied revision after revoking access. When a write times out, verify its outcome before retrying.

| Data source | Capabilities |
| --- | --- |
| [Redis and MySQL](examples/dev.yaml) | Scoped reads and opt-in writes in development and test. Production is read-only. |
| [Loki, Elasticsearch and OpenSearch](docs/logs.md) | Read-only queries for configured services with filters and result limits. |
| [Remote MCP servers](examples/remote.yaml) | Connect existing Streamable HTTP servers under separate names and credentials. |

**Release status**  `0.0.1-rc.14` is a release candidate. We tested Keycloak locally. Google Workspace and Microsoft Entra ID have simulated coverage only. Independent onboarding trials are pending. See the [test results and limits](docs/acceptance.md) and [small-model comparison](docs/codex-step-matrix.md).

## 中文说明

Gatefinch 在一个 Rust 进程里聚合远程 MCP 和内置工具。每个数据源有独立的命名空间、凭据、并发和超时限制。目录和调用使用同一套权限规则。

**推荐使用 Sidecar，也可以独立使用 Gateway。** 团队维护一个 Gateway。成员在本机用 stdio 启动 Sidecar，浏览器登录一次，Sidecar 负责保存和轮换续期凭据、恢复会话、缓存授权目录。Agent 客户端只需支持 stdio MCP。Gateway 对每次调用重新授权和审计。

[本地候选包与回退](packaging/README.md) · [当前版 Codex 对照](docs/codex-vocabulary.md) · [Codex 本地模型实测](docs/codex-local.md) · [Codex 新题实测](docs/codex-fresh.md) · [Codex 三方实测](docs/codex-three-way.md) · [两步查询实测](docs/codex-linked.md) · [小模型压力测试](docs/comparison.md) · [验收状态](GOAL.md) · [Apache-2.0](LICENSE)

## 推荐接入 · 本地 Sidecar

已有团队 Gateway 时，按[安装说明](packaging/README.md)准备 Sidecar，将下方的本机路径和 HTTPS 地址替换为实际值。管理员先完成[服务端注册与身份配置](examples/team/README.md)。

```json
{
  "mcpServers": {
    "gatefinch": {
      "command": "/path/to/gatefinch-sidecar",
      "args": ["--gateway", "https://gateway.example.org/mcp"]
    }
  }
}
```

先调用 `doctor` 尝试恢复会话。需要登录时调用 `open_login`，在浏览器完成登录。后续用 `search_capabilities` 找工具、用 `run` 执行。`status` 只读取本地状态。多个客户端同时在线时，为每个客户端指定独立的 [`--profile`](docs/sidecar.md#同时使用两个客户端)。切换身份和续期异常的处理见 [Sidecar 会话说明](docs/sidecar.md)。

### 没有团队环境时，用合成工单试用

如果拿到[本地试用包](packaging/trial.md)，先核对可信的 SHA-256，再进入解压目录运行 `sh demo.sh codex`。其他客户端用 `sh demo.sh up` 查看 JSON。退出后执行 `sh demo.sh down`。包里自带 Linux amd64 镜像，ARM 主机需要 amd64 模拟支持。两种用法都需要本机 Docker Compose。

Gateway 与 Sidecar 是独立的 Rust 程序。演示中额外使用的 Python 容器负责模拟工单、构建服务和检查接入，无需在宿主机安装 Python。团队部署不需要这两个示例服务。

有本机 Docker 和 Compose 插件时，在项目根目录运行以下命令。看到 `Ready` 后按[首次接入指南](examples/demo/quickstart.md)注册客户端，查询工单并切换访客。脚本会生成带本机路径的 JSON。Codex CLI 可以临时接入，退出后无需移除配置。需要保存时可单独输出 TOML。

```sh
sh examples/demo/quickstart.sh up
```

已安装 Rust 和 Python 时，也可以直接运行本机程序。

```sh
cargo build --locked
python3 examples/demo/start.py
```

把脚本生成的配置交给本地 MCP 客户端。直接用 `search_capabilities` 查找工单工具，查询 OPS-42 和关联构建的失败步骤。演示脚本已选好本机身份，切换身份时再用 `open_login`。详见[完整示例、访客切换和 Compose 配置](examples/demo/README.md)。如需验证客户端链路，可直接运行 `python3 tests/sidecar.py`。

## Sidecar 怎样找工具

Sidecar 按当前身份可见的名称、别名和描述做[本地关键词排序](docs/sidecar.md#检索原理)。[开发库示例](examples/dev.yaml)和[日志示例](docs/logs.md)已配置产品名及中英文操作别名。搜索 `MySQL query` 和 `Loki query` 可以区分同名的行查询和日志查询。别名支持热更新。

遇到 `partial: true` 时应重新确认资源和操作。rc.12 对显式声明会写入或有破坏性的工具，只匹配完整名称、别名、来源、操作或明确组合。比如 `MySQL date` 不会推荐 `db.update`。执行前可用 `name` 精确查参数，Gateway 仍会重新鉴权。详见[连接器实测](docs/connector-search.md)。

## 单独使用 Gateway

- 已支持 OAuth 授权码、PKCE 和凭据轮换的客户端，可以直接连接 `https://gateway.example.org/mcp`。管理员先注册该客户端和回调地址，参见[直连契约](examples/team/README.md#客户端契约)。客户端负责登录和续期，通过 `tools/list` 获取获准的业务工具。
- 本地脚本也能直接启动 [Gateway stdio](#本地-stdio-文件演示)。仅本机身份，适用于个人使用和隔离开发。禁止将本地演示身份转发到共享入口。

两条团队路径共享权限和审计。[rc.14 使用操作别名的 Codex 新题](docs/codex-vocabulary.md)中，双方各答对 60/60，Sidecar 首搜 75/75。直连和 Sidecar 中位耗时为 25.16 秒和 30.34 秒。首轮输入相同，Sidecar 总输入多 32.51%，未缓存输入少 6.69%。移除“故障”“报错”“维护人”后回放相同搜索，首搜命中 69/75。实际团队应核对词义后[配置操作别名](docs/sidecar.md#用别名改善搜索)。

原别名与另一批题目的结果单独保留。[rc.14 的 Codex 旧题实测](docs/codex-rc14.md)中，两种入口各答对 60/60。直连和 Sidecar 的中位耗时为 23.68 秒和 28.59 秒。首轮输入相同，Sidecar 总输入多 38.75%，未缓存输入少 11.57%。首搜前五命中 67/75，未达到 90%。[三种流程同题比较](docs/codex-inspect.md)发现，合并搜索与执行容易选错工具，要求额外展示候选则增加轮次。建议保留默认分步流程，根据候选的资源、操作和参数选择工具。

[rc.9 三方实测](docs/codex-three-way.md)使用 200 个合成工具，每条路径都完成 60/60 次任务。直连、Sidecar、FastMCP BM25 的中位耗时分别为 23.77、28.52、37.31 秒。Sidecar 首搜命中 68/75。三条路径的首次输入相同，Sidecar 总输入高于直连。Sidecar 在[四组带别名的本地小模型实验](docs/comparison.md)中首搜前五命中率为 74.67% 至 93.33%。实际 [Codex 对照](docs/codex.md)另外记录了冷启动、登录后和直连的差异。依赖固定工具名的自动化可以直接连接 Gateway。

[rc.14 检索回归](docs/search-rc14.md)修复短词误匹配，例如 `CI` 不再命中 `incidents` 中间的字母。[输入验收](docs/acceptance.md#rc14-首轮输入的判定)按客户端区分。内联工具时比较定义的 token 占用，已经延迟加载时逐题检查首轮输入有无增加。

[rc.14 本地 Codex 与 Qwen3.5-4B](docs/codex-local-vocabulary.md)内联工具定义从 14,400 降到 788 token。直连答对 38/60，Sidecar 答对 40/60，总输入少 71.65%，未缓存输入多 25.65%。首搜命中 43/75，未通过。已延迟加载工具的客户端不能套用这一比例。另见 [rc.13 本地对照](docs/codex-local.md)。

[初始化说明实验](docs/codex-intro.md#省下的输入来自哪里)提示 Codex 按名查参数、一次搜齐两个已知步骤，再逐步调用。20 题中，模型请求从 123 次降至 88 次，含缓存的总输入减少 27.32%，未缓存输入增加 13.01%。[另一次三轮实验](docs/codex-native.md)将短说明版 Sidecar 与直连比较，总输入仍多 4.63%。当前版本保留默认流程。

## 内置工具和外接服务

Gateway 自带三类工具。使用它们只需配置对应的数据源，无需部署额外的 MCP 服务。

| 内置工具 | 数据源 | 示例 |
| --- | --- | --- |
| MySQL | 已有的 MySQL 实例和授权表 | [开发库](examples/dev.yaml) |
| Redis | 已有的 Redis 实例和键前缀 | [开发缓存](examples/dev.yaml) |
| 集中式日志 | Grafana Loki、Elasticsearch、OpenSearch | [查询说明](docs/logs.md) · [Loki](examples/logs.yaml) · [索引查询](examples/indexed-logs.yaml) |

**外接 MCP（Remote MCP）** 需要独立运行的上游服务。Gateway 用 Streamable HTTP 连接它，服务可以在本机或内网。例子见[外接配置](examples/remote.yaml)。本机回环可用 HTTP，其他地址使用 HTTPS。

两类工具都通过 `来源别名.工具名` 调用，统一执行权限、超时、输出限制和审计。按需启用，不要求同时部署。详见[连接器选型和同类项目对比](docs/connectors.md)。

## 集中式日志查询

先调用 `logs.services` 获取可查询的服务，再用 `logs.query` 传入 `{"service":"checkout","level":"ERROR","since_minutes":15}`。返回最近的匹配事件，可用 `trace_id` 继续排查。[配置、字段映射和后端差异](docs/logs.md)涵盖服务范围、只读凭据与返回上限。

## 本地 stdio 文件演示

准备 Rust 1.91 或兼容工具链。Linux 还需安装 pkg-config 和 OpenSSL 开发包。在项目根目录执行以下命令。首次编译时间取决于网络与机器。

```sh
cargo build --locked
export GATEFINCH_LOG_PATH="$PWD/examples/sample.txt"
./target/debug/gatefinch examples/file-demo.yaml --check
./target/debug/gatefinch examples/file-demo.yaml
```

最后一条命令等待 MCP 客户端通过 stdin 发起握手。也可以直接在客户端使用下面的配置，将三个绝对路径换成本机路径。

```json
{
  "mcpServers": {
    "gatefinch": {
      "command": "/path/to/gatefinch/target/debug/gatefinch",
      "args": ["/path/to/gatefinch/examples/file-demo.yaml"],
      "env": {"GATEFINCH_LOG_PATH": "/path/to/gatefinch/examples/sample.txt"}
    }
  }
}
```

调用 `logs.tail`，传入 `{"contains":"WARN","limit":5}`。应得到示例里 B-17 的一条告警。换成真实日志前先完成脱敏。此工具会将匹配行返回给调用者。管理员通过环境变量指定受信的绝对路径，客户端不能指定路径。每次最多扫描末尾 64 KiB，返回 1 到 50 行，每行最多 1024 字符。

## 本机 HTTP 演示

在 macOS 或 Linux 上运行以下命令，端口 0 表示由系统分配临时端口。使用空白环境目录，启动后目录权限为 0700。

```sh
export GATEFINCH_LOG_PATH="$PWD/examples/sample.txt"
demo_root="$(mktemp -d)"
./target/debug/gatefinch examples/demo-http.yaml --demo-http 0 "$demo_root/session"
```

进程仅监听 127.0.0.1。新目录中的 `endpoint` 记录 MCP 地址，`developer.token` 和 `guest.token` 分别用于两个客户端的 Bearer 认证。密钥只在该进程生命周期有效。不要把凭据文件发给 Agent 或提交版本库。演示结束后清理该临时目录。

开发者可用 `logs.tail`，访客目录为空。两个身份拥有独立的 MCP 会话。切换身份后需重新执行 initialize。运行 `python3 tests/http_demo.py` 可自动启动独立演示并验证会话隔离与同一会话撤权。团队入口的模拟联调记录见[部署说明](examples/team/README.md)。

## 开发和测试库

[开发环境示例](examples/dev.yaml) 同时开启两个数据源的读写。可删除不需要的数据源及对应授权。使用专门的开发库账号，权限限定到测试表和 Redis 前缀。在空白测试库准备一张表。

```sql
CREATE TABLE items (id BIGINT PRIMARY KEY, title VARCHAR(200) NOT NULL);
```

由本地进程环境或密钥管理器注入 `GATEFINCH_MYSQL_URL` 和 `GATEFINCH_REDIS_URL`。连接串格式为 `mysql://USER:PASSWORD@HOST:PORT/DATABASE` 和 `rediss://USER:PASSWORD@HOST:PORT/0`。凭据中的特殊字符需进行 URL 编码。回环地址也可使用 `redis://`。非回环地址的 MySQL 默认使用 TLS。连接串不接收查询参数或片段。

```sh
./target/debug/gatefinch examples/dev.yaml --check
./target/debug/gatefinch examples/dev.yaml
```

| 工具 | 示例参数 | 行为 |
| --- | --- | --- |
| db.schema | `{}` | 显示配置允许的表、主键和列 |
| db.query | `{"table":"items","limit":5}` | 可加 key 过滤主键，最多 50 行，单元格返回文本或 null |
| db.insert | `{"table":"items","values":{"id":7,"title":"demo"}}` | 插入一行 |
| db.update | `{"table":"items","key":7,"values":{"title":"done"}}` | 更新一行，禁止更改主键 |
| db.delete | `{"table":"items","key":7}` | 按主键删除一行 |
| cache.set | `{"key":"demo:7","value":"done","ttl_seconds":300}` | 设置或覆盖一个字符串，过期时间 1 到 604800 秒 |
| cache.get | `{"key":"demo:7"}` | 读取字符串前 4096 字节和 TTL |
| cache.ttl | `{"key":"demo:7"}` | 剩余秒数，-1 表示永久，-2 表示不存在 |
| cache.delete | `{"key":"demo:7"}` | 精确删除单个键 |

MySQL 仅使用配置允许的表和列。值通过预处理语句绑定，支持字符串、整数、布尔值和 null。更新与删除要求真实的单列整数或字符主键。触发器和外键级联仍按数据库规则执行。Redis 在服务端核验完整前缀，SET 可能覆盖已有数据。两种连接器均不提供自由 SQL、任意 Redis 命令或批量写入。

写入要同时满足以下条件。

1. 数据源的 `environment` 为 `development`、`test` 或 `staging`。省略时按 `production` 处理。
2. 数据源设置 `write: true`。默认关闭。生产配置声明可写会被拒绝。
3. 角色明确允许该操作，且其他角色没有拒绝它。数据库账号本身也要有相应权限。

环境标签由管理员配置，程序无法判断连接串实际指向的环境。生产请使用只读数据库凭据。远程 MCP 的写能力由管理员导出的工具清单、角色和上游自身管理。

## 子 MCP 和权限热更新

参见 [远程 MCP 示例](examples/remote.yaml)。填写上游 URL、原始工具名列表和授权名。远程地址使用 HTTPS，回环地址可用 HTTP。可选的 `bearer_env` 引用存放上游服务令牌的环境变量。不要把密钥写入 YAML。每个上游单独握手、分页发现、定期刷新，只导出配置列出的工具。新增远程工具需要同步更新导出列表和角色。

| 热更新项 | 行为 |
| --- | --- |
| sources | 可新增、换地址、替换凭据变量名、修改表列和键前缀。设置与 backend 同级的 `enabled: false` 可暂停，保留授权。彻底删除时同步移除角色中的引用 |
| aliases | 给单个工具增减[检索别名](docs/sidecar.md#用别名改善搜索)。目录刷新后原会话即可搜索新词，调用仍使用工具全名 |
| roles | 以 issuer 和 subject 匹配成员。allow 和 deny 均使用精确全名，拒绝优先。当前 stdio 固定使用 local / local |
| backend.write | 可单独关闭内置写工具。已有角色引用仍有效，重新开启前应检查这些授权 |
| timeout_ms | 每源 1 到 120000，默认 10000 |
| max_bytes | 每次成功结果 1024 到 1048576 字节，默认 16384。超限返回结构化缩小范围提示，写操作先查结果 |
| concurrency | 每源 1 到 128，默认 8。满载立即返回限流提示 |

建议先用 `--check` 校验候选文件，再在同一目录原子替换。检查覆盖结构、引用、环境变量和范围，连通性在运行时验证。每 500 毫秒读取一次文件。成功后替换整个版本，并通知客户端目录变化。配置错误或文件消失保留上次成功版本，**错误配置不会撤销旧权限**。应核对 stderr 中的版本和重新列出的工具。现有进程无法感知父进程重新导出的变量值，轮换时可切换至预先注入的另一个变量名或重启。

变更生效后重新授权每个新请求。已交给上游的调用允许完成。客户端可通过同会话的 `notifications/cancelled` 取消等待。超时、取消或断开后不自动重放，先核验写入结果。详见[取消和审计](docs/sidecar.md#取消业务调用)。审计由独立线程写到 stderr，包含请求 ID、签发方、主体、已配置工具名或未发送标识、版本、阶段、尝试次数、耗时和错误分类。队列满时丢弃审计，后续记录通过 dropped 报告丢弃数。

Gateway 访问外部 MCP、日志后端及 OIDC 服务时，目标地址为 `localhost`、`127.0.0.0/8` 或 `::1` 会绕过进程代理。其他地址仍使用现有代理设置。容器里的回环地址属于该容器所在的网络命名空间。[代理验证记录](docs/acceptance.md#rc12-回环与故障验证)包含本机和外部地址的对照。

## 验证

```sh
cargo fmt --all -- --check
cargo test --workspace --locked
cargo clippy --workspace --locked --all-targets -- -D warnings
cargo build --locked
python3 tests/remote.py
python3 tests/timeout_recovery.py
python3 tests/cancellation.py
python3 tests/http_demo.py
python3 tests/sidecar.py
python3 tests/alias_reload.py
```

远程测试使用本地合成 HTTP 上游。推荐使用 `python3 tests/disposable_db.py /path/to/mysql/bin/mysqld`，需本机提供 MySQL 8.4 和 redis-server。脚本自行启动回环临时实例，在 stdio、HTTP 和 Sidecar 上验证读写及生产只读策略，退出时清理临时数据。

数据库集成测试会实际写入和删除数据，只能使用已准备上述表结构的独立临时库和临时 Redis，设置两个连接变量后执行 `GATEFINCH_DISPOSABLE=1 python3 tests/live.py`。
