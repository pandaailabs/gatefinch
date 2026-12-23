# rc.13 用 Codex CLI 和本地模型对照两种接入方式

更新见 [rc.14 本地新题和搜索复核](codex-local-vocabulary.md)。下文保留 rc.13 的题目和结果。

**本机内联工具定义时，Sidecar 总输入低 61.69%，两边各答对 36/60。首搜前五命中 44/75，未达到 90%。** Sidecar 的未缓存输入高 43.08%，调用和耗时也更多。不能据此推断费用下降，或把节省比例套用到云端 Codex。

| 业务任务合计，三轮各 20 题 | 直连 Gateway | Sidecar |
| --- | ---: | ---: |
| 逐轮答对 | 12、12、12 | 14、10、12 |
| 答对且只输出目标值 | 21/60 | 34/60 |
| 精确名称、自然语言、同名、两步分别答对 | 6/12、15/18、9/15、6/15 | 12/12、12/18、9/15、3/15 |
| 每题首轮工具定义 tokens | 14,400 | 788 |
| 平均每题首轮全部输入 tokens | 17,510 | 3,898 |
| 总输入 tokens，含缓存 | 3,610,647 | 1,383,352 |
| 未缓存输入 tokens | 38,841 | 55,573 |
| 输出 tokens | 6,159 | 13,699 |
| 模型请求数 | 204 | 320 |
| MCP 调用数 | 153 | 276 |
| 其中搜索 / 业务调用 | 0 / 153 | 180 / 96 |
| 累计秒数 | 560.17 | 828.06 |
| 中位 / P95 秒数 | 7.60 / 18.78 | 11.75 / 23.28 |
| 达到九轮限制 / 混合输出 / 超时 | 9 / 0 / 0 | 16 / 1 / 0 |

### 哪些输入省下来了

1. 60 对同题的首轮各少 13,612 tokens，合计少 816,720。63 对首轮请求（含 3 对校准）移除实验工具后的输入量全部相同。仅工具定义减少 94.53%。三轮单独的校准均为无 MCP 2,683、直连 17,511、Sidecar 3,899，连同共用助手一起计入的 MCP 增量减少 91.8%。
2. 按题对齐的 183 轮中，直连输入 3,231,758，Sidecar 输入 760,567，含首轮共少 2,471,191。直连另有 21 轮，Sidecar 另有 137 轮。这些未配对轮次抵消 243,896，最终净减少 2,227,295。两边都成功的 26 题中，输入从 965,857 降至 404,430，仍少 58.13%，模型请求从 55 次增至 98 次。
3. Sidecar 的 180 次搜索中，19 次没有候选，8 次使用了同一任务中已出现过的检索字段，按名称请求 21 次，没有重复请求同名参数。两步题的首搜只命中 13/30。直连有 6 题在已取得目标值后仍继续调用，额外发起 42 次调用，最终均失败。Sidecar 取得目标值的 36 题都没有再调用。
4. 129 项均保留推理服务逐轮用量，103 项有 CLI 完成事件并且总量相符。达到上限的 25 项和混合输出的 1 项没有可核对的 CLI 总量。首搜和全量 CLI 核对两项未通过，未放宽验收标准。
5. [无模型回放](experiments/codex-local-replay-rc13.json)逐个比较了两条路径的 200 对返回值，复现 249 次业务调用和 177 次搜索。另 3 次搜索因入参非法而失败，精简记录没有保存原始参数，无法重放。失败仍计入总数。

## 输入量怎么算

[本机采集](experiments/codex-inline-local-rc13.json)确认 Codex CLI 0.177.3 在本次本地模型配置下内联整个工具列表。直连 Gateway 暴露 200 个业务工具，Sidecar 暴露 5 个入口。控制组不接 MCP。采集工具列表用固定响应，本次[逐题记录](experiments/codex-local-rc13.jsonl)另用真实本地模型推理。

- **工具定义占用**。对首个请求按相同聊天模板分别计算带和不带实验工具的输入量。仅移除实验命名空间，保留两边共有的 3 个资源助手。核对带工具的结果和模型实际报告的首轮输入，逐题对比两边移除实验工具后的输入量。独立的不接 MCP 组还会少掉资源助手，单列校准值。
- **总输入**。对每次模型实际接收的完整上下文求和，包括缓存命中、失败和重试。两边都答对的同题另列，不从主结果删题。第 1 到第 N 轮按请求序号对齐，N 取两边轮次的较小值，单方多出的轮次单列。按序号配对不保证处于同一业务步骤。
- **正确性**。每步工具、请求 ID、返回 ID、业务值和跨步关联都必须匹配，最终回答也须包含目标值。拿到答案后继续调用导致超限仍算失败。所有应选工具的步骤都进入首搜分母，未发起搜索也会失分。

[延迟加载配置](experiments/codex-discovery-rc13.json)只验证请求结构。[此前的云端 Codex 对照](codex-native.md)是不同模型和加载方式，首轮没有节省，三轮总输入增加 4.63%。已有客户端能延迟加载、工具较少或重视耗时时，可以直接连 Gateway。需要跨客户端管理登录、续期和授权目录时，推荐 Sidecar。

## 兼容问题和检索偏差

rc.12 的 `run.arguments` 声明为对象，Codex 内联请求补了 `properties: {}`。本地推理时观察到反复生成空对象。rc.13 在[嵌套参数](../crates/gatefinch-sidecar/src/tools.rs)上显式指定 `additionalProperties: true`，外层仍只允许 `name` 和 `arguments`。Gateway 保留逐次鉴权和上游参数校验。没有参数的合法工具仍可传空对象。

[36 次参数生成](experiments/codex-arguments-rc13.json)从同一 Codex 客户端采集两版签名，校验两者只差上述一项，再对字符串、字符串和整数、嵌套对象与数组各跑 3 个种子。每次只给一个工具，直接要求模型按指定参数生成调用，未执行业务操作。旧版 9/9 都是空对象，新版 9/9 精确匹配。两个额外对照中，移除空的 `properties` 后 9/9 精确匹配，显式关闭额外属性后 9/9 为空。本次完整任务中 96 次 Sidecar 业务调用没有空参数。结论仅涉及这一客户端、模型和推理服务组合。

[第 12 题的事后检索](experiments/codex-local-lookup-rc13.json)复用了相同的 200 个工具和别名。模型把编号前缀 `CI` 也填进 `resource`，短字符串恰好匹配 `incidents` 内部的两个字母，唯一命中 `incidents.status`。只去掉编号，误命中仍在。用题目原词“构建”或指定 `source=builds` 能唯一命中 `builds.status`。这 8 次仅调用搜索，未改动模型得分。下一步可验证短英文词边界和显式别名，同时保留中文复合词与原有写工具限制。

## 复核方法和限制

- 20 道[既有中英文题](../tests/fresh_cases.py)每种入口跑 3 轮，另有 9 次校准。相同工具权限、目录、已登录身份和只读指令。第 2 轮交换入口顺序。每项使用独立的临时 Codex 配置。复用过的样本不代表新题泛化能力。
- 预试时，默认长指令下 rc.12 第 1 题连续搜索到上限。改用[同一份只读指令](../tests/codex_local.py)后，旧版第 1、8、16 题仍到上限。试加对象声明后前两题成功，第 16 题继续调用。预试用于定位问题，排除在 129 条记录之外。没有用这三题估算升级前后的整体成功率。
- macOS arm64，llama-server b8960，Qwen3.5-4B-Q4_K_M，模型文件 SHA-256 为 `00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4`。三轮种子 7124 至 7126，温度 0.15，单次输出上限 192 tokens，每项最多 9 次推理、150 秒。计时含 CLI 启动、模板核算和工具往返。期间有本地构建和虚拟机活动，缓存复用与顺序也影响耗时。
- 该版本 llama-server 的 Responses 接口无法直接处理 Codex 工具命名空间。[实验适配器](../tests/codex_local_transport.py)将工具展平为函数，保留函数描述、参数和严格模式，省略命名空间说明，将开发者消息并入系统消息。仅转发单个实验工具调用，混合输出、一次多个调用或选择其他工具均终止并记录。适配器仅用于测试，运行 Gateway 和 Sidecar 无需 Python。
- 复查原实验源码校验值时请使用 rc.13 源码包。后续版本仍能从原始记录复算指标，源码已发生变化。
- [源码校验清单](experiments/codex-local-rc13.sha256)覆盖 Rust、锁文件、任务、采集和评分代码。程序和目录的哈希随每条记录提供。先离线复算，`--check` 在有未达标项时返回 1。

```sh
shasum -a 256 -c docs/experiments/codex-local-rc13.sha256
data=docs/experiments/codex-local-rc13.jsonl
python3 -B tests/codex_local_report.py "$data"
python3 -B tests/codex_input_cost.py "$data"
python3 -B tests/codex_local_report.py "$data" --check
```

要重新推理，在隔离测试机准备上述模型、客户端、Python 3.12 或更新版本和两版 Sidecar。在一个终端启动模型，另一个终端运行测试。设置 `MODEL_FILE`、`SIDECAR`、`PREVIOUS_SIDECAR` 分别指向本地模型、rc.13 和 rc.12 程序。Gateway 默认使用 `target/debug/gatefinch`。

```sh
llama-server -m "$MODEL_FILE" --alias local-gatefinch --host 127.0.0.1 \
  --port 18080 --ctx-size 32768 --parallel 1 --jinja --reasoning off \
  --no-webui --threads 4 --cache-ram 2048 --checkpoint-every-n-tokens 1536 \
  --temp 0.15 --seed 7124
```

```sh
cargo build --locked -p gatefinch
out=$(mktemp -d)
python3 -B tests/codex_local.py --sidecar "$SIDECAR" --port 18080 --output "$out/local.jsonl"
python3 -B tests/codex_local_report.py "$out/local.jsonl"
python3 -B tests/codex_argument_check.py --port 18080 --control "$PREVIOUS_SIDECAR" --sidecar "$SIDECAR"
python3 -B tests/codex_fixture_replay.py "$out/local.jsonl" --gateway target/debug/gatefinch --sidecar "$SIDECAR" --allow-partial
```
