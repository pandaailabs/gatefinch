# rc.14 的 Codex 直连与 Sidecar 对照

**两条路径各答对 60/60，均无超时。** 在 60 对任务中，直连有 58 对更快。Sidecar 首搜前五命中 67/75（89.33%），距 90% 门槛差 1 步。[第 6 节](../GOAL.md#6-里程碑与完成标准)的首轮输入、业务成功率和计量要求通过，首搜未通过。

需要统一管理浏览器登录、续期和会话恢复时，推荐 Sidecar。若 Codex 客户端能可靠处理认证，且优先考虑耗时和总输入，这组测试支持直连 Gateway。

## 三轮实测

| 指标 | Gateway 直连 | Sidecar |
| --- | ---: | ---: |
| 严格答案正确 | 60/60 | 60/60 |
| 首次业务调用正确 | 73/75 | 74/75 |
| 业务调用 | 77 | 76 |
| 搜索调用 | 0 | 81 |
| 会话状态查询 | 0 | 1 |
| MCP 调用总计 | 77 | 158 |
| 失败调用 / 任务超时 | 0 / 0 | 0 / 0 |
| 模型请求 | 253 | 355 |
| 总输入 token | 2,902,721 | 4,027,630 |
| 其中缓存输入 | 2,704,765 | 3,852,569 |
| 未缓存输入 | 197,956 | 175,061 |
| 输出 token | 8,129 | 12,625 |
| 中位用时（秒） | 23.68 | 28.59 |
| P95 用时（秒） | 29.59 | 35.19 |
| 累计用时（秒） | 1,461.07 | 1,750.84 |

直连在第 2、3 轮的第 20 题均先查了客服单，随后改查工单。Sidecar 在第 2 轮的第 16 题多查了一次主机详情。三次多余调用都返回了有效结果，因此协议错误计数为零，首次业务调用正确率仍然扣分。

## 首轮相同，全程输入为何多 38.75%

[客户端结构观察](experiments/codex-deferred-rc14.json)使用本机固定响应。两条路径首轮都未内联业务定义，后续分别发现 200 个和 5 个工具名。真实模型三轮校准中，两边都比无 MCP 多 6 个 token。60 对题的首轮输入逐对相同，各合计 646,823。按[加载方式](acceptance.md#rc14-首轮输入的判定)验收时，定义节省率不适用。旧版计算的 0% 反映两组校准增量相同。

按每对任务的请求序号对齐，双方共有的 253 轮中，Sidecar 少用 68,495 个输入 token。额外的 102 轮共带来 1,193,404 个输入 token，净增 1,124,909。按请求序号对齐只用于核对数量，两边的同序号请求可能在执行不同的步骤。未缓存输入减少 11.57%，输出增加 55.31%，累计耗时增加 19.83%。费用取决于模型和缓存计价方式。

81 次搜索包含 14 次双查询，共返回 95 份列表，其中 7 份为空。14 次按完整名称获取定义，同一任务内没有重复按相同名称取定义，也没有按记录的相同字段重复搜索。即使只看每步首搜都命中的 52 对任务，Sidecar 仍多 82 轮，总输入多 35.98%。这说明优化漏查只能解决一部分开销。测试提示要求提供搜索工具时先搜索，结果受该流程影响。

## 8 次首搜漏查

三轮依次命中 23、22、22 步，每轮 25 步。英文任务 36/36，中文任务 31/39。所有步骤都有搜索记录。

| 题型 | 每组任务 | 直连模型请求 | Sidecar 模型请求 | Sidecar 首搜前五 |
| --- | ---: | ---: | ---: | ---: |
| 指定工具名 | 12 | 46 | 66 | 12/12 |
| 自然语言 | 18 | 72 | 105 | 12/18 |
| 同名工具 | 15 | 56 | 84 | 15/15 |
| 两步关联 | 15 | 79 | 100 | 28/30 |

- 第 6、8 题每轮都漏查。模型搜“仓库 + 故障报错”和“主机 + 日常维护人”，原目录缺少匹配的操作词。按已有[别名配置](sidecar.md#用别名改善搜索)给对应操作增加“故障”“报错”“维护人”，用相同请求[离线回放](experiments/codex-aliases-rc14.json)，6 次都从未命中升至第 1 名，已有命中无损失。回放为 73/75，未调用模型，真实首搜仍按 67/75 计。
- 第 16 题第二步要查主机历史。第 2 轮先搜主机详情，第 3 轮先搜任务调度的关联主机。两次都需要纠正查询意图。将详情、关联和历史合为一个别名会误导其他任务。

用候选包内的 Sidecar 和同一 Gateway [复核](experiments/codex-replay-rc14.json)全部 200 个工具在两条路径的返回值。随后重放本轮 153 次业务调用、81 次搜索和 1 次状态检查，全部业务结果和 95 个列表的前五顺序与记录相符。

## 测量范围

2026 年 12 月 23 日，在 macOS arm64 上使用 Codex CLI 0.177.3、`gpt-6.3-astra` 和低推理强度。使用真实模型，Gateway、Sidecar、账号、上游和业务数据均在本机隔离运行。[20 道中英文题](../tests/fresh_cases.py)沿用 rc.10 的题目，包含 5 道两步题。这是同题回归，不代表新题泛化。每轮同一权限、200 个工具和[同一组别名](../tests/replay_search.py)，两条路径分别执行 20 个任务，交替安排先后。另有无 MCP、直连和 Sidecar 各一次校准。三轮共 129 个独立会话，最多并发 6 个，单次时限 120 秒。未添加额外项目说明。

Sidecar 来自 macOS 发布候选包，Gateway 是同版 macOS 调试构建。各轮记录客户端版本、程序与目录摘要。Linux 候选包的安装和运行检查见[另一次验证](acceptance.md#rc14-试用与回归)。本轮没有重跑[rc.9 的 FastMCP 对照](codex-three-way.md)。

[评分脚本](../tests/codex_report.py)核对工具名、输入编号、返回编号和结果值，检查第二步是否正确使用第一步关联编号，最后验证回答。严格答案还要求只回复正确值。首搜按每个业务步骤最早返回的前五项计算，未搜索和失败均保留。每个会话的逐轮输入、输出总和须与 CLI 记录相符。两条路径的计时均包括启动客户端、工具发现、网络和推理，累计时间按会话相加。并发和同期的 Keycloak 测试可能影响端到端耗时。

## 复核

下面的命令只读取[原始合成任务记录](experiments/codex-rc14.jsonl)和[首轮结构观察](experiments/codex-deferred-rc14.json)。第一条校验命令用于本轮原始源码归档（SHA-256 为 `2443633ead6311348fe5a98ffe9a3c4c1b4a0d5bbc8a6bf251548f59f17076cf`）。后续的[别名新题](codex-vocabulary.md)扩展了测试脚本，可以在新归档中直接执行后三条命令复核历史指标。结果可比对[验收数据](experiments/codex-acceptance-rc14.json)和[按请求序号拆分的输入](experiments/codex-cost-rc14.json)。旧版百分比条件仍保留在 `original_criteria` 中。

```sh
shasum -a 256 -c docs/experiments/codex-rc14.sha256
data=docs/experiments/codex-rc14.jsonl
python3 -B tests/codex_paired_report.py "$data" --fresh
python3 -B tests/codex_input_cost.py "$data"
python3 -B tests/codex_acceptance.py "$data" --discovery docs/experiments/codex-deferred-rc14.json --check
```

上述最后一条验收命令应返回 1。程序和目录匹配，首搜未过线，故 `pinned_comparison` 为真，`verified_for_pinned_inputs` 为假。

如有本次构建的两个可执行文件，还可在本机核对[工具结果和搜索顺序](experiments/codex-replay-rc14.json)及[别名回放](experiments/codex-aliases-rc14.json)。将 `SIDECAR` 指向解包后的程序。回放无需调用模型，别名实验会检查程序摘要。

```sh
python3 -B tests/codex_fixture_replay.py "$data" --gateway target/debug/gatefinch --sidecar "$SIDECAR"
python3 -B tests/codex_alias_replay.py "$data" --gateway target/debug/gatefinch --sidecar "$SIDECAR"
```

需要重新调用模型时，以下命令会使用当前 Codex 登录的额度。需要已构建的 Gateway 和独立 Sidecar，输出文件须不存在。若客户端、程序、模型或目录有变动，需要重新进行[加载方式观察](acceptance.md#rc14-首轮输入的判定)。原始用量和延迟可能变化。

```sh
uv run --no-project --python 3.12 --with opentelemetry-proto==1.46.2 \
  python -B tests/codex_paired.py --fresh --model gpt-6.3-astra --workers 6 \
  --sidecar "$SIDECAR" --output target/paired-new.jsonl
```
