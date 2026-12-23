# rc.14 配置操作别名后的 Codex 新题实测

2026 年 12 月 23 日，Gateway 直连和 Sidecar 各答对 60/60，无失败或超时。**Sidecar 三轮首搜均为 25/25，首次业务调用 75/75 正确。** 本次配置通过[第 6 节](../GOAL.md#6-里程碑与完成标准)的延迟加载、首搜、业务结果和完整计量检查。

推荐有统一登录、续期和账号切换需求的团队使用 Sidecar。能稳定处理凭据的 Codex 客户端如果优先考虑耗时和总输入，可以直连 Gateway。直连在 60 对任务中快了 54 次。

## 三个别名带来了什么

使用[原别名](../tests/replay_search.py)，给所有来源的 `errors` 加“故障”“报错”，给 `owner` 加“维护人”。与[上轮回放](experiments/codex-aliases-rc14.json)的操作词完全一致。此处只调整测试目录配置，未给程序内置业务词典。实际团队应核对角色和操作含义再[配置别名](sidecar.md#用别名改善搜索)。

| 题目与查询来源 | 原别名 | 增加三个别名 |
| --- | ---: | ---: |
| [上一轮题目](codex-rc14.md) | 真实模型 67/75 | 原查询回放 73/75 |
| 本轮新题 | 新查询回放 69/75 | 真实模型 75/75 |

本轮模型的 75 个首搜目标均排第 1。将这批请求原样发给没有三个新增词的目录，6 项掉出前五。每一轮都是“容器 + 报错”和“发布 + 故障记录”两处。加词后没有原命中目标掉出前五。“流水线 + 维护人”和“集群 + 维护人”在本轮两种目录中排名相同。此对照只能量化固定查询的排序变化。新题与旧题用词、目标都不同，不能把两次真实模型得分的差距全部归因于别名。

## 正确率、用量与响应时间

| 指标 | Gateway 直连 | Sidecar |
| --- | ---: | ---: |
| 严格答案正确 | 60/60 | 60/60 |
| 首次业务调用正确 | 72/75 | 75/75 |
| 业务调用 | 78 | 75 |
| 搜索调用 | 0 | 65 |
| 会话操作 | 0 | 0 |
| 合计 MCP 调用 | 78 | 140 |
| 调用失败 | 0 | 0 |
| 任务超时 | 0 | 0 |
| 模型请求 | 262 | 352 |
| 总输入 token | 3,006,962 | 3,984,381 |
| 其中缓存输入 | 2,834,690 | 3,823,627 |
| 未缓存输入 | 172,272 | 160,754 |
| 输出 token | 8,724 | 12,388 |
| 中位耗时（秒） | 25.16 | 30.34 |
| P95 耗时（秒） | 34.10 | 42.06 |
| 累计耗时（秒） | 1,563.76 | 1,847.06 |

| 题型 | 每组任务 | 直连模型请求 | Sidecar 模型请求 | Sidecar 首搜前五 |
| --- | ---: | ---: | ---: | ---: |
| 指定工具名 | 12 | 46 | 68 | 12/12 |
| 自然语言 | 18 | 73 | 101 | 18/18 |
| 同名工具 | 15 | 62 | 84 | 15/15 |
| 两步关联 | 15 | 81 | 99 | 30/30 |

直连三轮均在第 20 题先查了客服单 `tickets.get`，之后改查工单 `issues.get`，再用返回的关联编号读构建历史。额外的请求本身返回了合法数据，业务选择计为首次错误。Sidecar 的 65 次搜索包含 15 次双查询，共返回 80 份非空结果。10 次按名称取定义，同一任务内没有重复按相同名称取定义或以相同字段重复搜索。[候选程序回放](experiments/codex-vocabulary-fixture-rc14.json)核对了 200 个工具在两个入口的返回值，以及本次 153 次业务调用和 80 个搜索列表的前五顺序。

两侧均延迟加载，三次校准都比无 MCP 多 6 个 token。60 对业务任务首轮输入逐对相同，各合计 646,879。初始定义节省比例不适用。两侧每对任务按请求序号对齐后，共有的 260 轮里 Sidecar 少用 67,301 个输入 token。另有 Sidecar 单侧 92 轮和直连单侧 2 轮，净多 1,044,720 个输入 token。序号对齐只用于核算，不能据此推断每一轮都在做相同的操作。

全程 Sidecar 净多 90 次模型请求，总输入多 977,419 个 token（32.51%），未缓存输入少 6.69%，输出多 42.00%，累计耗时多 18.12%。即便所有步骤首搜命中，搜索与执行分步仍有开销。输入总量和未缓存输入都不能单独用来推断费用。

## 方法与适用范围

在同一台 macOS arm64 主机使用 Codex CLI 0.177.3、真实 `gpt-6.3-astra` 模型和低推理强度。Gateway 为 rc.14 本机调试程序，Sidecar 为 macOS 候选归档内的发布构建。两端都是预登录的合成开发者，使用 20 个本地合成数据源、200 个只读工具。模型可以调用测试目录，不能操作个人应用、终端和其他 MCP。两条路径均要求有搜索入口时逐步搜索。没有额外项目说明。

[试题](../tests/vocabulary_cases.py)包含中英文各 10 题，每个来源各作为 1 道题的起点。题目及起始编号均与旧题不同，5 个关联关系沿用原合成目录。每轮分别执行 20 个业务任务，两条路径交替提交，各任务启动独立客户端。每轮另做无 MCP、直连和 Sidecar 单轮校准各一次。三轮共 129 个会话，最多并发 6 个，单会话时限 120 秒。运行期间同机还执行了隔离数据库和权限回归，时间包含进程启动、工具发现、网络和推理。累计耗时为各任务耗时相加。

采用[上一轮](codex-rc14.md)相同的[题目评分](../tests/codex_report.py)和[验收条件](../tests/codex_acceptance.py)。每个业务步骤检查调用工具、入参编号和返回值，两步题必须使用前一步返回的关联编号。严格答案要求仅回复正确结果值。每个步骤只计算首次返回的前五名，没搜索或搜索失败也计入分母。按 75 步合计，至少命中 68 步。首轮按[真实加载方式](acceptance.md#rc14-首轮输入的判定)单独评估。校准不纳入业务用量。

[程序和配置摘要](experiments/codex-vocabulary-deferred-rc14.json)中 `catalog` 包含工具名、描述和参数 schema。它无法区分别名配置。因此本组增加 `vocabulary`，同时固定完整的操作别名和试题。两个入口每轮都重新核对 200 个授权工具及实际下发的 `gatefinch/aliases`。结构观察使用本机固定响应，模型成绩来自[真实逐次记录](experiments/codex-vocabulary-rc14.jsonl)。此轮没有重跑 FastMCP 或小模型。

## 本地复核

第一条核对开跑时固定的 140 个文件，需在当时的源码归档内运行。该归档 SHA-256 为 `f2894b3654cd011f2db80a4b47fbb4d5102747bd0cf190f88ed3d6c9fcea4044`。后续本地模型复测扩展了两个脚本，保留了原始校验清单。后续命令从原始记录复算[验收结果](experiments/codex-vocabulary-acceptance-rc14.json)、分类统计和[输入差异](experiments/codex-vocabulary-cost-rc14.json)，无需模型额度。

```sh
shasum -a 256 -c docs/experiments/codex-vocabulary-rc14.sha256
data=docs/experiments/codex-vocabulary-rc14.jsonl
probe=docs/experiments/codex-vocabulary-deferred-rc14.json
python3 -B tests/codex_acceptance.py "$data" --discovery "$probe" --check
python3 -B tests/codex_paired_report.py "$data" --vocabulary
python3 -B tests/codex_input_cost.py "$data"
```

在相同构建上还能复核[业务结果与前五排序](experiments/codex-vocabulary-fixture-rc14.json)和[移除别名的回放](experiments/codex-vocabulary-replay-rc14.json)。需要本地 Gateway、解包后的 Sidecar 和 Codex CLI，后者只用于读取版本。回放会拒绝程序摘要不一致的别名对照。

```sh
python3 -B tests/codex_fixture_replay.py "$data" --gateway target/debug/gatefinch --sidecar "$SIDECAR"
python3 -B tests/vocabulary_replay.py "$data" --gateway target/debug/gatefinch --sidecar "$SIDECAR"
```

另起实验时先复核加载方式，单独保存记录。下方第二条命令调用真实模型，会使用当前 Codex 登录额度，输出路径必须尚不存在。模型行为、时延和缓存用量可能变化。

```sh
python3 -B tests/codex_discovery.py --vocabulary --sidecar "$SIDECAR" >target/vocabulary-discovery.json
uv run --no-project --python 3.12 --with opentelemetry-proto==1.46.2 \
  python -B tests/codex_paired.py --vocabulary --model gpt-6.3-astra --workers 6 \
  --sidecar "$SIDECAR" --output target/vocabulary-new.jsonl
```
