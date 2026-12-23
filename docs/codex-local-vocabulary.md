# rc.14 本地 Codex 与 Qwen3.5-4B 三轮复测

**该组合未通过验收。** 直连 Gateway 答对 38/60，Sidecar 答对 40/60。Sidecar 首搜前五命中 43/75，目标至少 68 步。内联工具定义少了 94.53%，整批总输入少 71.65%，未缓存输入多 25.65%。使用延迟加载的[主力 Codex 结果](codex-vocabulary.md)单独报告。

## 哪些步骤没有命中

[后续分步说明实验](codex-step-guide.md)单独跑了 20 对任务。明确读取后再查下一步时，命中首搜的后续步骤由 0/5 提高到 4/5，关联题答对仍为 2/5。之后在[另一组三轮实验](codex-step-matrix.md)中同时启用分步说明和两个资源别名。下表保留原三轮记录。

| 首次选工具的结果 | 步数 |
| --- | ---: |
| 命中前五 | 43 |
| 有候选但目标未进前五 | 13 |
| 搜索返回空列表 | 1 |
| 调用搜索失败 | 0 |
| 已到该步骤，未分配到首次搜索 | 12 |
| 前一步未完成，未走到这一步 | 6 |

每轮 20 题，共 25 次选工具。三轮分别命中 14、15、14 步。只要首次搜索没有命中就计入缺口，后续改查或答对不回填。18 步未分配到首次搜索，仍计入分母。详见[按步骤复算](experiments/codex-local-vocabulary-steps-rc14.json)。

[逐步复核](codex-pair-schema.md)发现，上表 12 步中有 9 步的目标已在首次读取前出现。两次独立搜索都发生在第一次正确读取前时，评分器将它们归给第一步。只有显式的双查询才会在一次搜索中分配两步。保留首搜原分，另记首次尝试前可见 54 步、不可见 4 步、未尝试 17 步。

[同一构建的回放](experiments/codex-local-vocabulary-replay-rc14.json)核对两个入口的 200 对参考响应、168 次搜索和 296 次成功的业务调用。另有一次调用被拒绝。用当时记录的工具名 `errors.details` 和合成编号重试，仍返回 `denied`。记录只保留了这两个参数。所有搜索均可回放。评分始终使用未修改的[原始记录](experiments/codex-local-vocabulary-rc14.jsonl)。

## 任务结果与输入用量

| 三轮累计，校准除外 | 直连 Gateway | Sidecar |
| --- | ---: | ---: |
| 每轮业务答对，分母各 20 | 13、13、12 | 12、14、14 |
| 答对且仅输出目标值 | 15/60 | 40/60 |
| 按工具名、自然语言、同名、关联两步依次答对 | 12/12、11/18、12/15、3/15 | 9/12、10/18、15/15、6/15 |
| 首次业务调用正确 | 54/75 | 50/75 |
| 业务调用 | 219 | 78 |
| 搜索调用 | 0 | 168 |
| 合计 MCP 调用 | 219 | 246 |
| 调用失败 | 0 | 1 |
| 模型请求 | 261 | 293 |
| 每题初始工具定义 token | 14,400 | 788 |
| 总输入 token | 4,707,183 | 1,334,721 |
| 缓存输入 token | 4,665,192 | 1,281,959 |
| 未缓存输入 token | 41,991 | 52,762 |
| 输出 token | 8,748 | 11,694 |
| 中位耗时（秒） | 8.23 | 10.39 |
| P95 耗时（秒） | 18.75 | 20.3 |
| 累计耗时（秒） | 620.2 | 707.95 |

[逐轮用量](experiments/codex-local-vocabulary-cost-rc14.json)显示 60 对任务首轮都少 13,612 个输入 token，合计 816,720 个。两侧按同题请求序号配对，共 203 对，共享序号部分含首轮，Sidecar 少 2,738,024 个输入 token。直连还有 58 次未配对请求，Sidecar 还有 90 次。缓存取决于本地前缀复用和运行顺序，不能由总输入直接推算费用。

两边都答对的 27 对任务中，直连使用 1,034,111 个输入 token，Sidecar 使用 433,836 个。直连在 54 题中拿到目标值，之后还有 15 题继续调用工具。Sidecar 在 45 题中拿到目标值，其中 5 题继续调用。成功率按完整任务判断，两条入口相差 3.33 个百分点，按“最多落后 5 个百分点”的标准达标。

## 限制与复核

- 2026 年 12 月 23 日，macOS arm64、Codex CLI 0.177.3、llama-server b8960、Qwen3.5-4B-Q4_K_M。模型文件 SHA-256 为 `00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4`。同一组[合成题目](../tests/vocabulary_cases.py)、三个新增操作别名、同一份[只读说明](../examples/codex/inline.md)，两种入口分别跑三轮，种子为 7124、7125、7126，第二轮交换先后顺序。前两轮有部分时间与本机打包和隔离虚拟机测试重叠，耗时仅供参考。
- [实验适配器](../tests/codex_local_transport.py)展开工具命名空间。输入计量在真实模型请求中对同一模板移除实验工具复算。[固定响应观测](experiments/codex-local-vocabulary-discovery-rc14.json)只核对工具暴露结构，不带追加说明，不计业务成绩。相比 [rc.13](codex-local.md)，题目、别名、程序和说明均有变化，无法把差异归因于其中一项。
- [完整报告](experiments/codex-local-vocabulary-report-rc14.json)保留 120 次业务和 9 次校准的推理服务用量。任务超时 0 次。31 次达到九轮上限，3 次生成实验范围外的调用被适配器拦下。CLI 汇总与服务计量匹配 95/129，未完成会话保留在主结果中。[验收记录](experiments/codex-local-vocabulary-acceptance-rc14.json)同时标记首搜与 CLI 核对未通过。
- [开跑时的源码清单](experiments/codex-local-vocabulary-rc14.sha256)共 144 项。随后修改了日志、组织登录和 Codex 实验脚本。13 个脚本的原始版本分布在[基础归档](codex-vocabulary.md#本地复核)和本地模型实验归档中。后者的 SHA-256 为 `257e38100785d903d4ec406fee7d3246db80e4469b2e79a4bc4c5c85444b9f73`。下列命令只在临时副本中[还原 13 个脚本](experiments/codex-local-vocabulary-sources-rc14.diff)，校验全部 144 项。后续复算继续使用当前目录的程序。最后一条命令预期返回 1。

```sh
original=$(mktemp -d)
cp -R Cargo.lock Cargo.toml crates tests examples "$original/"
(cd "$original" && patch -p1) < docs/experiments/codex-local-vocabulary-sources-rc14.diff
(cd "$original" && shasum -a 256 -c -) < docs/experiments/codex-local-vocabulary-rc14.sha256
data=docs/experiments/codex-local-vocabulary-rc14.jsonl
python3 -B tests/codex_local_report.py "$data"
python3 -B tests/codex_inline_audit.py "$data"
python3 -B tests/codex_input_cost.py "$data"
python3 -B tests/codex_acceptance.py "$data" --check
```

如保留了匹配哈希的两个可执行文件，运行 `python3 -B tests/codex_inline_audit.py "$data" --gateway target/debug/gatefinch --sidecar "$SIDECAR"` 核对目录和调用。另起实验时按[本地模型启动步骤](codex-local.md#复核方法和限制)准备同一模型，再使用新的输出路径。模型输出和用量有波动。

```sh
out=$(mktemp -d)
python3 -B tests/codex_local.py --sidecar "$SIDECAR" --port 18080 --vocabulary --inline-guide --output "$out/local.jsonl"
```
