# Codex 直连与带初始化说明的 Rust Sidecar

2026 年 12 月 23 日 · macOS arm64 · rc.11 独立实验构建

**短说明版 Sidecar 答对 59/60，直连答对 60/60。Sidecar 总输入多 4.63%，首搜命中 63/75，未达 90%。** 首轮也未节省输入。保留现有候选包，不将这段说明设为默认。需要登录续期和本地目录管理时仍推荐 Sidecar。以这组 Codex 任务的用时和输入为先时，建议直连。

[早先的 27.32% 降幅](codex-intro.md#省下的输入来自哪里)来自同一 Sidecar 有无初始化说明的单轮对照。那次用测试适配器附上 255 个字符，终端会截断末尾。本轮将完整的 229 字符说明直接写入独立构建的 Rust Sidecar，与 Gateway 直连比较。两次实验的基准、说明长度、并发和重复次数都不同，不能相减推断收益。

## 实际模型结果

[129 条原始记录](experiments/codex-rc11-native.jsonl)的逐轮计数都与 CLI 汇总相符。下表只汇总 120 个业务会话，保留答错的任务。其余 9 个为首轮校准。

| 20 题各三轮 | 直连 | 短说明版 Sidecar |
| --- | ---: | ---: |
| 业务成功 / 严格只答正确值 | 60 / 60 | 59 / 59 |
| 每轮业务成功 | 20、20、20 | 19、20、20 |
| 每轮首搜前五命中（每轮 25 步） | 无显式搜索 | 21、20、22 |
| 首次业务调用正确 | 74/75 | 71/75 |
| 超时 | 0 | 0 |
| 模型请求 | 252 | 261 |
| MCP 请求 | 77 | 160 |
| 其中业务调用 | 77 | 78 |
| 输入 token，含缓存 | 2,875,950 | 3,009,108 |
| 未缓存输入 | 166,655 | 173,559 |
| 输出 token | 8,377 | 9,015 |
| 中位用时（秒） | 27.22 | 27.35 |
| P95 用时（秒） | 38.00 | 38.40 |
| 累计用时（秒） | 1,661.81 | 1,749.39 |

两组都答对的 59 对中，直连快 40 次，Sidecar 快 19 次。全样本 Sidecar 累计用时增加 5.27%，未缓存输入增加 4.14%。未测量实际账单。两组成功率差 1.67 个百分点，满足最多落后 5 个百分点的要求。

## 总输入花在哪里

每道题把双方的第 1 次请求对齐，再对齐第 2 次，依次类推。双方都有的 232 轮里，Sidecar 多 17,961 个输入 token。其余请求直连 20 轮用去 234,595 个，Sidecar 29 轮用去 349,792 个，相差 115,197 个。两项相加共多 133,158 个。此拆分只按请求顺序计数，无法从用量还原某一轮的具体工作。

| 题型 | 直连请求 | Sidecar 请求 | 直连输入 | Sidecar 输入 | 输入差额 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 指定名称 | 48 | 41 | 535,349 | 461,155 | −74,194 |
| 自然语言 | 66 | 85 | 758,695 | 991,356 | +232,661 |
| 同名工具 | 60 | 56 | 679,482 | 640,749 | −38,733 |
| 两步查询 | 78 | 79 | 902,424 | 915,848 | +13,424 |

**自然语言查询是本次额外输入的主要来源。** 这类题 18 次任务均答对，但 Sidecar 首搜只命中 11/18，发出 33 次搜索。全样本 82 次搜索中，15 次同时检索两步，总计返回 97 组结果，其中 7 组为空。按精确名称查参数定义 17 次。同一题内重复查同名参数定义 0 次，重复提交相同搜索字段 0 次。多轮改写和选错意图仍会增加输入。

每轮单独对比未接 MCP 的基准，直连增加 6 个输入 token，短说明版增加 62 个。60 对业务任务的首轮也都相差 56 个。这个客户端[延迟发现工具](codex-paired.md#本机首轮目录检查)，没有单列首轮工具定义用量。不能按 200 个与 5 个工具的数量差推算节省比例。

## 失败与回放

- 首轮第 12 题要查构建状态。模型搜索了 `build + get`，执行 `builds.get` 后直接作答，漏掉 `builds.status`。另外两轮答对。同题的另外两次成功没有抵消这次失败。
- 中文题共 39 步，首搜命中 27 步。英文题 36 步全部命中。第 6 题“仓库＋故障报错”和第 8 题“主机＋日常维护人”三轮都首次返回空列表，之后改写查询成功。其他失分涉及工具用途、资源选择和两步次序。按原[评分规则](../tests/codex_report.py)，只有完成正确的当前业务步骤才推进步骤编号。第 2 轮第 20 题在完成第一步前已查到第二步工具，未在推进后再次搜索，该步计为未搜。
- [完整回放](experiments/codex-native-replay-rc11.json)在两份本机构建的 Gateway 上各核对 200 对工具结果、155 次业务调用、82 次搜索和 97 组候选顺序。两份构建结果一致。实际模型只连接了原始记录指定的那一份。
- [别名回放](experiments/codex-native-aliases-rc11.json)仅在隔离配置中给所有来源的 `errors` 增加“故障、报错”，给 `owner` 增加“维护人”。保留相同查询和程序，两次回放均将上述 6 次空列表改为目标排首位，原先命中的步骤没有丢失。回放命中 69/75，未请求模型或执行任何业务调用。别名来自看过的错题，不能据此推断新任务的成功率、用时或输入节省。该配置也无法纠正把状态查成详情的意图错误。

## 实验条件

- Codex CLI 0.177.3，`gpt-6.3-astra`，低推理等级。20 道[合成只读题](../tests/fresh_cases.py)各测三轮。沿用以前的题库，未引入新题。每个任务独立启动临时 Codex 会话，无项目指引，禁用外部工具。两条路径使用相同的任务指令、演示权限和 200 个工具，目录摘要保持一致。
- 直连为 Streamable HTTP，实验版为 Rust stdio Sidecar 连接同一版本 Gateway。每轮为两条路径分别启动隔离实例，轮换任务提交顺序，最多同时运行 6 个任务，单题限时 120 秒。累计用时为各进程耗时的和，包含启动时间。并发、缓存和网络都会影响结果。
- 使用固定的 macOS arm64 Gateway 调试版和 Sidecar 发布构建副本。只给实验版加入[一处 Rust 补丁](experiments/codex-native-rc11.patch)。[本机固定响应检查](experiments/codex-native-envelope-rc11.json)确认说明的 229 个字符均发送到回环端点，5 个工具定义保持一致。这项检查没有模型推理。真实模型记录只保留合成调用、计数和摘要。
- 首次启动在演示端点就绪前超时，记录为零，尚未发起模型请求。使用独立临时目录检查 6 次启动后再跑完整三轮。运行前后校验源文件和可执行文件，没有在任务中途换版。

## 离线复核

解压相应版本的源码，在**未应用补丁**的目录下运行。需要 Python 3.11 或更高版本。加入 `--check` 后，任何未达标的指标都会使评分命令返回 1。

```sh
shasum -a 256 -c docs/experiments/codex-rc11-native.sha256
data=docs/experiments/codex-rc11-native.jsonl
python3 -B tests/codex_paired_report.py "$data" --fresh
python3 -B tests/codex_input_cost.py "$data"
```

若保留了本次使用的两份程序，可将 `GATEWAY` 和 `SIDECAR` 指向对应文件后回放。别名实验只重做查询，要求程序摘要与原始记录完全相同。

```sh
python3 -B tests/codex_fixture_replay.py "$data" --gateway "$GATEWAY" --sidecar "$SIDECAR"
python3 -B tests/codex_alias_replay.py "$data" --gateway "$GATEWAY" --sidecar "$SIDECAR"
```

## 重新进行模型对照

仅在另一份独立的源码副本里应用补丁。在已登录 Codex 的 macOS arm64 测试机运行。最后一条命令会消耗模型额度，创建 120 个独立业务会话和 9 个校准会话。输出文件需使用新路径。重新编译或更换客户端后，程序摘要、缓存和模型结果可能改变。

```sh
cargo build --locked -p gatefinch
git apply --check docs/experiments/codex-native-rc11.patch
git apply docs/experiments/codex-native-rc11.patch
cargo build --locked -p gatefinch-sidecar --release --target aarch64-apple-darwin
uv run --no-project --python 3.12 --with opentelemetry-proto==1.46.2 \
  python -B tests/codex_paired.py --fresh --workers 6 --model gpt-6.3-astra \
  --gateway target/debug/gatefinch \
  --sidecar target/aarch64-apple-darwin/release/gatefinch-sidecar \
  --output target/repeat-native.jsonl
```
