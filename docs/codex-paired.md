# Codex 直连与 Sidecar 的三轮实测

2026 年 12 月 23 日，Gatefinch 0.0.1-rc.7。

**在这组 Codex 任务中，直连更快。** 直连完成 60/60，Sidecar 完成 60/60。Sidecar 首搜前五命中 73/75，达到 90% 目标。两种方式的首次请求输入相同，未验证出初始工具定义 token 节省 80%。因此[第 6 节](../GOAL.md)对比要求尚未全部达到。

| 指标 | Gateway 直连 | Sidecar |
| --- | ---: | ---: |
| 业务成功 | 60/60 | 60/60 |
| 仅回复正确值 | 60/60 | 60/60 |
| 每步首次业务调用正确 | 74/75 | 75/75 |
| 每轮首搜前五命中，分母各 25 | 无独立搜索工具 | 25、24、24 |
| 搜索、会话、业务调用 | 0、0、76 | 77、0、75 |
| 超时 | 0 | 0 |
| 模型发起的 MCP 调用 | 76 | 152 |
| 模型轮次 | 272 | 385 |
| 总输入 token | 3,123,444 | 4,366,407 |
| 缓存输入 token | 2,907,320 | 4,166,596 |
| 未缓存输入 token | 216,124 | 199,811 |
| 输出 token | 8,812 | 13,035 |
| P50 秒 | 24.57 | 28.62 |
| P95 秒 | 30.8 | 38.1 |
| 累计秒数 | 1,503.87 | 1,804.85 |
| 同题更快的次数 | 55 | 5 |

**为什么总输入增加**　Sidecar 每步先搜索，合计多了 76 次 MCP 调用和 113 轮模型请求。总输入相对直连 +39.8%，未缓存输入 -7.5%，累计耗时 +20.0%。其中搜索 77 次，额外业务调用 0 次。每轮都携带既有上下文，缓存影响两种输入指标的差距。这些数据不足以比较实际账单。

**如何选入口**　Codex 已有可靠的身份管理且优先考虑响应时间时，直接连接 Gateway。需要统一管理登录、续期、账号切换、操作系统凭据库和搜索时，使用 Sidecar。对会把整份目录发给模型的客户端，另见[本地小模型对比](comparison.md)。

**直连的一次纠正**　第 3 轮第 20 题查询 OPS-567 关联构建的标签。Codex 先选了 `tickets.get`，拿到同编号的合成结果但缺少关联编号。随后改用 `issues.get`，再通过 `builds.labels` 得到正确答案。接口本身没有报错，这一步仍计作首次业务调用选错。

**中文首搜**　第 6 题询问构建的失败情况。首轮用“构建”和“最近失败”命中 `builds.errors`。第 2 和第 3 轮用“构建”和“最近的失败情况”都返回空结果，改搜 `build failure` 后成功。首搜与任务成功分别计分。

## 首次请求的增量

在每一轮相同的空目录中，分别不接 MCP、直连 Gateway、启动 Sidecar，要求只回复 OK 且不使用任何工具。只接受干净的单轮结果。下面按 CLI 核对后的输入 token 计数，不扣缓存。

| 轮次 | 不接 MCP | 直连 | Sidecar | 直连增量 | Sidecar 增量 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 10,823 | 10,829 | 10,829 | 6 | 6 |
| 2 | 10,829 | 10,835 | 10,835 | 6 | 6 |
| 3 | 10,823 | 10,829 | 10,829 | 6 | 6 |

60 对业务任务的首轮输入也逐对相同。这里测到的是启用 MCP 对整次请求的净增量。客户端没有单列实际传给模型的工具定义 token，无法据此断定两套 schema 各占 6 个 token。仅按 200 个工具与 5 个工具的数量比例会高估实际节省。

## 本机首轮目录检查

2026-12-23 用 rc.9 和 Codex CLI 0.177.3 另做[本机传输检查](../tests/codex_discovery.py)。真实客户端连接本机 Gateway、Sidecar 或 FastMCP，模型服务由回环 HTTP 测试服务模拟。程序为每个入口使用相同路径的全新临时配置，在内存中对照首个请求的 `tools`、`additional_tools` 以及开发者消息。去掉单独的服务名标记和空行后，开发者文本与无 MCP 的控制组相同。随后由模拟响应要求客户端列出测试服务的工具，逐名校验，避免未连接成功也算作节省。仅保存[汇总结果](experiments/codex-discovery-rc9.json)。

| 入口 | 首轮出现服务名的次数 | 初始工具定义与控制组相同 | 主动发现后核对的工具数 |
| --- | ---: | --- | ---: |
| 无 MCP | 0 | 是 | 0 |
| Gateway 直连 | 1 | 是 | 200 |
| Sidecar | 1 | 是 | 5 |
| FastMCP 3.4.17 BM25 | 1 | 是 | 2 |

在这套 CLI 设置里，首轮只引入服务名，完整目录留到后续发现。这与上方真实模型校准的现象一致。此检查没有运行真实模型，也没有把目录数量或 JSON 字节数折算成 token。上方的 rc.7 成绩和未达标记录保持不变。

```sh
cargo build --workspace --locked
python3 tests/check_codex_discovery.py
uv run --no-project --python 3.12 --with fastmcp==3.4.17 python tests/codex_discovery.py --fastmcp --sidecar target/debug/gatefinch-sidecar
```

只测两条 Gatefinch 路径时可使用 `python3 tests/codex_discovery.py --sidecar target/debug/gatefinch-sidecar`。客户端工具格式变化、出现内嵌目录、控制组不一致或延迟发现缺少任一预期名称时，脚本会报错。

### 不同客户端请求格式的补测

rc.10 使用同一版 CLI 和两个模型标签检查了首个请求。[延迟发现记录](experiments/codex-discovery-rc10.json)在本次复跑中完全一致。另将本地回环服务的模型标签指定为 `gpt-5.4`，CLI 会将工具定义放进首轮。检查同时读取请求顶层的 `tools` 和消息里的 `additional_tools`，逐个核对规范化名称、函数类型、非空描述和对象参数类型，拒绝缺失、重复或标记为延迟加载的定义。

| 本机模拟响应的模型标签 | 直连首轮定义 | Sidecar 首轮定义 | 两边各新增的客户端资源函数 |
| --- | ---: | ---: | ---: |
| `gpt-6.3-astra` | 0 | 0 | 0 |
| `gpt-5.4` | 200 | 5 | 3 |

第二行两条入口的三项资源函数完全相同。去掉它们及测试服务的命名空间后，其余工具及开发者消息与无 MCP 对照一致。可独立运行下面的回环检查，临时目录无真实模型登录。

```sh
python3 -B tests/check_codex_discovery.py
python3 -B tests/codex_discovery.py --inline-label gpt-5.4 --sidecar target/debug/gatefinch-sidecar
```

[补测记录](experiments/codex-inline-rc10.json)将回环检查和真实校准尝试分开保存。当前登录环境不支持该旧模型标签，无 MCP、直连、Sidecar 三次真实校准均返回客户端错误，没有拿到用量，未继续启动业务测试。**200 和 5 仅为客户端请求中出现的定义个数。** 这组数据无法证明 token 节省或模型可用性，不能用于通过首轮节省 80% 的验收。

## 这次测到了什么

[三轮原始记录](experiments/codex-rc7.jsonl)包括 120 条业务任务、9 条独立校准。Codex CLI 0.177.3 使用 `gpt-6.3-astra` 低推理等级，模型请求真实发出。两个 Gateway 实例、上游、权限和工单数据都在本机。结果适用于这个模型、客户端版本和合成目录。

- **固定条件**　每轮同一份 200 工具目录，20 个来源各 10 个动作，配置相同的操作别名。开发者权限、指令、工作目录、120 秒单题超时保持一致。[新题](../tests/eval_fixture.py)的 `NATIVE` 组覆盖 4 道指定名称、6 道自然语言、5 道同名工具、5 道两步关联查询。每个来源各作一次第一步目标。每轮交替两种模式的提交顺序，最多并发 4 个任务。
- **登录与发现**　每题新建 Codex 会话。直连使用临时开发者身份。Sidecar 为新进程，已在本地选择相同的开发者，首次搜索可载入该演示身份。脚本检查目录时使用的是另一个进程。没有给任务进程预登录。团队首次浏览器登录、云身份提供方和多进程共享凭据的成本另计。
- **判分**　[评分逻辑](../tests/codex_report.py)逐步复核工具名、请求编号、返回编号、关联编号与真实合成值，最后检查模型答案。只给出正确值才计入严格成功。第一条搜索失败、没有搜索或未走到该步均不计命中。计入所有任务，包括失败和超时。直连的客户端内部发现不计为 MCP 搜索。
- **用量**　[计量脚本](../tests/codex_meter.py)在独立回环端口接收 [Codex OpenTelemetry](https://developers.openai.com/codex/config-advanced/#observability-and-telemetry) 事件，仅保存每轮的输入与输出计数。先与 CLI 整题用量核对，只有去掉开头的单条 `[2, 0]` 后能完全对齐时才将这条视作预热。无法对齐的任务保留，轮次和首次请求不作有效测量。缓存输入包含在总输入中。未缓存输入和费用需要分开看。
- **耗时**　从启动 Codex 到进程退出，含模型、网络、本地客户端、服务启动和工具往返。P95 使用包含两个端点的线性插值。并发任务耗时的总和不等于实验墙钟时间，也不能用来估算单次 Gateway 转发耗时。部分运行与本机虚拟机和安装测试重叠。
- **比较范围**　[rc.6 的 Codex 与 FastMCP 三路同题结果](codex.md)使用另一批题。rc.7 的 120 个业务回合只比较 Gatefinch 两条路径。下方 FastMCP 结果是同词检索回放，不涉及模型重新规划。两组实验的分母分别保留。

## 离线复核

[运行前记录的校验和](experiments/codex-rc7.sha256)覆盖题集、运行与评分脚本及 Sidecar 检索和会话模块。三轮完成后逐一复核通过。校验和对应 rc.7 时的源文件，请在该版本源码归档中运行 `shasum -a 256 -c docs/experiments/codex-rc7.sha256`。以下命令从项目根目录执行。评分和单元测试只需 Python 3.11 或更新版本。最后一条命令会在任一目标未达到或缺少计量证据时以状态码 1 退出。

```sh
python3 tests/check_codex_paired.py
python3 tests/codex_paired_report.py docs/experiments/codex-rc7.jsonl
python3 tests/codex_paired_report.py docs/experiments/codex-rc7.jsonl --check
```

## 同词回放

将每一步的首个查询展平为相同的文本后，分别交给 Sidecar 和 FastMCP 3.4.17 的 BM25 检索器。保留步骤总数作分母。前两行取自[上一批题的两组搜索词](experiments/codex-rc7-previous-replay.json)，最后一行是[本轮三次试验](experiments/codex-rc7-replay.json)。本轮查询来自使用 Sidecar 的模型，措辞可能偏向其工具说明。检索回放不包含模型改写，不能代表竞品端到端成功率。

| 搜索词来源 | 步骤 | Sidecar 有别名 | Sidecar 无别名 | FastMCP 有别名 | FastMCP 无别名 |
| --- | ---: | ---: | ---: | ---: | ---: |
| rc.6 使用 FastMCP | 25 | 23 | 22 | 9 | 9 |
| rc.6 使用已登录 Sidecar | 25 | 25 | 22 | 5 | 5 |
| rc.7 使用 Sidecar | 75 | 73 | 69 | 15 | 15 |

使用与原测试相同的本机 Gateway 和 Sidecar。仅回放检索不需要模型账号。FastMCP 是可选的对照测试依赖。

```sh
cargo build --workspace --locked
packaging/build.sh aarch64-apple-darwin
sidecar=target/aarch64-apple-darwin/release/gatefinch-sidecar
uv run --no-project --python 3.12 --with fastmcp==3.4.17 python tests/codex_replay.py docs/experiments/codex-rc6.jsonl --prelogin docs/experiments/codex-rc6-prelogin.jsonl --sidecar "$sidecar"
uv run --no-project --python 3.12 --with fastmcp==3.4.17 python tests/codex_replay.py docs/experiments/codex-rc7.jsonl --paired --sidecar "$sidecar"
```

## 重新运行模型对比

要重现当时的检索行为，请使用 rc.7 的源码归档和对应二进制。以下命令会消耗已登录 Codex 的模型额度。先完成上面的本机构建。使用新的输出路径，脚本拒绝覆盖原记录。模型、目录或客户端有改动时另存实验记录。

```sh
uv run --no-project --python 3.12 --with opentelemetry-proto==1.46.2 python tests/codex_paired.py --model gpt-6.3-astra --workers 4 --sidecar "$sidecar" --output target/native.jsonl
python3 tests/codex_paired_report.py target/native.jsonl
```
