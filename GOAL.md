# Gatefinch · v0.01 GOAL

> One gateway. Only the tools your agent needs.

**状态**　v0.01 方向已确认 · 2026-12-23 · Panda AI Labs / Gatefinch

Gatefinch 是面向自托管研发团队的开源 MCP 网关。首版包含服务端 **Gatefinch Gateway** 和本地客户端 **Gatefinch Sidecar**，下文简称 Gateway 和 Sidecar。

**[开源仓库](https://github.com/pandaailabs/gatefinch) · 0.0.1-rc.14**　 [Compose 演示](examples/demo/quickstart.md)、[团队 Keycloak 登录](examples/team/README.md)、[隔离数据库读写](docs/connector-search.md#从检索到读写)、[跨平台安装与回退](packaging/README.md)已通过。[配置操作别名的 Codex 新题](docs/codex-vocabulary.md)中，直连和 Sidecar 各答对 60/60，Sidecar 首搜前五命中 75/75。首轮输入逐对相同。Sidecar 总输入多 32.51%，未缓存输入少 6.69%。推荐 Sidecar 管理登录和续期，客户端可自行稳定续期、优先考虑耗时的团队可以直连 Gateway。[同版旧题](docs/codex-rc14.md)使用原别名，首搜 67/75，保持未通过。另见 [rc.9 三方对照](docs/codex-three-way.md)。

**本机进展**　[已验证两个平台的候选包](docs/acceptance.md#rc14-依赖声明补全)，[试用与回归](docs/acceptance.md#rc14-试用与回归)采用隔离环境。按[第 6 节修订指标](docs/acceptance.md#rc14-首轮输入的判定)，内联加载比较节省比例，延迟加载比较首轮有无增加。[4B 模型分步说明三轮实测](docs/codex-step-matrix.md)中，直连答对 52/60，Sidecar 答对 42/60，首搜命中 58/75。5 个目标步骤三轮均未命中，只有 2 个步骤在不同轮次间出现命中变化。[同词回放](docs/codex-keyword-replay.md)将模型选词与检索效果分开检查。

**公开后跟踪**　两名独立新用户首次接入、Google Workspace 和 Microsoft Entra ID 隔离租户。首次开源范围包括项目源码、示例、合成回归记录及三个候选二进制包。基础镜像不随首次发布分发。小模型首搜跨题稳定性仍未通过，新题的 Codex 结果仅适用于已测配置。

### 执行清单

完成一项后更新对应的验证记录。第 6 节定义交付标准，第 8 节列出需要持续回归的场景。

- [x] **基础运行时**　单进程、按工具授权、热更新、受控读写、超时禁止自动重放。回归入口见 [Rust 测试](crates/gatefinch-core/tests)、[远程 MCP 测试](tests/remote.py)和[隔离数据库测试](tests/live.py)。
- [x] **内置日志**　[统一查询](docs/logs.md)已通过[单实例](tests/log_live.py)和[三个真实后端同时接入](docs/acceptance.md#rc14-三种日志后端同时接入)验证。Loki 3.7.11、Elasticsearch 8.17.4、OpenSearch Min 2.19.9 使用合成日志，验证直连和 Sidecar 过滤查询、输出预算、原会话撤权、错误配置保留旧权限、故障隔离与地址热更新。租户头、凭据传递和更多错误分类由[本机 HTTP 模拟测试](tests/log_search.py)覆盖。未联调托管租户。
- [x] **M1 · Gateway 入口**　单进程 Streamable HTTP `/mcp` 复用现有 Runtime。演示模式仅限回环，使用独立临时身份。[HTTP 集成测试](tests/http_demo.py)覆盖未登录、跨身份复用会话、猜工具名和原会话撤权。
- [x] **M1 · Sidecar**　[独立 stdio 程序](crates/gatefinch-sidecar/src/main.rs) 只暴露第 3 节的 5 个工具。[端到端测试](tests/sidecar.py)已验证搜索、精确获取 schema、调用、目录失效和身份切换。
- [x] **M1 · 本机演示**　交付[示例上游](examples/demo/upstream.py)、[启动脚本](examples/demo/start.py)、[客户端配置](examples/demo/compose-client.json)和[无模型 Codex 客户端验证](tests/codex_demo.py)。[Codex 接入本地 4B 模型](docs/trial-codex.md)两次完成第 2 节两步查询，验证访客越权到达上游 0 次。
- [x] **M1 · Compose**　[首次接入指南](examples/demo/quickstart.md)提供按目录隔离的启动脚本和客户端配置。全新 Linux 虚拟机从源码构建后执行脚本和 Codex 客户端两步查询。另验证 amd64 候选镜像导出、载入和同一工作流。
- [x] **M1 · 取消后释放并发名额**　[取消测试](tests/cancellation.py)同时暂缓写入和取消通知的确认，直连与 Sidecar 均可继续查询同一上游。发送前取消与发送后结果未知分别测试。
- [ ] **M1 · 新用户计时（发布后跟踪）**　按[验收记录](docs/acceptance.md)记录两位未参与开发者独立完成首次接入和查询的用时。当前 0/2。[源码](docs/experiments/onboarding-rc10.json)和[当前试用包](docs/experiments/trial-onboarding-rc14.json)的自动化用时单独记录。
- [x] **M2 · Keycloak**　[真实服务测试](tests/keycloak_live.py)完成直连和 Sidecar 登录、续期、同会话撤权、访客拒绝和切换账号。[Linux Secret Service](tests/keyring.py)验证重启恢复。模拟测试保留签名、错误声明、PKCE 和强制 401 等故障覆盖。
- [ ] **M2 · 其他身份环境**　[交互式脚本](docs/tenant-test.md)已完成本机模拟，Google Workspace 和 Microsoft Entra ID 需真实隔离租户验证。macOS 默认钥匙串已用候选版和合成账号验证，切换账号后重启只恢复访客，临时条目清理后已复查。
- [x] **M3 · 本地候选包**　Linux amd64 Gateway 镜像和两个平台的 Sidecar 已在本地构建，验证安装、归档校验、回退和 MCP 握手。[安装与回退](packaging/README.md)列出验证条件。
- [x] **M3 · 模型对比（配置操作别名）**　[对比脚本](tests/compare.py)按固定任务记录模型用量。[候选版对比](docs/comparison.md)两组各成功 53/60。Sidecar 初始工具 token 减少 95.30%，总输入减少 87.24%，累计耗时增加 31.9%。首搜 66/75（88%）未达到 90% 目标。独立重跑带别名的 120 条任务后，首次前五 70/75，Sidecar 成功 54/60，直连 53/60，初始工具 token 减少 95.30%，总输入减少 87.84%，累计耗时增加 19.64%。此结果只适用于配置过别名的合成目录。保留直连。
- [ ] **M3 · 小模型首搜稳定性**　rc.3、rc.5、rc.6 的首搜命中率分别为 76%、82.67%、74.67%。[rc.13](docs/codex-local.md)为 44/75。rc.14 的[原说明](docs/codex-local-vocabulary.md)首搜 43/75，[分步说明加别名](docs/codex-step-matrix.md)为 58/75。后者初始工具定义少 94.53%，成功率落后直连 16.67 个百分点，CLI 汇总核对 113/129。首搜、成功率差与 CLI 核对均未通过。[双查询实验](docs/codex-pair-schema.md)与[同一模型的 FastMCP 对照](docs/codex-local-search.md)另列。
- [x] **M3 · rc.6 Codex 补测**　[真实 Codex 回合与开源 FastMCP 搜索对照](docs/codex.md)使用 200 个同权限合成工具。相同 20 题单轮，直连和两组 Sidecar 各 20/20，FastMCP 19/20。预登录 Sidecar 首搜 24/25，冷启动 4/25。不能替代第 6 节三轮验收。
- [x] **M3 · rc.7 Codex 三轮实测**　[评分和用量](docs/codex-paired.md)已记录。两条入口各完成 60/60，直连首次业务调用正确 74/75，Sidecar 正确 75/75。Sidecar 首搜 73/75，两项质量指标通过。
- [x] **M3 · rc.8 两步查询**　[同模型对照](docs/codex-linked.md)在 5 道新题上各跑 3 轮。两版均 15/15，模型轮次从 119 减至 99。未将专项成绩替代整套直连对照。
- [x] **M3 · rc.9 三方对照**　[20 道新题各三轮](docs/codex-three-way.md)，直连、Sidecar、FastMCP BM25 均答对 60/60，无超时。模型发出的 MCP 调用分别为 76、146、675 次。Sidecar 首搜前五命中 68/75，三轮合计 90.67%，第三轮单独为 88%。按合计口径通过质量指标，输入目标保持未通过。
- [x] **M3 · rc.10 新题测量**　[20 题、三轮、120 次真实业务任务](docs/codex-fresh.md)。直连和 Sidecar 的业务成功率和严格答案均为 100%。Sidecar 首搜 68/75，第二轮单独 88%。[旧题回归](docs/experiments/search-regression-rc10.json)中 rc.9 的首搜由 68/75 升至 74/75。旧题提升未在新题中得到同幅度验证。调试版 Gateway 在轮次间重新链接，保留构建差异和逐项复核记录。
- [x] **M3 · 合并只读步骤的成本对照**　[三轮真实模型测试](docs/codex-reads.md)固定程序副本和同一份说明。Sidecar 总输入比同轮直连少 18.5%，但只答对 54/60，直连为 58/60，成功率差距超过 5 个百分点。不启用此实验设置，保留默认分步流程。
- [x] **M3 · 先检查候选再执行的对照**　[三种流程同题比较](docs/codex-inspect.md)中新增检查候选组，直连和 Sidecar 都答对 60/60，Sidecar 首搜仅 53/75，模型请求从默认的 365 轮增至 431 轮。仅完成测量，首搜和输入目标未通过，不启用这份实验说明。
- [x] **M3 · 初始化说明与直连的对照**　[分解输入变化](docs/codex-intro.md#省下的输入来自哪里)核对附带说明前后的 20 对任务。[独立 Rust 实验版三轮测量](docs/codex-native.md)中业务成功率差距通过，首搜和初始输入未通过。仅完成实验。
- [x] **M3 · 本地 Codex 内联测量**　[rc.13 三轮模型对照](docs/codex-local.md)完成 120 次任务和 9 次校准。工具定义占用下降 94.53%。首搜与 CLI 总量核对未达标，保留 26 次中止记录。
- [x] **M3 · 首轮输入分组验收**　[按实际加载方式复算](docs/experiments/codex-criteria-rc14.json)。rc.9 与 rc.10 各 60 对任务首轮相同，3 次校准均未增加输入，首搜均为 68/75。原 80% 降幅只用于内联定义，历史报告仍保留原判定。
- [x] **M3 · 当前版三轮测量**　[rc.14 模型实测](docs/codex-rc14.md)完成 120 个业务任务和 9 次校准，程序和目录摘要与[延迟加载观察](docs/experiments/codex-deferred-rc14.json)一致。另有[内联加载结构检查](docs/experiments/codex-inline-rc14.json)，不代表实际模型用量。
- [x] **M3 · 配置操作别名的 Codex 新题**　[新题三轮实测](docs/codex-vocabulary.md)首搜 75/75、首次业务调用 75/75，两条路径各答对 60/60，零超时。[验收脚本](docs/experiments/codex-vocabulary-acceptance-rc14.json)通过。移除三个别名后[回放同一批查询](docs/experiments/codex-vocabulary-replay-rc14.json)为 69/75。原别名旧题的[模型实测](docs/experiments/codex-acceptance-rc14.json)仍为 67/75，两组独立判定。
- [x] **M3 · 依赖归档与安装复核**　[声明补全](docs/acceptance.md#rc14-依赖声明补全)覆盖 193 份锁定的原始归档。三个可执行文件保持不变。[新试用包](docs/experiments/trial-notices-rc14.json)通过离线镜像导入和两种客户端查询，安装包另做了隔离回退演练。
- [ ] **M3 · 许可及发布范围复核**　[依赖许可策略](deny.toml)已验证 Cargo 锁定依赖。[候选检查](packaging/audit.py)比对 6 份校验和、3 个二进制归档和 4 层镜像。按平台重新生成的 182 份 macOS 与 189 份 Linux 依赖声明和包内文本相符，91 个 Debian 包均能关联版权文件，Gitleaks 8.30.1 扫描可解析的源码和候选包内容未命中。初次开源采用独立 Git 历史，保留依赖许可原文。检查记录仅说明技术核验范围。基础镜像及含镜像的试用包留在本机，单独复核再分发。

**2026-12-23 基线复核**　格式检查、17 个 Rust 测试、Clippy、离线构建及远程 MCP 集成测试通过。Redis 和 MySQL 已在上一轮使用隔离实例验证。本轮未复跑数据库写入测试。

### 2026-12-23 本机验证记录

环境为 macOS arm64，Rust 1.91，rmcp 1.8.0，MCP 2025-06-18。以下数字来自合成数据单次运行，不用于估算生产性能。

| 验证 | 结果 |
| --- | --- |
| 直连与 Sidecar | 两条路径均从 OPS-42 查到 B-17 的失败步骤。访客猜名和撤权后调用在 Gateway 被拒绝。新增第三个上游无需修改客户端 |
| 冷目录搜索 | 同一实例 40 个搜索请求触发 1 次 tools/list，序列化后的目录结果为 584 字节，整组耗时 4.4 毫秒。计数未包含 HTTP 和 SSE 开销。增加至 64 个工具后每轮刷新分 2 页 |
| 纠错和写入 | 1 组显式记录请求 ID 的参数错误，经查询 schema 后修正成功，无自动重放。直连、Sidecar 各触发一次先写后延迟确认的合成请求，上游共记录 2 次写入。关闭构建上游后仍可查工单 |
| Codex CLI 0.177.3 | 隔离 app-server 会话列出 5 个工具，显式调用完成两步查询与访客拒绝。此项未运行模型自主选工具实验 |
| 容器 | Docker Compose 5.1.1 静态检查、Linux arm64 虚拟机源码构建、Linux amd64 候选镜像模拟运行均已通过 |

### 2026-12-23 团队网关直连验证

Rust 19 项测试、Clippy 和格式检查通过。三份团队模板通过配置校验。使用临时 CA、带签名的合成 ID Token 和本机 Realm 测试服务完成登录和令牌兑换，验证无效签名、错误签发方、错误受众、nonce 不匹配、过期、状态重用、资源绑定、续期撤销和会话隔离。Google hd 与 Entra tid 覆盖独立的准入单元测试。此阶段只测模拟服务。后续 Keycloak 与浏览器实测见下方候选复核。

### 2026-12-23 连接器和团队 Sidecar 验证

23 个 Rust 测试、Clippy、格式检查及离线构建通过。三套集中日志后端已使用临时进程和合成数据验证。HTTP 模拟测试按请求 ID 找到越权事件，签发方、主体、已配置工具和零发送次数相符。未记录未注册工具名、查询原文或凭据。

本机临时 TLS 代理和模拟浏览器驱动真实 Sidecar、Gateway 与带签名的测试身份服务。访问凭据过期后，40 个并发搜索只触发一次续期，后续调用沿用 MCP 会话。强制 HTTP 401 后原调用未重放，下一次 doctor 续期一次。原会话撤权生效，切换访客后旧授权被撤销，访问受限工具被拒绝。此项使用 `--session-only`，系统凭据库和真实浏览器另行验证。

### 2026-12-23 rc.1 候选复核

- 26 项 Rust 测试、6 项报告校验、Clippy（拒绝 warning）、格式、锁定依赖构建和离线许可策略检查通过。重跑直连、独立 Sidecar、远程 MCP、模拟 OIDC、日志响应边界及 Codex MCP 客户端。
- 使用新建的 Linux arm64 虚拟机和独立 Docker 引擎。Compose 内运行一个 Gateway 和两个示例上游。Python 与 Codex CLI 0.177.3 均从 OPS-42 查到 B-17 的 unit-tests 失败。切至访客后可读取工单，猜构建工具名被拒。QEMU 执行 Linux amd64 候选镜像，同一组检查再次通过。未在原生 amd64 主机计时。
- Keycloak 26.8.4 使用临时数据库、两个 Realm 和合成用户，Chromium 159 使用临时上下文。两条路径完成授权与续期，错误 Realm 回调被拒，原会话撤权与目录同步两次观测分别为 0.228 和 0.543 秒。上游仅收到 4 次允许调用，越权到达 0 次。错误 Realm 实测时浏览器已拒绝，Sidecar 没有收到客户端回调，180 秒后返回 login_timeout。无新凭据、无额外上游请求。浏览器启动器由测试脚本接管。Linux 另用临时 D-Bus 和 GNOME Keyring，验证 Sidecar 重启恢复与换号后再次恢复。
- Rust 包版本 `0.0.1-rc.1` 对应项目里程碑 v0.01。三个二进制包均使用 SHA-256 清单检查，在临时目录测试拒绝错误校验和、切换、回退、版本探测、initialize 和 tools/list。升级样本使用同一二进制、不同安装说明的两份归档，跨版本兼容性未验证。macOS arm64 使用本机构建，Linux amd64 交叉编译后由 QEMU 执行。镜像以 65532:65532 身份运行。旧版产物仅在本机 target/candidates-rc1。
- [独立故障实验](tests/request_metrics.py)记录 18 次请求，逐条匹配审计。故意注入参数错误、限流、目标不存在、拒绝和超时各 2 次。拒绝上游发送为零。两组参数修正均成功，两次延迟确认写入各发送一次。按身份与工具的[统计](docs/experiments/requests.json)仅涵盖演示用户。
- 模型对比的任务、复验方式及边界见[对比说明](docs/comparison.md)。数字仅描述合成场景。

### 2026-12-23 rc.2 候选复核

- **登录失败快速返回**　[团队回调](crates/gatefinch/src/team/callback.rs)先核对一次性事务和浏览器绑定，向已登记客户端回传受限的 OAuth 错误码，清理事务 Cookie。Sidecar 校验 Host、state、iss 和互斥的成功或失败响应。错误组织和授权取消返回 login_denied，暂时不可用返回 login_unavailable。没有有效回调的情况仍有 180 秒等待上限。两端均需升级。
- **实测**　Keycloak 26.8.4 与 Chromium 159.0.8154.113 运行在本机隔离环境。错误 Realm 由之前的 180 秒等待变为快速拒绝。调试版 Sidecar 与 macOS arm64 候选 Sidecar 分别耗时 0.472 和 0.457 秒，均连接同版本调试构建的 Gateway。直连与 Sidecar 均未获得错误 Realm 的凭据。每轮上游只有 4 次授权请求，原会话撤权和目录同步分别用时 0.551 和 0.327 秒。拒绝后主动重新登录成功。计时只覆盖本机合成身份和自动化浏览器。
- **模拟和回归**　27 项 Rust 测试、格式、Clippy、锁定依赖构建通过。macOS 本机构建和 Linux amd64 候选程序分别用临时签名服务验证错误登录、令牌轮换、账号切换和 401 无重放。错误浏览器、无效状态和混合响应不能消费有效事务。直连、Sidecar、外接服务、Codex、日志边界及 18 条故障审计复测通过。75 步搜索回放仍为 66/75 与 70/75。随后完成 [rc.2 全量复测](docs/experiments/rc2.jsonl)，结果见下节。
- **交付验证**　[跨版本安装测试](tests/install.py)使用真实 rc.1 和 rc.2 归档。macOS arm64 Sidecar、Linux amd64 Gateway 与 Sidecar 均完成旧版、升级、回退、再升级。每个程序核对 4 次版本、二进制和 MCP 握手。Linux 使用隔离的 arm64 虚拟机与 QEMU，未验证原生 amd64 性能。Linux 候选镜像重新导入后，Compose 经独立客户端和 Codex CLI 0.177.3 重跑两步查询、访客拒绝。两平台候选程序各自验证了系统凭据库重启恢复和切换身份。6 份校验和、归档与构建结果比对、镜像内容检查、依赖声明和敏感信息扫描通过。新包在本机 target/candidates，未推送。
- **未验**　两位独立新用户首次接入计时、Google Workspace 与 Entra ID 隔离租户，以及对外发布前的人工权利审核见[验收说明](docs/acceptance.md)。

### 2026-12-23 rc.3 候选复核

- **范围**　[内置连接器选型](docs/connectors.md)区分网关管理工具、服务目录和进程内数据访问。首版内置 MySQL、Redis 和集中日志。日志聚合与 PostgreSQL 仍为候选方向。
- **超时恢复**　rc.2 在单并发下，慢写已超时，HTTP 发送队列仍等响应，后续读取也超时并在超时后才发出。rc.3 在[共用 HTTP 客户端](crates/gatefinch-http-client/src/lib.rs)中关联请求生命周期，发送前拦住过期、取消或缺少标记的工具请求，调用结束后停止等待响应。不能据此断言上游已撤销写入。已发出的写入仍返回结果未知，禁止自动重放。
- **故障回归**　[隔离测试](tests/timeout_recovery.py)设置 350 毫秒超时、1.2 秒延迟响应。直连和 Sidecar 各写一次、立即读取一次。macOS 与 Linux amd64 模拟执行均正确读取，延迟结束后总请求数仍为 4。29 项 Rust 测试、格式、Clippy、直连、Sidecar、日志 HTTP 模拟、远程热更新、18 次故障请求审计、模拟 OIDC 和 macOS 钥匙串验证通过。
- **真实身份服务**　隔离 Keycloak 26.8.4 和 Chromium 159.0.8154.113，通过 macOS 候选 Sidecar 和直连访问本机调试构建的 Gateway。原会话撤权后 0.217 秒目录同步，错误 Realm 0.45 秒拒绝。两条路径验证慢写、上游停服和替换，按 ID 核对 4 次拒绝均未到达上游、2 次超时各发出一次，合计 18 次上游调用。
- **模型**　rc.2 重新推理 120 条带别名任务，直连和 Sidecar 分别成功 53/60、54/60，Sidecar 首搜命中 70/75，总输入减少 87.84%，累计用时增加 19.11%。rc.3 在 75 个步骤上回放搜索，原始目录命中 66，配置别名命中 70。回放未重新调用模型。
- **交付**　macOS arm64 Sidecar、Linux amd64 Gateway 和 Sidecar 均验证 rc.2 → rc.3 → rc.2 → rc.3 各版本的校验、安装及握手。Linux 使用隔离虚拟机与 QEMU。导出再导入的候选镜像通过 Compose 协议客户端与 Codex CLI 0.177.3 两步查询、切换账号和访客拒绝。校验了 6 个交付文件、镜像层和依赖声明，许可检查通过，Gitleaks 在指定扫描范围内无发现。生成[本地源码试用包](docs/acceptance.md)，未对外发布。两位新用户、两个云端隔离租户及人工权利复核仍待验。

### 2026-12-23 rc.4 会话与独立直连复核

- **会话切换**　rc.3 合成慢写期间切换账号，原请求等到 125 秒调用上限才结束。rc.4 的[会话管理](crates/gatefinch-sidecar/src/session.rs)在切换开始时结束旧请求的本地等待，返回 identity_changed。旧写入结果仍须核实。登录期间阻止新调用留给后续账号执行。
- **模拟故障**　[已写入后返回 401](tests/session_recovery.py)，两平台均确认只写一次。后续 40 个搜索只续期一次，保持同一会话。第二次慢写时切换，macOS arm64 与 QEMU Linux amd64 的旧请求分别在 0.059 和 0.076 秒内结束。暂停浏览器期间三次请求被拒。[凭据库测试](tests/keyring.py)在 macOS 实测模拟续期响应丢失、16 个并发请求、重启后不重放、主动登录恢复。多个进程同时使用相同持久凭据未验。
- **身份服务**　隔离 Keycloak 和 Chrome 实测直连与 macOS 候选 Sidecar，18 次上游调用，4 次权限拒绝均无发送，2 次超时各一次发送，目录同步 0.319 秒。[Google 与 Entra](tests/cloud_claims.py)各 6 例本地签名测试经过真实令牌校验代码，端点由测试提供。两家云端登录未实测。
- **连接器与请求**　rc.3 上的[隔离数据库测试](tests/disposable_db.py)使用 MySQL 8.4.10、Redis 7.2.4，覆盖 stdio、直连与 Sidecar，生产只读时旧会话 5 种写操作全部拒绝。rc.4 未改连接器。[故障统计](docs/comparison.md)覆盖 26 次合成业务请求，区分授权、传输和上游工具失败。
- **模型外推限制**　[新题 120 条记录](docs/experiments/rc3-holdout.jsonl)来自 rc.3 完整模型推理。初始工具 token 减少 95.30%，总输入减少 80.63%，首搜 57/75，直连与 Sidecar 成功 54/60 和 45/60。rc.4 回放得到相同排名，未重新推理。保持原验收线，继续跟踪新题差距。
- **交付回归**　29 项 Rust 测试通过，另一个需要本机 TLS 服务的测试由 cloud_claims.py 分别以 Google、Entra 模拟配置运行。格式检查、Clippy、许可检查通过。三个二进制包验证 rc.3 → rc.4 → rc.3 → rc.4，四次均核对版本和 MCP 握手。导出再导入的 Linux 镜像在隔离 QEMU 环境通过 Compose 客户端及 Codex CLI 0.177.3 双身份工作流。

### 2026-12-23 rc.5 检索与接入复核

- **检索**　[搜索规则](docs/sidecar.md)优先完整匹配，补充授权范围内的同分排序、中文复合词处理和提示。对 rc.2 与 rc.3 的 150 个预期步骤，先用 rc.4 Sidecar 重现每步原始排名，再用 rc.5 回放。第一组仍命中 70/75，第二组从 57/75 提高到 63/75。新增 6 个命中，原有命中未丢失。未进行的搜索仍计为未命中。回放只验证排序。
- **接口**　32 项 Rust 测试通过，格式和 Clippy 检查通过。另由 cloud_claims.py 以模拟端点分别执行 Google 和 Entra 的本地签名测试。HTTP 直连、Sidecar、Codex、上游热更新、超时、日志模拟和 26 条故障统计通过。40 次搜索触发一页目录，584 字节，耗时 6.9 毫秒。
- **身份**　隔离 Keycloak 与 Chrome 实测，撤权后原双会话拒绝，目录同步 0.123 秒。18 次上游请求，4 次拒绝均未发送，2 次写入超时均只发送一次。切换期间的旧请求在 macOS 与 QEMU Linux amd64 模拟故障测试中分别用时 0.059 和 0.066 秒。macOS 临时凭据项清理已验证。
- **交付**　三个二进制包完成 rc.4 → rc.5 → rc.4 → rc.5，验证了错误校验和被拒、版本一致和 MCP 握手。隔离 Linux 虚拟机用 QEMU 验证 amd64 程序。候选镜像从本地归档重新导入，Compose 脚本和 Codex 0.177.3 两步查询、切换和访客拒绝通过。镜像中 13 个链接和 1 份 Debian alternatives 文本记录带有 .gz 后缀，首次扫描报解压错误。补扫链接目标字符串及文本后，Gitleaks 未命中。6 个校验和、182 与 189 项依赖声明和镜像内 91 个系统包的版权文件通过比对，独立权利审核待办。
- **独立模型实验**　[第三套题](docs/comparison.md#rc5-独立新题)每种模式 20 题各 3 轮。直连成功 54/60，Sidecar 成功 48/60，首搜前五 62/75。初始工具 token 减少 94.59%，总输入减少 86.20%，累计用时增加 10.31%。`python3 tests/report.py docs/experiments/rc5-transfer.jsonl --check` 应返回 1。继续处理遗漏动作、误用返回值和混淆关联步骤。

### 2026-12-23 rc.6 检索与跨平台验证

- **搜索与权限**　[Sidecar](docs/sidecar.md)新增可选的 `resource` 和 `action`，保留 `query`、`source`、`name` 和原有五工具。摘要仅附带有界的必填字段名，默认值和示例不随摘要返回。换号、撤权后按结构化字段搜索也无法找回旧工具。40 个并发搜索只取一页目录，584 字节，实测 21.7 毫秒。
- **接口与故障**　35 项 Rust 测试通过，格式、Clippy 和依赖许可检查通过。临时 TLS 服务另跑 Google 和 Entra 各 6 个本地签名用例。HTTP、Sidecar、Codex app-server、子 MCP 热更新、写入超时和模拟日志回归通过。[26 次故障混合请求](docs/experiments/requests-rc6.json)核对 26 条审计，2 次拒绝均未发往上游。两条路径各 1 次慢写确认超时，上游共记录 2 次写入。未重测独立数据库和日志服务。
- **安装**　macOS arm64 Sidecar、Linux amd64 Gateway 和 Sidecar 分别通过校验和拒绝、rc.5 → rc.6 → rc.5 → rc.6 及四次 MCP 握手。Linux 运行在隔离 Debian 虚拟机内，使用 QEMU 执行 amd64 程序。
- **登录与隔离**　隔离 Keycloak、Chrome 和 macOS 钥匙串实测通过。原双会话在授权变更后都拒绝访问，目录同步用时 0.524 秒。18 次上游调用、4 次授权拒绝零转发、2 次写入确认超时，错误登录 0.509 秒内返回拒绝，重新登录成功。Linux amd64 另跑模拟 OIDC 和会话恢复。候选镜像保存、删除、重载后，Compose 脚本与 Codex app-server 客户端按固定顺序完成查询、切换账号和访客拒绝。
- **小模型压力测试**　Qwen3.5-4B 的 120 次模型任务采用[固定的第四套题](docs/comparison.md)，参数与用量完整。直连 48/60，Sidecar 50/60，首搜 56/75，初始工具 token 减少 94.29%，总输入减少 85.85%，累计耗时增加 22.44%。[按任务复算](tests/diagnose.py)发现直连和 Sidecar 将终值误作后续编号的次数分别为 36 和 6。不可据此推断其他 Agent 的选择表现。

- **实际 Codex**　[三路 60 条记录](docs/experiments/codex-rc6.jsonl)和[预登录 20 条记录](docs/experiments/codex-rc6-prelogin.jsonl)使用 Codex CLI 0.177.3、`gpt-6.3-astra` 低推理等级。直连、Sidecar 冷启动、Sidecar 预登录、FastMCP BM25 的模型 MCP 调用次数分别为 25、91、51、224。预登录组另有客户端主动登录 20 次。直连 P50 为 23.68 秒，预登录 Sidecar 为 27.99 秒。[同词回放](docs/experiments/codex-rc6-replay.json)独立统计别名影响。后续优先减少首次登录前的失败搜索，补测中文复合词与别名，保留独立直连。
- **本地候选**　6 份校验和、3 个程序归档、4 层镜像及 91 个 Debian 包的版权文件通过检查。macOS 与 Linux 依赖声明分别为 182、189 项。当前阶段只做本地验收，公开权利审查仍待完成。

### 2026-12-23 rc.7 本机验收

- **M1 演示和权限**　[首次搜索](tests/sidecar.py)可载入开发者在本机预选的演示身份。只调用状态或业务工具不会自动选择身份。修改文件不会在原会话切换身份。40 次并发搜索共发出一次目录请求，结果序列化后 584 字节，整组耗时 6.1 毫秒。直连与 Sidecar 完成工单到构建查询、访客拒绝、原会话撤权和第三个上游热更。未用脚本耗时替代两名新用户的计时。
- **M1 兼容和故障**　关闭已确认的 HTTP 会话返回 204，通知仍返回 202，旧会话访问返回 404。[故障样本](docs/experiments/requests-rc7.json)人为包含拒绝和故障。26 次请求中成功 8 次，按请求 30.77%，按两个身份等权 38.64%。修正参数后成功 2/2，重复原参数失败 2 次。两条路径写入后各超时一次，上游共执行两次。远程 MCP 的分页、替换、移除和停服隔离通过。
- **连接器**　[一次性数据库](tests/disposable_db.py)实测 Redis 7.2.4 和 MySQL 8.4.13，验证本地 stdio、HTTP 和 Sidecar 的开发测试读写、访客拒绝和生产只读策略。数据库仅使用隔离数据。日志连接器本轮复测模拟 HTTP，实际日志实例沿用此前隔离记录。
- **M2 团队登录**　隔离 Keycloak 26.8.4 与 Chrome 159 登录、切换、续期、拒绝和撤权通过。授权变更后两个原会话都被拒绝，目录同步 0.121 秒。4 次拒绝均有审计，上游收到 0 次。macOS 钥匙串临时条目已清理。Google Workspace、Entra ID 各 6 个本地签名用例通过，云租户仍未验证。
- **M3 交付物**　36 项 Rust 测试、格式检查、Clippy 和锁定依赖许可检查通过。默认忽略的云身份用例另跑本机签名测试。macOS arm64 Sidecar、Linux amd64 Gateway 和 Sidecar 分别验证 rc.6 → rc.7 → rc.6 → rc.7，每步完成 MCP 握手。Linux 在隔离 Debian 虚拟机内以 QEMU 执行 amd64 程序。导出镜像后移除并重新导入，Compose 使用该镜像通过脚本和 Codex 客户端的查询、切换和访客拒绝。检查了 6 份校验和、3 个程序归档、4 层镜像、91 个 Debian 包和两平台依赖声明。独立权利审核仍待进行。
- **M3 Codex**　[120 次任务和 9 次校准](docs/experiments/codex-rc7.jsonl)逐题对齐 CLI 计数。直连、Sidecar 分别使用 272、385 个模型轮次，76、152 次 MCP 调用。Sidecar 总输入比直连多 39.8%，未缓存输入变化 -7.5%。本机实测中位耗时分别为 24.57、28.62 秒。复放[此前的 50 条搜索词](docs/experiments/codex-rc7-previous-replay.json)，有别名时 Sidecar 命中 48 条，FastMCP BM25 命中 14 条。回放只验证检索，竞品的端到端成绩见 rc.6。

### 2026-12-23 rc.8 本机验收

- **M1 两步查询**　[Sidecar 五工具](docs/sidecar.md)保留单次搜索，新增同一授权目录上的两组独立查询。工单和构建可以一次查齐候选，再分别执行。直连、Sidecar、本机 Codex 客户端和 Compose 候选镜像通过查询与访客拒绝。40 次并发搜索触发一页目录，584 字节，本次共 17.9 毫秒。合并搜索没有触发业务请求。新上游、撤权、换身份、分页、超时不重放与故障隔离通过。
- **M2 跨进程恢复**　rc.7 在本机复现第二个客户端续期导致第一个请求失败。rc.8 用[进程锁](crates/gatefinch-sidecar/src/team/lease.rs)协调同一配置，用 `--profile` 支持独立登录。macOS 钥匙串和 Linux 独立 Secret Service [实测](tests/keyring.py)均验证冲突时 4 种操作零发送、强制退出后可恢复、开发者与访客独立登录、续期响应丢失不重放。两项临时钥匙串记录已复查清理。真实隔离 Keycloak 和 Chrome 登录通过，目录在 0.548 秒内同步，4 次拒绝均有审计且未发到上游。Google 和 Entra 各 6 个本地签名回归通过，未接入真实租户。
- **第 8 节计数**　[团队身份和上游服务](docs/experiments/identity-rc8.json)使用本地签名服务与合成账号。4 次用户登录、4 页用户目录、2 次本地成对检索和 8 次业务请求分开统计。6 次通过、2 次授权拒绝，按请求和身份等权均为 75%。上游服务身份单独读取 1 页目录，仅收到 4 次详情和 2 次历史调用。[26 次故障请求](docs/experiments/requests-rc8.json)另含 2 次超时，上游只写入 2 次。改参纠正成功 2/2，原样重试失败 2 次。
- **M3 交付物**　40 项 Rust 测试、格式、Clippy、依赖许可检查通过。Linux amd64 Gateway、Sidecar 和 macOS arm64 Sidecar 各验证 rc.7 → rc.8 → rc.7 → rc.8、校验和拒绝与每步 MCP 握手。Linux 使用隔离 Debian 虚拟机与 QEMU。镜像导出、移除、重载并使用 Compose 验证。检查了 6 个校验和、3 个程序归档、4 层镜像、91 个 Debian 包及 182 / 189 份平台依赖声明。数据库沿用 rc.7 隔离实测，集中日志本次跑模拟 HTTP。未对外发布。
- **检索回放**　复用 rc.7 的 75 条查询，中文多字别名可匹配复合词的中间部分。[回放](docs/experiments/codex-rc8-previous-replay.json)有别名时从 73/75 到 75/75，关闭别名为 69/75。该组参与了问题定位，仅作回归验证。
- **M3 两步查询**　[30 次真实 Codex 任务](docs/experiments/codex-rc8-linked.jsonl)中两版分别成功 15/15，首次业务正确 30/30。rc.8 每题用一次成对搜索，业务照常逐次调用。总输入降低 17.0%，未缓存输入增加 8.3%，P50 从 36.63 秒降至 33.00 秒。不能推断单步收益、初始工具定义节省或费用下降。

### 2026-12-23 rc.8 接入和检索复核

- **M1 接入**　[启动脚本](examples/demo/quickstart.sh)通过临时 Sidecar 验证握手、五工具和授权目录，不提前调用工单或构建。预载镜像后从两份临时项目运行[自动验收](tests/onboarding.py)。脚本和 Codex app-server 从启动到首次正确查询分别为 7.49、8.06 秒，校验构建号、失败步骤与具体数值，访客调用被拒绝。已验证并行项目隔离、停止单个上游与恢复。详见[计时口径与初次记录](docs/acceptance.md)。未替代两名新用户。
- **M3 竞品复核**　[按题型复算](docs/codex.md#哪些任务少了调用)显示 rc.6 已登录 Sidecar 和 FastMCP 在 5 道关联题中均答对，分别调用 21、110 次。用 rc.8 [回放 FastMCP 组的 25 条首搜词](docs/experiments/codex-rc8-rc6-replay.json)，开启和关闭别名分别命中 23、22 条，FastMCP 均为 9 条。[两步题的检索回放](docs/experiments/codex-rc8-linked-replay.json)单列。没有新增竞品模型回合，不推断网关整体排名。

### 2026-12-23 rc.9 显式取消与客户端复核

- **M1 取消**　rc.8 在客户端明确取消已发出的慢写后，单并发来源仍会拒绝下一次读取。第一版修复释放了执行名额，但若上游延迟 3 秒确认取消通知，传输仍会让读请求等待约 3 秒。rc.9 对请求执行和通知发送分别处理，后者每个 HTTP 传输最多并发 16 个、每个最多等 1 秒。取消通知只使用下一跳会话与请求编号，丢弃客户端原始原因。已发送的写入不保证撤销，必须核验结果。
- **M1 复测**　[三轮记录](docs/experiments/cancellation-rc9.json)使用 macOS debug Gateway 和 release Sidecar。6 个有意取消的写入均只派发 1 次，6 条通知与对应上游请求匹配，后续读取均早于两种确认。不同会话、错误编号和迟到的取消均未影响其他请求。40 次并发搜索触发一页目录，584 字节，整组 7.1 毫秒。原会话撤权、同名隔离、分页、切换身份、第三个上游、超时和故障隔离通过。
- **M2 登录**　隔离 Keycloak 26.8.4 和 Chromium 159 复测成功。直连与 Sidecar 撤权后目录 0.233 秒同步，4 次拒绝有审计，越权上游调用为 0。macOS 临时钥匙串测试完成并清理。Google Workspace 与 Entra 各 6 个签名声明用例使用模拟服务，缺真实隔离租户。Linux Secret Service 沿用 rc.8 验证。
- **第 8 节计数**　[身份计数](docs/experiments/identity-rc9.json)记录 4 次用户登录、4 页用户目录、8 次业务调用，按请求和按身份等权成功率均 75%。上游服务凭据只收到 1 页目录和 6 次授权业务调用。[故障用例](docs/experiments/requests-rc9.json)保留 26 次请求，2 次超时各只写入一次，2 次改参成功，2 次原样重试失败。取消专项单列，不混入超时分母。
- **连接器**　本机隔离 MySQL 8.4.13.1 和 Redis 7.2.4 在 stdio、直连 HTTP 和 Sidecar 上完成受控读写与生产策略只读回归。日志本次只运行 HTTP 模拟查询，三个真实日志服务的隔离验证见此前记录。
- **M3 首轮输入**　[本机检查](docs/experiments/codex-discovery-rc9.json)使用同一 Codex CLI 0.177.3，每次清空临时配置并复用相同路径。不接 MCP、直连、Sidecar、FastMCP 的首轮工具定义相同，主动发现后分别逐名核对 0、200、5、2 个工具。固定回环响应只验证客户端行为，本轮没有新增真实模型请求。不能由该检查推断节省 80%。
- **M3 交付物**　43 项 Rust 测试、Clippy、格式和 cargo-deny 通过。macOS arm64 Sidecar 及 Linux amd64 Gateway、Sidecar 各通过 [rc.8 → rc.9 → rc.8 → rc.9](packaging/README.md) 和每次安装的 MCP 握手。从归档解压的 Linux 程序另通过[两种入口的取消测试](docs/experiments/cancellation-linux-rc9.json)。Linux 使用隔离 Debian 虚拟机与 QEMU。镜像导出、重载、Compose 两步查询及访客拒绝通过。6 个校验和、3 个程序归档、4 层镜像、91 个 Debian 包、182 / 189 份依赖声明及敏感信息复查通过。独立权利审核未完成，未发布。

### 2026-12-23 rc.9 补充验收

- **M1 安装**　[源码包自动化计时](docs/experiments/onboarding-rc9.json)使用已加载的 Linux amd64 候选镜像。stdio 和 Codex app-server 各从独立副本启动，首次获取工单用时 5.47 和 7.36 秒。未计镜像下载、人工阅读和配置，独立新用户 0/2。
- **第 8 节目录**　[屏蔽目录通知](docs/experiments/catalog-expiry-rc9.json)后旧会话仍列出已撤权工具，直连和 Sidecar 实际调用均被拒绝，越权派发 0 次。从发起重载到拒绝并重新搜索共 0.433 秒。另一实例在自然过期后按需刷新，冷启动与过期后各 40 次并发搜索都只触发一轮 2 页，响应 JSON 分别共 9,112、8,918 字节。跨版本翻页未返回部分目录，空目录未缓存。复现见[目录测试](tests/catalog_recovery.py)。
- **M2 登录**　[本机演练](docs/experiments/tenant-loopback-rc9.json)使用临时签名服务和模拟浏览器。原会话续期、撤权和切换账号均通过，撤权到目录同步 0.446 秒，核对 18 次上游调用和 4 条未派发的拒绝审计。Google 与 Entra 注册参数各经 6 个本地签名声明用例复核。未连接云租户，不能用这次演练替代两个提供方的独立验证。
- **M3 实际 Codex**　[180 次业务任务与 12 次校准](docs/experiments/codex-rc9-three.jsonl)完整核对用量，三条路径在 60 组同题上的首次输入相同。直连与 Sidecar 分别用了 255 和 371 轮模型调用。Sidecar 总输入增加 43.9%，未缓存输入减少 6.6%。15 次两步任务均一次搜到两步工具。首搜的 7 次漏查集中在 3 道题，单独记录[同词回放](docs/experiments/codex-rc9-three-replay.json)。首轮输入增量均为 6，80% 目标仍无证据，验收命令保持非零退出。

### 2026-12-23 rc.10 验证记录

- **M1 演示**　Linux amd64 镜像导出后重新载入，镜像 ID 一致。Compose 的 stdio 和 Codex app-server 在开发者角色下完成工单到构建查询，访客只能查询工单。[已缓存镜像、新目录的自动化计时](docs/experiments/onboarding-rc10.json)中首次工单响应分别为 5.95、7.51 秒。此项不含人工配置、阅读和下载时间，人工样本仍为 0/2。
- **M1 与第 8 节**　[无目录通知测试](docs/experiments/catalog-expiry-rc10.json)的 40 次并发搜索只触发一轮两页发现，原会话拒绝并重新搜索用时 0.471 秒。越权派发 0 次。直连和 Sidecar 在 [macOS](docs/experiments/cancellation-rc10.json) 及 [Linux](docs/experiments/cancellation-linux-rc10.json) 均在取消确认前恢复同来源读取，每次只写一次。[26 次合成请求](docs/experiments/requests-rc10.json)含 2 次超时且没有重放，2 次修正参数后均成功。[用户和服务账号计数](docs/experiments/identity-rc10.json)分别核对了 8 次用户业务请求和 6 次上游派发。
- **M2**　Keycloak 隔离 realm 和 Chromium 完成登录、续期、访客切换、拒绝后重新登录，原会话撤权到目录同步 0.519 秒，确认 18 次上游请求和 4 条零派发拒绝。macOS 临时钥匙串条目已清除。Google、Entra 各通过 6 个本地签名用例，另有[模拟登录](docs/experiments/tenant-loopback-rc10.json)，未访问云端租户。隔离 Redis 7.2.4 和 MySQL 8.4 的开发测试读写、生产只读、访客拒绝、非法配置保留旧版本均通过。日志使用回环 HTTP 模拟复测，真实日志引擎结果沿用前次记录。
- **M3 模型**　[真实 Codex 记录](docs/experiments/codex-rc10.jsonl)含 120 次业务任务和 9 次校准，调用 76/145 次，中位耗时 23.99/28.61 秒。Sidecar 总输入增加 42.3%，未缓存输入减少 12.5%。第 3 轮前 cargo test 重新链接同版本 debug Gateway，结束时二进制校验失配。两份程序各自[复核了 200 个工具并回放全部 221 次 MCP 调用](docs/experiments/codex-fixture-rc10.json)，业务值和首搜候选均一致。每轮两组使用同一份构建，时间比较仍保留此限制。
- **M3 候选包**　46 项 Rust 测试、38 项离线 Python 检查、格式、Clippy 和依赖许可检查通过。系统声明测试由独立脚本提供签名样本。macOS arm64 Sidecar 和 Linux amd64 Gateway、Sidecar 均通过 rc.9 → rc.10 → rc.9 → rc.10 的校验、切换和握手。Linux amd64 使用隔离 ARM 虚拟机内 QEMU 用户态模拟。Docker Hub 首次拉取失败，复用 rc.9 已核验的 Debian 和系统依赖两层，重新构建应用和声明两层。示例 Python 镜像由公共镜像缓存获取。候选包仅在本机生成。

### 2026-12-23 rc.10 补测与临时接入

- **M1**　[临时接入说明](examples/demo/quickstart.md)支持通过单个参数在本次 Codex 进程注册演示服务。隔离 Docker 和真实 Codex app-server 用[临时参数](docs/experiments/onboarding-rc10-cli.json)在 6.33 秒得到工单，6.39 秒完成两步。无 config.toml 写入。另验 TOML、并行项目的访客切换、停止一个服务后的隔离和恢复。计时不含阅读、下载、模型推理，独立使用者仍为 0/2。
- **M3**　[复测](docs/experiments/codex-rc10-reads.jsonl)保留 120 次任务、9 次校准和所有失败。直连和 Sidecar 分别用了 185 和 152 轮模型请求，首轮输入仍相同。相比各自的早先结果，Sidecar 由 365 轮降至 152 轮，首搜前五仍为 68/75，首搜有漏查的任务由最终答对 7/7 降至 1/7。漏查样本不完全相同。[离线分析](tests/codex_read_cost.py)保留未完成任务的分母和用量缺失状态。
- **复核**　[固定构建](tests/codex_snapshot.py)消除并行构建覆盖测量程序的风险。复查了 149 次业务调用、70 次搜索与 90 组候选顺序。47 项离线 Python 测试通过。补测只更改演示接入、测量与验证脚本和说明，沿用 rc.10 已核验镜像和二进制。原始记录和复测归档分别保存。

### 2026-12-23 rc.10 检索别名与原会话撤权

- **M1 与第 8 节**　[同一会话热更新测试](tests/alias_reload.py)运行真实 Gateway、Sidecar 和回环合成上游。20 个来源的 40 项中文检索均通过。撤权后 0.435 秒观察到目录变化，精确查询和来源限定均无法找到已撤权工具，直连和 Sidecar 均拒绝调用。恢复原配置后 150 个步骤的前五名称和顺序全部恢复。
- **M3**　[事后回放](docs/codex-fresh.md#别名热更新回放)对所有来源统一加入“报错”和“维护人”。默认流程的历史首搜由 68/75 升至 74/75，合并流程仍为 68/75。[结果](docs/experiments/alias-reload-rc10.json)单独保存，未重跑模型，未改评分门槛、发布程序或默认配置。

### 2026-12-23 rc.10 首轮请求与执行前检查

- **M3 首轮输入**　[回环检查](docs/codex-paired.md#不同客户端请求格式的补测)复现了两类请求。当前实测模型首轮按服务名延迟发现。旧标签下直连和 Sidecar 分别携带 200 个和 5 个定义，但该标签的 3 次真实校准均无用量，保留客户端错误，未把定义数量换算成节省比例。
- **M3 实测**　[先检查候选](docs/experiments/codex-rc10-inspect.jsonl)完成 120 次真实模型业务任务和 9 次校准，无超时。两种入口首次业务调用全部正确，直连在 59/60 个同题上更快。Sidecar 首搜 53/75，13 个后续步骤的目标提前出现且没有独立首搜计分。按原规则保留成绩。默认流程的 60 组同题首轮输入相同，Sidecar 多出的 1,236,319 个输入 token 全来自后续请求。
- **复核**　[回放](docs/experiments/codex-inspect-replay-rc10.json)核对 150 次业务调用和 103 次成功搜索，另做 6 次诊断。一次失败搜索缺少完整参数，保留在首搜、用量与失败记录中。54 项离线 Python 检查、46 项 Rust 测试、两家身份提供方各 6 项本机签名检查通过。程序和默认配置不变。

### 2026-12-23 rc.10 本地试用包与重启回归

- **M1**　[独立试用包](docs/acceptance.md#本地试用包)包含预构建的 Linux amd64 镜像，支持 `sh demo.sh codex` 或 `sh demo.sh up`。隔离虚拟机中[自动化两步查询](docs/experiments/trial-rc10.json)分别用时 14.16 秒和 13.56 秒。测试使用合成数据和预下载的 Python 示例镜像，未计入真人或模型用时。
- **M1 / M2**　复现了构建服务重启后旧目录导致的提前就绪。两个演示上游现在等待有效会话列出工具。构建服务停机期间工单查询成功。重启后，原 Codex 会话首次两步查询成功，从启动到完成耗时 15.67 秒。两个项目的身份互不影响，访客直调构建仍被拒绝。详见[重启实验](docs/acceptance.md#rc10-试用包与上游重启)。
- **M3**　[打包脚本](packaging/trial.py)两次生成的 12 个文件归档逐字节一致。真实 Docker 验证了损坏镜像和同名冲突均在导入前被拦截。Rust 46 项通过，默认忽略的签名声明测试另用本地合成数据验证，两家各 6 例。Python 59 项通过。直连和 Sidecar 各验证取消及超时后仅写入一次。Rust 程序和候选镜像内容未变。

### 2026-12-23 rc.11 部分匹配与内置工具检索

- **M1**　[试用包实测](docs/experiments/trial-rc11.json)使用独立的 Debian Docker 引擎。stdio 首次导入镜像后 6.85 秒完成两步，第二份目录的 Codex app-server 用时 8.02 秒。停止构建上游后仍可查工单，重新启动后原会话 8.80 秒内完成两步。均为脚本计时，两名独立用户仍待验证。
- **M2**　[两平台检索测试](docs/connector-search.md)验证 5 个写工具在访客和热更新为生产只读后的原开发者会话中不可见，精确调用均被拒绝。使用真实 Gateway 和 Sidecar、保留的未监听回环端口，不访问数据库。另在 [macOS](docs/experiments/cancellation-rc11.json) 和 [Linux](docs/experiments/cancellation-linux-rc11.json) 复测取消及延迟确认，每条路径的写入和审计尝试均为一次。
- **M3**　保留关键词搜索。仅有弱匹配时提示重新检索，排除明确标记的写工具。未配置别名时，内置工具的 26 个测试查询有 8 个在前五，旧版为 13 个。使用示例别名后两版均唯一命中 26 个。[旧记录回放](docs/experiments/search-replay-rc11.json)核对 278 组候选顺序和 450 次业务调用，另有 1 条失败请求缺少完整参数。未追加真实模型回合，原有首轮输入和小模型跨题指标仍未通过。
- **候选检查**　macOS arm64 Sidecar 和 Linux amd64 两个程序均通过 rc.10 → rc.11 → rc.10 → rc.11，包含拒绝错误校验和及切换后的 MCP 握手。Linux 用 QEMU 模拟。镜像复用上版已校验的 Debian 和系统依赖两层，重新构建程序及声明层。Rust 48 项通过，另用本机模拟分别验证两家提供方各 6 例声明。Python 59 项复跑通过。首次并行构建时 3 个试用脚本检查和一次回放启动超时，单独复跑通过，未放宽超时。

### 2026-12-23 rc.11 隔离数据库与故障复测

- **M1**　[阻断目录通知](docs/experiments/catalog-expiry-rc11.json)后，首查和自然过期时各 40 个并发搜索，各触发一轮两页的发现。翻页中途撤权未返回混合目录。
- **M2**　[Redis 与 MySQL 实测](docs/connector-search.md#从检索到读写)两轮结果一致。每轮 18 条中英文检索唯一命中，实际调用 9 个工具。访客、原会话切为生产只读、错误更新被拒后各 10 次写入均在授权阶段拒绝，审计派发 0 次，回读数据未变。只使用本机临时实例和合成数据。
- **M2 审计**　[本地模拟身份](docs/experiments/identity-rc11.json)的 8 次业务请求中，6 次到达上游，2 次越权被拒。另核对[26 次故障与正常请求](docs/experiments/requests-rc11.json)。Google Workspace 与 Entra 仍缺真实隔离租户。

### 2026-12-23 rc.11 初始化说明实验

- **M3 实际 Codex**　[20 道题同题对照](docs/codex-intro.md)中，默认 Sidecar 和带静态说明的 Sidecar 各完成 20/20，无超时。新增说明使首轮输入每题多 58 个 token。模型轮次从 123 降到 88，总输入减少 27.32%，累计用时减少 18.13%，未缓存输入增加 13.01%。两组均保留 25 次业务调用。此处各测一轮，未重测直连，原验收标准不变。
- **M3 客户端与回放**　[固定响应检查](docs/experiments/codex-intro-envelope-rc11.json)发现测试客户端会截断 255 字符的说明，176 字符版本完整送达。两份 Gateway 构建均复现 50 次业务调用和 58 组搜索结果。另编译了 229 字符的 Rust 本机实验版本，首轮完整送达，21 项 Sidecar 单测、Clippy、权限、热更新、超时及取消通过。下节记录该实验版本的真实模型对照。

### 2026-12-23 rc.11 短说明版与直连对照

- **M3 实际 Codex**　[三轮测量](docs/codex-native.md)按原条件保留 120 次任务和 9 次校准。直连和短说明版 Sidecar 分别完成 60 和 59 题，均无任务超时。后者多 9 次模型请求，输入多 133,158 个 token，未缓存输入多 4.14%，累计耗时多 5.27%。首搜 63/75。首次演示环境启动超时发生在请求模型之前。
- **M3 离线诊断**　[两份 Gateway 构建](docs/experiments/codex-native-replay-rc11.json)各复现 155 次业务调用和 97 组检索结果。[事后补充别名](docs/experiments/codex-native-aliases-rc11.json)回放命中 69/75，不替换真实成绩，也未改动默认配置。
- **M3 候选检查**　[系统库核对](docs/acceptance.md#rc11-系统库检查)两次结果一致，确认 Linux 镜像内 6 个动态库文件、3 个所属包和 macOS 的 4 条系统库路径。格式检查、Clippy、Rust 48 项及离线依赖许可检查通过。Google 和 Entra 各 6 例为本机签名模拟。Python 首次运行有 1 项模拟 Docker 测试超时，沿用 5 秒限制单独和全量复测，74 项通过。正式候选程序、镜像和试用包均未更换。

### 2026-12-23 rc.12 写工具检索和回环连接

- **M1 接入与隔离**　[试用包](docs/experiments/trial-rc12.json)用 stdio 和 Codex app-server 完成工单到构建两步查询，用时 9.548 秒和 14.520 秒。Compose 两种入口均通过账号切换和访客拒绝。脚本计时，真人 0/2。第三个上游热更新、原会话撤权及[并发目录刷新](docs/experiments/catalog-expiry-rc12.json)通过。
- **M2 登录与故障**　[代理对照](docs/acceptance.md#rc12-回环与故障验证)中三个本机目标的代理请求合计从 4 降至 0，外部对照仍为 1。临时 Keycloak 浏览器实测中，原会话撤权后 0.219 秒同步目录，4 次拒绝均未派发。Google 和 Entra 各 6 例为本地签名模拟。[请求统计](docs/experiments/requests-rc12.json)保留所有失败。macOS 和模拟 amd64 Linux 的取消及延迟确认测试均无重复写入。
- **M3 检索与写入**　[两平台固定检索](docs/connector-search.md)中，15 次片段或受限语句检索出现写工具的次数从 14 降至 0，26 条中英文明确请求仍唯一命中。隔离 Redis 和 MySQL 实测两轮，每轮 30 次被拒写入的派发数为 0。[新词实验](docs/experiments/alias-transfer-rc12.json)首位命中从 11/20 增至 15/20，另有 3 条从首位下降，未全局启用这些别名。
- **M3 对照与包**　[固定响应检查](docs/experiments/codex-discovery-rc12.json)确认 Codex 延后加载工具。[回放](docs/experiments/search-replay-rc12.json)复现 200 对业务结果和 97 组搜索。未重新调用模型，保留 rc.11 对照结论。macOS arm64 Sidecar 与 Linux amd64 Gateway、Sidecar 均完成 rc.11 到 rc.12 的升级、回退和再升级。Rust 51 项、Python 74 项、格式、Clippy、Ruff、离线依赖许可及[系统库检查](docs/experiments/runtime-deps-rc12.json)通过。候选仅供本地核验。

### 2026-12-23 rc.13 动态工具参数

- **M1 接入**　[试用包](docs/experiments/trial-rc13.json)在隔离环境完成两步查询，stdio 14.421 秒，Codex app-server 17.500 秒，脚本驱动。全 amd64 模拟时旧健康检查超时，改用 Bash 发起相同的 HTTP 检查后通过，2 秒限制不变。直连与 Sidecar 均通过访客拒绝、原会话撤权及第三上游热更新。两名真人仍待实测。
- **M2 回归**　[权限与取消](docs/acceptance.md#rc13-试用与回归)覆盖 40 路并发搜索、撤权后按需刷新、空目录、授权中途变化、超时与取消不重发。本机 Keycloak 26.8.4 浏览器实测完成 18 次派发、4 次越权拒绝和 2 次单次派发的超时，目录同步 0.55 秒。Google 和 Entra 各 6 例仍为本机签名模拟。
- **M3 参数兼容**　Codex CLI 的内联工具路径会给 `run.arguments` 补空的 `properties`。本地推理发现空参数重复请求。rc.13 [显式声明嵌套对象允许业务字段](docs/sidecar.md#怎样搜索和执行)，外层键和授权规则不变。[参数对照](docs/experiments/codex-arguments-rc13.json)中旧版 9/9 返回空对象，修复后 9/9 传参准确。两平台候选完成归档校验、安装、升级、回退和再升级。52 项 Rust 测试通过。
- **M3 模型验证**　[本地对照](docs/codex-local.md)在 26 对双方均答对的样本中输入减少 58.13%。全体 60 对任务的模型请求从 204 次增至 320 次，MCP 调用从 153 次增至 276 次，中位耗时从 7.60 秒增至 11.75 秒。优先复核短英文资源名误匹配、两步题的检索和错误后的重复尝试，保留原有写工具保护。

### 2026-12-23 rc.14 检索边界、试用包和首轮输入

- **M1**　[最终试用包](docs/experiments/trial-rc14.json)在隔离虚拟机从包内加载 Gateway。工单到构建两步查询，stdio 11.953 秒，Codex 客户端 14.146 秒。修复未共享目录导致挂载路径误建，实测拒绝并提示。自动化计时，独立新用户仍为 0/2。
- **M2**　直连、Sidecar、原会话撤权、第三上游热更新、并发目录刷新、错误分层、超时与取消单次派发均通过[本机回归](docs/acceptance.md#rc14-试用与回归)。本轮未重新联调外部身份提供方。
- **M3**　[短英文词匹配](docs/search-rc14.md)修复编号前缀误命中。522 个历史列表中 4 个有变化，原有前五命中无损失。本地模型记录回放 44/75 升至 46/75，仍有差距。20 对真实本机模型任务中，单改工具说明后答对数由 14 降到 12，保留原说明。两平台安装、回退和校验通过。Rust 55 项、Python 92 项、Clippy 和离线依赖许可检查通过。

### 2026-12-23 rc.14 组织登录与真实模型补验

- **M2**　[Keycloak 浏览器验证](docs/experiments/keycloak-rc14.json)首次使用 x86_64 Java，服务未在 150 秒内就绪。换用 arm64 Java 后两条路径均通过。原会话撤权后，目录同步用时 0.459 秒。18 次上游派发，4 次越权均未派发，2 次写入超时均未重发。[回环演练](docs/experiments/tenant-loopback-rc14.json)及 Google、Entra 各 6 项本机签名检查单独计数。
- **M3**　[同题回归](docs/codex-rc14.md)中，直连 253 次模型请求，Sidecar 355 次。中位用时分别为 23.68 秒和 28.59 秒。三轮校准和全部业务首轮均无额外输入。[全程输入拆分](docs/experiments/codex-cost-rc14.json)显示额外 102 轮消耗 1,193,404 个输入 token。首搜按三轮实测 23、22、22 步计，保留失败判定。[候选程序回放](docs/experiments/codex-replay-rc14.json)复现 153 次业务调用的结果及 95 份搜索列表的前五顺序。

### 2026-12-23 rc.14 配置操作别名与新题

- **M1、M2**　[路由和会话复核](docs/acceptance.md#rc14-目录身份和连接器复核)使用同一 Gateway 与解包的 Sidecar。两批 40 个并发搜索各请求 2 页，撤权与目录刷新 0.325 秒，越权派发 0。写入后 401 没有重放，40 个调用者只触发一次续期。两次[隔离数据库复核](docs/experiments/connector-live-rc14.json)结果相同。每次验证 9 个工具，30 次禁写请求全部在授权阶段拦截。
- **M3**　[20 道新题](tests/vocabulary_cases.py)沿用此前回放的三个别名，检查 200 个工具实际下发的操作词并固定题目摘要。三轮首搜各 25/25，直连和 Sidecar 的模型请求各为 262、352 次，中位用时 25.16、30.34 秒。直连在 54 对任务中更快。保留原版判定、两个题组和移除别名的对照。98 项离线检查和 Cargo 锁定依赖许可检查通过，运行时与试用包未改动。

### 2026-12-23 rc.14 依赖声明与试用包复核

- **M1**　[自动化接入](docs/acceptance.md#rc14-试用与回归)从试用包导入镜像，stdio 与 Codex CLI 分别用 10.012 秒和 10.510 秒完成工单和构建查询。切换访客、停止构建服务、继续查工单和恢复后重查均通过。独立新用户仍为 0/2。
- **M3**　[原始依赖核对](docs/experiments/notices-rc14.json)补录 16 个文件，旧版未通过新检查。macOS arm64 和 QEMU Linux amd64 从 rc.13 升级、回退、再次升级和握手均通过。二进制未变，镜像和压缩包已更换。两份本地许可副本需人工复核。
- **M1、M2**　[目录撤权](docs/experiments/catalog-recovery-notices-rc14.json)刷新 0.436 秒，未授权派发 0 次。[写入取消](docs/experiments/cancellation-notices-rc14.json)两侧各派发一次。[26 次合成请求](docs/experiments/requests-notices-rc14.json)按请求 ID 与审计匹配。修正日志测试的停机时序，详见[复核记录](docs/acceptance.md#rc14-试用与回归)。
- **M3**　[本地小模型复测](docs/codex-local-vocabulary.md)使用与主力 Codex 新题相同的 200 个授权工具、别名和任务。首搜 43/75，CLI 完整核对 95/129，[验收](docs/experiments/codex-local-vocabulary-acceptance-rc14.json)未通过。保留原始失败样本，两个配置分别判定。

### 2026-12-23 rc.14 组织登录验收复核

- **M2**　[登录拒绝记录](docs/acceptance.md#rc14-登录拒绝复核)补齐回调阶段、过期等待、两种入口的续期查询耗时和失败保留。拒绝测试选错账号、取消或无法确认时按未完成记录。模拟签发方两类拒绝均通过，真实 Keycloak 浏览器复测通过，目录同步 0.535 秒，越权派发 0 次。Google Workspace 和 Microsoft Entra ID 仍缺真实隔离租户联调。试用包和运行程序保持不变。

### 2026-12-23 rc.14 双查询复核

- **M3**　[同题实验](docs/codex-pair-schema.md)使用本地 Codex 与 Qwen3.5-4B。共享工作区交替跑完 20 对，除实验工具外的首轮输入逐题一致。补全分支属性将首搜从 16/25 提至 18/25，搜索参数错误从 11 次减到 1 次。答对题数从 16/20 变为 15/20，总输入多 8,519 token。保留现版，未调整三轮验收分数和门槛。
- **M3**　[两份许可副本](docs/experiments/notice-origins-rc14.json)已核对锁定包内的仓库和提交信息。上游许可原文与公开分发权利待复核。

### 2026-12-23 rc.14 交叉检索与许可核对

- **M3**　[相同 4B 模型的单轮对照](docs/codex-local-search.md)固定同一批 200 个工具，Gatefinch Sidecar 与 FastMCP BM25 各运行 20 次，答对 13 次和 4 次，首搜命中 14/25 和 4/25。改用 FastMCP 组的 20 条可用首搜文本交叉回放，命中 17 条和 4 条。模型在拿到正确结果后仍会继续调用，检索器也影响命中。单轮结果不替代第 6 节的三轮验收。
- **M3**　[许可来源](docs/acceptance.md#rc14-依赖声明补全)已核对两份上游原文。修正 rmcp 声明后重新生成三个归档、镜像和试用包，旧包均未通过新检查。三个二进制未变，macOS 和模拟 Linux amd64 的安装、升级、回退及握手通过。公开前仍需独立审核权利。
- **M1、M2**　[补全许可后的试用包](docs/experiments/trial-origins-rc14.json)在隔离虚拟机中由自动化脚本用 stdio 和 Codex 客户端分别在 9.443 秒和 10.596 秒完成两步查询，访客拒绝、停止构建和恢复后查询均通过。全 amd64 的 Compose 检查换成匹配架构的 Python 镜像后通过。
- **M1、M2、M3**　[Linux 候选包回归](docs/acceptance.md#rc14-linux-候选包回归)在隔离虚拟机用 QEMU 运行 amd64 发行版，12 项回环检查通过。与 macOS 共有的 9 项除耗时外结果一致。模拟租户原会话撤权后 0.565 秒同步，4 次拒绝均未派发。虚拟机缺少 Cargo，独立源码签名测试在 macOS 补跑通过，未接入云租户。

### 2026-12-23 rc.14 组织登录发行版复核

- **M2**　[Google 与 Entra 两组本地模拟](docs/tenant-test.md#在隔离-linux-环境模拟两种组织登录)使用 Linux amd64 发行版各跑两轮。直连和 Sidecar 完成组织登录、续期、原会话撤权、切换访客、错误组织拒绝和故障测试。共 16 次工具越权均未到达上游，8 次超时写入各派发一次。保留两家真实租户的待验收状态。
- **M2**　[本机真实 Keycloak 与 Chromium 复测](docs/experiments/organization-loopback-rc14.json)通过，目录同步用时 0.345 秒。新增的 5 项[隔离与证据检查](tests/organization_checks.py)在 macOS 和 Linux 均通过。

### 2026-12-23 rc.14 小模型分步说明

- **M3**　[本地 Codex 与 4B 单轮对照](docs/codex-step-guide.md)固定目录、程序和模型。采用[可选说明](examples/codex/step.md)后，首搜从 14/25 提高到 21/25，答对从 13/20 提高到 15/20，工具调用从 83 次降到 70 次。关联题两组均答对 2/5。保留原说明与三轮分数，小模型首搜仍未通过。
- **M1、M3**　[资源别名热更新与回退](docs/codex-step-guide.md#资源别名回放)复现 132 条首搜。两个含义明确的资源别名使 4B 第一名命中从 43/57 提高到 48/57，主力 Codex 仍为 75/75。增加歧义词仅提高前五计数，双方各有 3 次失去唯一匹配。未改动运行时和默认配置。

### 2026-12-23 rc.14 小模型三轮复测与检索对照

- **M3**　[120 次业务任务和 9 次校准](docs/codex-step-matrix.md)使用本机 Codex CLI 和 Qwen3.5-4B，63 对首轮输入移除实验工具后摘要一致。服务端 447 次推理全部核对，13 次会话达到轮次上限，3 次实验外工具选择被拦截。Sidecar 首搜分别 20、18、20 步，三轮各答对 14 题。直连答对 52/60，Sidecar 答对 42/60。Sidecar 总输入少 59.50%，未缓存输入多 34.03%，累计耗时从 407.99 秒增至 574.92 秒。优先任务成功率的这套 4B 配置适合直连。
- **M3**　[三种检索器同词回放](docs/codex-keyword-replay.md)用相同的 200 个合成工具，两次各回放 460 条查询。71 条分步说明组可用首搜在 Gatefinch 关闭别名、ToolHive FTS5、FastMCP BM25 下分别命中 46、27、9 条。Gatefinch 启用别名后命中 58 条。整句原题只看第一步，ToolHive 命中 8/20，另两者未配置别名时均为 4/20。该实验没有调用模型或运行 ToolHive 的向量检索。
- **M1、M2、M3**　55 项 Rust 常规测试、格式、Clippy 和 147 项离线测试通过。另以本地签发服务验证 Google、Entra 各 6 个模拟用例。直连与 Sidecar 完成两步查询、切换身份、原会话撤权、别名回退和延迟写入测试。模拟日志后端越权转发 0 次。未改运行时、默认配置和候选程序。独立新用户、真实云租户和权利审核仍待验证。

### 2026-12-23 rc.14 试用包与客户端审批

- **M1**　[Codex CLI 与本地 4B 模型](docs/trial-codex.md)在同一会话内按试用指南提问。两次隔离运行分别用 24.553 和 25.829 秒完成工单和构建查询。首次搜索参数两次都出错，模型随后纠正。切换访客后两次均重新查到工单，构建查询都在授权阶段被拒绝，上游尝试次数均为 0。
- **M1、M3**　非交互对照组在客户端被拦截 9 次，网关业务审计 0 条。仅在测试客户端为五个演示工具单独授权。试用包和源码指南补充按次确认说明，默认审批、程序和镜像不变。[无模型回归](docs/experiments/trial-onboarding-rc14.json)与 154 项离线测试通过。独立新用户仍为 0/2。上述两轮不计入第 6 节三轮搜索对照。

### 2026-12-23 rc.14 日志故障隔离

- **M1、M2**　[三后端实测](docs/experiments/log-stack-rc14.json)两次均在原客户端撤权，目录分别在 0.060 和 0.063 秒内同步。停掉 Loki 后另两个服务可查，换成新实例后两条路径均查到新实例特有的事件。104 次调用逐一核对审计，24 次越权请求和 12 次无效参数请求均未发往日志后端。
- **M3**　Linux amd64 候选程序在隔离 Debian arm64 虚拟机中通过 QEMU 执行。按请求、身份、工具和入口分别统计，均保留预期拒绝与停服记录。55 项常规 Rust 测试、格式、Clippy 与 156 项离线测试通过。另跑本地签名测试，Google 和 Entra 规则各通过 6 项。未修改运行时、候选程序及验收标准，真实云端身份环境仍待测。

## 1. 首版要证明什么

**让一个团队只维护一份 MCP 工具目录。成员在自己的 Agent 里登录一次，就能按需找到并调用获准使用的工具。**

设想一个研发团队把工单、文档和构建系统分别配置在每个人的客户端里。接入第 4 个 MCP 服务时，所有人都要更新配置。工具多了，Agent 还要从大量相似定义中选工具。首版希望管理员只改一次服务端配置，成员不改客户端，Agent 按任务获取工具定义。推荐本地 Sidecar 负责登录和会话，支持单独部署并使用 Gateway。

首版面向**已有多个 MCP 服务、愿意自托管的研发团队**。用三个结果判断方向是否值得继续。

1. **团队接入成本**。管理员能集中增减工具和权限，成员无需领取各上游密钥。撤权后，已登录成员也不能继续调用。
2. **客户端会话可靠性**。单进程并发续期只轮换一次，切换账号隔离旧会话，重启可恢复有效凭据，结果不确定时不重放调用。
3. **Agent 使用成本**。团队有 200 个业务工具时，Sidecar 向客户端提供 5 个入口。客户端决定何时把工具定义传给模型。用同一批任务验证能否找对工具、填对参数，并分开测量首轮输入、全程输入和耗时。

**服务端只需启动一个 Gateway 进程。** 使用按需发现功能的成员在本机运行 Sidecar。首版不做托管平台、管理后台或办公软件连接器全集。

## 2. 一个能演示完整价值的场景

团队管理员接入两个示例 MCP 服务，各自都有一个名为 `get` 的工具。开发者问「帮我查工单 OPS-42，再看它关联的构建为什么失败」。

| 步骤 | 用户或 Agent 的动作 | 应看到的结果 |
| --- | --- | --- |
| 首次接入 | 客户端注册一次本地 Sidecar，填写 Gateway 地址 | 只出现 5 个固定工具。未登录也能查看连接状态 |
| 登录 | 成员主动选择 `open_login`，系统浏览器完成团队登录 | Sidecar 获得面向该 Gateway 的凭据，聊天记录里没有密钥 |
| 查工单 | Agent 搜索「工单详情」，选择 `issues.get` | 得到必填参数和格式。查询 OPS-42，返回关联构建 B-17 |
| 查构建 | Agent 搜索「构建失败」，调用 `builds.get` | 返回失败步骤、有限长度的错误摘要和可追溯的请求 ID |
| 换身份 | 仅获准查工单的访客执行相同任务 | 能读工单。搜索不到构建工具，猜中名字直接调用也被拒绝，上游调用计数为 0 |
| 撤权 | 管理员移除开发者的构建权限并重载配置 | 原会话下次调用即被拒绝，目录在约定时间内移除该工具，审计可查 |

示例只用合成工单和构建记录。两个上游都是独立的 MCP 服务。脚本能按上述顺序执行搜索和调用，无需模型额度或真实业务账号。评估 Agent 自主选择工具的效果时，再接入真实模型。

## 3. 产品边界

### 已确认的架构决策 · Gateway 单进程

每个 Gateway 实例只运行一个二进制。身份验证属于入口，授权与路由属于进程内运行时。传输层只交给运行时已验证的主体、目标工具、参数和截止时间。外部服务不接收用户的登录凭据。

```text
本地 stdio ─────────────────┐
团队 HTTP + OIDC　　　　────┴─► Runtime ──► Backend ──┬─► Streamable HTTP 子 MCP
                                     ▲                 ├─► Redis / MySQL
                                     │                 └─► Loki / Elasticsearch / OpenSearch
                 YAML ──► Loader ──► Plan
```

| 抽象 | 唯一职责 | 变化时的处理 |
| --- | --- | --- |
| [Loader](crates/gatefinch/src/config.rs) | 编译类型化配置并校验引用，复用不变的连接器 | 单一写入者发布新版本，失败保留旧版本，审批和配置中心均为外部可选项 |
| [Plan 与 Runtime](crates/gatefinch-core/src/runtime.rs) | 以同一版本的权限和路由决定谁能看到、调用什么 | 目录请求与实际执行分别核验。撤权不等待上游，已发出的请求可结束 |
| Backend | 统一提供工具清单和调用接口。内置连接器在进程内执行，远程连接器管理自己的会话和发现 | 每个别名单独设置并发、超时和输出上限。远程断连只影响自身，发现异常时撤掉该目录 |
| [Dispatch](crates/gatefinch-core/src/dispatch.rs) | 控制单次发送、截止时间、安全错误映射和请求审计 | 禁止透明重放。写入结果未知时先核验 |
| [Catalog](crates/gatefinch-core/src/catalog.rs) | Sidecar 使用的本地目录缓存 | 按入口、签发方、主体和权限版本隔离。缓存没有授权能力 |

子 MCP 热更覆盖注册、暂停、换地址、下线和重新发现工具。远程进程的二进制升级由上游自行负责。内置连接器支持实例和权限热更新，升级 Rust 代码仍需更新 Gateway 二进制。服务端不加载任意动态库。

| 组件 | v0.01 负责 | 明确边界 |
| --- | --- | --- |
| Gateway | 一个服务进程。聚合工具、解析身份、逐次授权、路由、限制结果大小、记录审计 | 支持标准 MCP 客户端直连。直连能看到完整的**已授权**目录，仍执行同一套授权和审计 |
| Sidecar | 一个本地进程。处理浏览器登录、凭据续期、搜索授权目录、按需取参数及执行 | 只配置一个 Gateway 地址。无权扩大权限，不接受任意上游地址 |
| 团队身份系统 | Gateway 直接对接团队选定的 OIDC 提供方 | 仅用于登录和识别成员，无需读取邮件、网盘或通讯录 |
| 上游 MCP | 提供业务工具、参数校验及业务数据访问控制 | 首版用管理员配置的上游服务凭据。工具级授权无法替代上游按用户、项目或行控制数据权限 |

**推荐 Sidecar，支持独立 Gateway。** Sidecar 将浏览器登录、凭据缓存、令牌轮换、会话恢复从 Agent 客户端中分离。客户端通过标准 stdio 使用固定工具，登录能力不再依赖每个客户端的 OAuth 实现。目录缓存、按需搜索、故障诊断在此基础上提供。管理员只维护 Gateway，Gateway 对每个请求认证、授权和审计。已有 OAuth 能力的客户端可独立直连 Gateway，直接列举并调用获准的业务工具。两条路径都要验收。[会话行为](docs/sidecar.md)单独验证，不用模型分数推断认证可靠性。

### Agent 只需要认识 5 个工具

| 工具 | 最小约定 |
| --- | --- |
| `status` | 查看登录状态、目录版本与更新时间。读本地状态，不发起登录 |
| `doctor` | 经用户或 Agent 主动触发，分别诊断网络、登录、协议、目录问题，返回下一步操作 |
| `open_login` | 在系统浏览器登录或切换账号。切换前清除旧身份目录和会话 |
| `search_capabilities` | 可传资源和动作或自由文本，在获准目录中按名称、描述和别名检索。每次搜索默认最多 5 项，摘要可含必填字段名。已知两步时可使用 `queries` 一次查两组摘要。用完整工具名取输入 schema |
| `run` | 接收稳定工具名与结构化参数。返回有界结果、是否截断、请求 ID 和可执行的错误提示 |

在本地授权目录中按关键词排序，支持中英文配置别名。首版不依赖模型或向量数据库。工具 ID 采用 `上游别名.原工具名`，重名和非法别名在加载时明确报错。

## 4. 两条接入路径

推荐 Agent 客户端通过本地 Sidecar 接入团队 Gateway。可以单独使用 Gateway，团队模式由支持 OAuth 的客户端直连，个人模式也可直接走本机 stdio。

### 本地体验

从干净项目副本按[首次接入指南](examples/demo/quickstart.md)启动 Docker Compose，运行 Gateway 和两个示例上游。宿主机的客户端通过 Docker exec 启动独立的 Sidecar 进程，以 stdio 收发消息。演示配置仅绑定回环地址，生成临时的开发者和访客凭据，独立于团队配置。团队模式拒绝演示凭据。提供无模型的脚本验收和一份真实客户端配置。

### 内置连接器与开发环境

Redis、MySQL 和日志工具均按需启用，启动 Gateway 无需准备数据库。一个连接可用一个别名，多套环境可并存。管理员配置工具范围，角色授予具体操作。默认只读，开发、测试与预发布可以独立开启写入。生产内置数据库只读。配置示例、精确工具名和限制见 [配置说明](docs/configuration.zh-CN.md)。

集中日志采用 `logs.services` 和 `logs.query`，由服务端绑定租户、索引和允许的服务。文件读取仅保留给本地演示。外接 MCP 单独配置。

验收时使用独立临时数据库执行单行增删改查与单键读写，验证未授权、错误主键、越界前缀、写开关关闭以及同会话撤权。

### 外接 MCP 服务（Remote MCP）

团队已有独立运行的 MCP 服务时，可以用 [Streamable HTTP 客户端](crates/gatefinch/src/remote.rs)接入。团队或服务提供方负责部署、升级和维护上游。Gateway 仅负责连接、发现、过滤和转发。示例工单和构建服务均属于外接 MCP。

验收覆盖分页、切换地址、目录变更、会话过期和禁止重放。

### 团队自托管

一个 HTTPS 入口、一个 Gateway、一个版本化 YAML 文件。配置包含上游别名和地址、凭据引用、角色到工具的允许列表、超时和输出上限。敏感值从环境或挂载文件读取。配置校验通过后原子替换，失败时保留上一版并报告原因。

### 已确认的登录方案 · 原生 OIDC

团队可以直接使用已有的 Google Workspace、Microsoft Entra ID 或 Keycloak。使用 Google 或 Microsoft 账号时无需另部署 Keycloak。建议首版每个 Gateway 实例配置一个身份提供方，三种配置共用同一套 OIDC 实现。

管理员在提供方注册应用，登记 Gateway 的 HTTPS 回调地址，在 Gateway 配置签发方地址、客户端 ID、密钥引用及组织限制。Gateway 通过 OIDC Discovery 获取端点和验签公钥地址。成员只需填写 Gateway 地址。

| 首版接入示例 | 组织准入规则 | 必测拒绝场景 |
| --- | --- | --- |
| [Google Workspace](https://developers.google.com/identity/openid-connect/openid-connect) | 校验已验签 ID Token 的 `hd` 是否属于允许的组织域 | 个人账号、缺失 `hd` 或其他组织域 |
| [Microsoft Entra ID](https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc) | 使用指定租户的签发方，校验签发方和租户 ID | 来自其他租户的令牌 |
| [Keycloak](https://www.keycloak.org/securing-apps/oidc-layers) | 使用团队指定的 Realm 签发方 | 同一服务器上其他 Realm 的令牌 |

**建议的登录流程**

1. Sidecar 或直连客户端从 Gateway 发现授权入口，使用预注册的客户端和授权码 + PKCE，在系统浏览器中打开登录页。
2. Gateway 作为 OIDC 客户端跳转至团队身份提供方。回调时校验 `state`、`nonce`、签名、签发方、受众、有效期及组织限制。使用 `iss + sub` 唯一标识成员，邮箱仅用于展示。没有角色映射的成员默认无工具权限。
3. Gateway 在同一进程内完成 MCP 客户端授权。客户端用一次性授权码和 PKCE 校验信息换取仅用于该 Gateway 的短期访问令牌。Sidecar 将续期凭据存入系统凭据库。
4. Gateway 拒绝直接用身份提供方的 ID Token 访问 `/mcp`，也不向上游转发用户令牌。上游服务凭据单独配置。

### 运行时约束

- **授权**采用默认拒绝、显式拒绝优先的规则。列目录和实际调用都在 Gateway 校验，直连、缓存命中和猜工具名均无例外。401 可触发一次凭据恢复，403 返回权限原因，不反复打开浏览器。
- **目录缓存**按 Gateway 和身份隔离。权限版本变化后作废旧索引，授权目录最多缓存 60 秒，过期且无法核实时停止展示。上游发现失败只影响该上游，服务发现快照与用户权限分开。执行超时后不自动重放调用。
- **结果**默认上限 16 KiB，超出时返回明确的截断标记和缩小范围的建议，保持 JSON 有效。**审计**按请求 ID 关联主体、工具、策略版本、允许或拒绝、耗时和结果。异步写入结构化日志，统计丢弃条数，默认不记录原始参数、返回正文或凭据。

首版只验收 MCP Tools，Sidecar 面向本地 stdio，团队 Gateway 及远程上游使用 Streamable HTTP，本地 Gateway 另支持直接 stdio 接入。以当前已有的 `2025-06-18` 兼容链路做首个回归基线，锁定并公布实际验证的客户端、SDK 和协议版本。其他版本单列验证，不宣称全版本兼容。

## 5. 开源项目的边界

在独立的新仓库中建立 Rust workspace，包含 Gateway、Sidecar、共享契约、示例上游与端到端测试。两个二进制同版本发布。部署无需导入已有系统配置或业务数据。

| 现有设计 | 首版处理 |
| --- | --- |
| 入口认证与业务授权分离 | 使用进程内 Principal 与 Runtime。去掉内部网关断言、通用 HTTP 代理、Webhook 和发布功能 |
| 目录刷新、命名、权限、结果控制 | 统一 Backend 接口。上游和权限使用版本化本地文件，单实例内存会话 |
| Sidecar 的 5 个工具、后台刷新和错误恢复 | 保留交互方式。移除公司专属登录、内外网自动选路、私有工具词典和固定域名 |
| 企业基础设施与业务插件 | 首版启动不依赖 Nacos、Redis、Kubernetes、Cloudflare 或任何公司服务。示例均从零编写 |

Gateway 和 Sidecar 的核心功能统一采用 Apache-2.0 开源，首版不划分付费功能。公开前逐项确认代码归属和第三方许可。只迁移获准公开的代码与测试，未获授权的部分独立实现。新仓库不导入内部 Git 历史、真实配置、日志、测试数据和预编译插件。

## 6. 里程碑与完成标准

下表保留完整验收条件。项目先开放源码，再收集独立新用户的首次实测。两名新用户首次接入和两家云端身份提供方的隔离租户实测分别记录。脚本计时和本机模拟不计入这些结果。

| 阶段 | 可交付结果 | 通过条件 |
| --- | --- | --- |
| M1 本地跑通 | Compose、两个示例服务、Gateway、Sidecar、Quickstart | 只启动一个 Gateway 进程，无 Redis、Nacos 或独立 Hub 服务。两名未参与开发的人在已装 Docker 和客户端的机器上，分别于 10 分钟内完成首次查询。开发者与访客看到不同目录。新增第 3 个上游无需改客户端。脚本和 Codex 均完成两步查询 |
| M2 团队可用 | 三套 OIDC 配置示例、权限文件、审计、故障测试 | 三家提供方分别完成登录、续期、切换账号及表中拒绝用例。开发者、访客、未登录三类身份分别走直连和 Sidecar。越权到达上游 0 次。配置重载成功后原会话立即拒绝，60 秒内目录同步。停掉一个上游，另一个仍可调用 |
| M3 验证价值 | 可重复的直连对比、发布候选包和报告 | 通过下方对比实验。Linux amd64 服务镜像和 macOS arm64、Linux amd64 Sidecar 可安装。有版本、校验和、升级与回退说明。完成许可和敏感信息检查后再决定是否公开发布 |

### Sidecar 对比实验

固定同一批 200 个工具定义、同一身份权限、相同模型和客户端设置。准备 20 条中英文任务，覆盖精确名称、自然语言、同名工具及多步调用。两种模式分别独立跑 3 次，保留失败和超时。按实际送给模型的内容计算，不用工具数量推算 token。

- **首轮输入按实际加载方式分别验收**。先验证客户端怎样传递工具。若首轮内联 200 个业务工具或 5 个入口，使用相同模板在同一首轮请求中只移除实验工具，逐题核算定义占用，Sidecar 至少节省 80%。若两侧均延迟加载，须确认首轮均未内联实验工具、后续分别可发现 200 个和 5 个名称，再要求三轮校准及所有 60 对同题首轮输入均不高于直连。此时不计算定义节省率。没有加载方式证据时不得选用更宽松的判定。
- **区分结构观察和模型用量**。结构观察使用本机固定响应，真实模型实验保留全部失败、超时和逐轮计量。历史数据可复算指标，标明版本。不能用旧版、不同入口或不同模型的成绩代替当前版本。见[复核方法](docs/acceptance.md#rc14-首轮输入的判定)。
- 至少 90% 的选工具步骤能在首次搜索前 5 项找到预期工具。多步任务逐步检查。
- 以最终业务结果判定任务成功。Sidecar 的成功率比直连最多低 5 个百分点。
- 同时报告完成任务所用的总输入 token、模型轮次、工具调用次数和端到端耗时。若实际总输入没有减少，检查搜索摘要、重复取 schema 和额外轮次，明确告知适合直连的场景。

**首版暂缓**　管理控制台、托管多租户、计费、工具市场、跨节点高可用、逐用户上游 OAuth 委托、自动审批、办公数据同步、更多登录供应商及向量检索。

## 7. 已确认的方向与下一步

| 决策 | 已确认的方向 | 影响 |
| --- | --- | --- |
| 谁是第一批用户 | 自托管的研发团队，推荐 Sidecar，Gateway 可独立使用 | 首版必须拿出权限隔离和 Agent 使用成本的对比结果 |
| 如何部署 | Gateway 单进程，Sidecar 按需安装 | 团队只维护一个服务端入口 |
| 如何登录 | 原生 OIDC，直接接入 Google Workspace、Microsoft Entra ID 或 Keycloak | 统一登录流程，按组织校验成员身份 |
| 如何开源 | 独立新仓库，两个组件的核心能力按 Apache-2.0 开放 | 公开前核对授权，首版不划分付费功能 |

开源后继续跟踪两名新用户与两个云端身份环境，并复核镜像分发条件。保留分步流程。操作别名已在合成目录验证，真实接入要按各团队的资源与操作含义配置。小模型的首搜与额外推理轮次单独跟踪。检索和提示变化须分别评估，避免将调用次数减少等同于任务成功。演示模式和团队模式的信任设置互斥，两者复用同一套权限和调用代码。

组织品牌为 **Panda AI Labs**，项目品牌为 **Gatefinch**。GitHub 仓库为 [pandaailabs/gatefinch](https://github.com/pandaailabs/gatefinch)。

## 8. 从真实使用问题倒推验收

[核心库](crates/gatefinch-core/src/lib.rs)已有[合成回归用例](crates/gatefinch-core/tests/regression.rs)，运行 `cargo test --workspace --locked` 即可复现。公开项目只保留合成场景，内部统计和查询单独存放。核心库测试通过不能替代以下端到端检查。

| 观察到的现象 | 核心库已覆盖 | 交付前还需要证明 |
| --- | --- | --- |
| 查目录频繁 | 合并单个 Sidecar 实例内的并发刷新，按入口、签发方、主体和策略版本隔离，60 秒过期 | M1 记录请求数、字节数和耗时。相同权限与版本下 40 个并发搜索最多触发一轮成功发现。换账号、撤权与翻页分别验收 |
| 上游错误被压成同一标签 | 区分授权、发送前、传输和工具返回。只映射已识别的结构化错误码，返回下一步动作 | M1 覆盖参数错误、无权限、限流、找不到目标、超时和未知错误。Agent 可按提示取 schema 或核验目标。审计可用请求 ID 关联，不记录原始入参、正文或凭据 |
| 短时间内调整参数仍失败 | 单次调用不自动重放，按原因给出处理建议 | M1 在合成任务中明确标记前序请求，统计修正成功率和无效重复次数。禁止凭同账号和时间相近推断同一任务或阻断调用 |
| 少量慢调用占用执行资源 | 发送前检查剩余时间，发送后超时明确标记结果未知 | M1 让合成上游先写入再延迟响应，验证客户端、传输层和 Gateway 总计只发一次。取消后释放并发名额，其他上游仍可用 |

M2 应提供上游结构化错误示例。对仅提供自由文本的上游，保留未知分类，不猜测业务原因。M3 同时报告按请求、按身份等权和按工具聚合的结果，区分服务账号、用户登录、目录调用、业务调用和权限拒绝。单独报告超时，避免仅通过过滤失败样本改善延迟指标。

### 实现参考

- [MCP 传输与会话](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) 和 [MCP 授权](https://modelcontextprotocol.io/specification/2025-06-18/basic/authorization)
- [原生客户端浏览器登录 RFC 8252](https://www.rfc-editor.org/rfc/rfc8252) 和 [OpenID Connect Core](https://openid.net/specs/openid-connect-core-1_0.html)
- [Apache License 2.0 原文](https://www.apache.org/licenses/LICENSE-2.0)
