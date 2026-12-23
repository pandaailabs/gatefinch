# 4B 模型使用分步说明和资源别名的三轮对照

**这套配置未通过验收。** Sidecar 首次搜索前五命中 58/75，目标至少 68 步。按最终业务结果，直连答对 52/60，Sidecar 答对 42/60，差 16.67 个百分点。Sidecar 的初始工具定义少 94.53%，总输入少 59.50%，未缓存输入多 34.03%。

## 首搜与整题为何不同

[原三轮](codex-local-vocabulary.md)中关联题的第二步首搜命中 0/15，这次为 11/15。关联题最终答对从 6/15 变为 7/15。两次同时改变了说明和别名，不能把差异归结给单个因素。[单轮说明对照](codex-step-guide.md)和[三种检索器的同词回放](codex-keyword-replay.md)分别检查提示变化和检索影响。

[按相同步骤对齐三轮](experiments/codex-step-matrix-stability-rc14.json)，25 个目标步骤中有 18 个三轮都命中，5 个三轮均未命中，其余 2 个只在部分轮次命中。逐步计分保留未发起搜索和前一步未完成的情况。首搜缺口 17 步，其中 13 步返回了其他候选，3 步没有搜索，1 步因前一步未完成而未到达。[每轮明细](experiments/codex-step-matrix-steps-rc14.json)不以后续重试回填。

### 哪些步骤反复出错

| 三轮均未命中的步骤 | 原始轨迹中观察到的情况 |
| --- | --- |
| 第 1 题，任务备注 | 三次都选择了实验范围外的工具，适配器拦截，未执行搜索。 |
| 第 6 题，容器报错 | 三次都搜了 `container details`，丢失了报错这一操作。 |
| 第 10 题，软件包备注 | 三次都搜了 `PKG-3063 备注`。编号和资源词混在一起，新增的 `pkg` 别名没有解决问题。 |
| 第 11 题，部署状态 | 三次都搜了 `deployment details`，没有明确要求状态。 |
| 第 16 题第二步，部署故障 | 三次都使用了 `release`，操作为 `bugs` 或 `details`。 |

仅第 20 题的两步在三轮之间有命中变化。两次以工单和详情开头的搜索都命中，两次关联构建搜索也都命中。另一次只用工单编号和 details，没有读到第一条记录。可见更换检索器不能补回所有未发起的查询，对实际发出的查询则应分开检验。

### 读到答案后发生了什么

Sidecar 失败的 18 题按以下顺序互斥计数。

1. 8 题已从正确工具读到最终值，随后又发出了合计 32 次 MCP 调用，最终未通过业务结果检查。直连也有 3 题出现这种情况，追加了 21 次调用。
2. 2 题所有步骤首搜都命中，仍未读到最终值。
3. 其余 8 题未读到最终值，且至少有一步首搜没有命中。这里包含未搜索的步骤，无法单独判定检索器的责任。

## 业务结果和成本

| 三轮共 60 对，校准除外 | 直连 Gateway | Gatefinch Sidecar |
| --- | ---: | ---: |
| 每轮答对，分母各 20 | 18、17、17 | 14、14、14 |
| 明确名称、自然语言、同名操作、关联题答对（分母 12、18、15、15） | 12、15、15、10 | 9、14、12、7 |
| 每轮首搜命中，分母各 25 | 无搜索 | 20、18、20 |
| 首次业务调用正确，分母 75 | 66 | 59 |
| 答对且只返回目标值 | 42 | 42 |
| 读到正确最终值 | 55 | 50 |
| 读到最终值后继续调用 | 3 | 8 |
| 模型请求 | 168 | 270 |
| MCP 调用 | 112 | 219 |
| 其中搜索 | 0 | 135 |
| 其中业务调用 | 112 | 84 |
| 超时 | 0 | 0 |
| 每题初始工具定义 token | 14,400 | 788 |
| 总输入 token | 3,010,752 | 1,219,417 |
| 未缓存输入 token | 36,944 | 49,517 |
| 输出 token | 4,720 | 10,899 |
| 中位耗时（秒） | 5.98 | 7.63 |
| P95 耗时（秒） | 12.61 | 18.95 |
| 累计耗时（秒） | 407.99 | 574.92 |

[原始记录](experiments/codex-step-matrix-rc14.jsonl)、[完整报告](experiments/codex-step-matrix-report-rc14.json)和[逐轮用量](experiments/codex-step-matrix-cost-rc14.json)保留全部失败。129 个会话包括 9 次校准。推理服务日志的 447 次请求与样本逐次核对输出 token，逐会话核对未缓存输入 token。CLI 汇总核对通过 113/129，13 次达到九轮上限，3 次实验外调用被拦截。推理服务的计数不替代 CLI 核对。[验收记录](experiments/codex-step-matrix-acceptance-rc14.json)保留每条标准的结果。

## 实验条件与复核

2026 年 12 月 23 日，macOS arm64，Codex CLI 0.177.3，llama-server b8960，Qwen3.5-4B-Q4_K_M。模型文件 SHA-256 为 `00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4`。用 rc.14 本机 Gateway 调试程序和 macOS Sidecar 发行版，三轮种子分别为 7124、7125、7126，温度 0.15，每次最多输出 192 token。每题新建会话，最多九轮推理和 150 秒。第二轮先测 Sidecar。期间有本机编译、集成测试和检索回放，用时、缓存只供参考。

- 两边共用[分步说明](../examples/codex/step.md)、同一批 200 个合成只读工具和原来的 20 道中英文题。除原操作别名，给 releases 的所有操作加 version，给 packages 的所有操作加 pkg。两边共用同一配置。直连暴露全部业务工具，Sidecar 暴露五个固定工具。
- [本地适配器](../tests/codex_local_transport.py)将 Codex 工具命名空间展平。每轮对齐 20 对任务和 1 对校准，移除实验工具后检查首轮消息和其余工具定义的摘要。63 对摘要与模板 token 数均相同。每轮还做一次不接 MCP 的校准。
- [同版程序回放](experiments/codex-step-matrix-replay-rc14.json)核对 200 对参考响应、135 次搜索和 196 次业务读取。回放不调用模型，也不重新计分。

在源码目录离线复算。首条命令校验 Rust 源码与实验运行器。最后一条命令预期返回 1。

```sh
shasum -a 256 -c docs/experiments/codex-step-matrix-rc14.sha256
data=docs/experiments/codex-step-matrix-rc14.jsonl
python3 -B tests/codex_local_report.py "$data"
python3 -B tests/codex_inline_audit.py "$data"
python3 -B tests/codex_step_stability.py "$data"
python3 -B tests/codex_input_cost.py "$data"
python3 -B tests/codex_acceptance.py "$data" --check
```

如保留了相同摘要的两个程序，可在本机重放。要重新推理，按[本地模型启动步骤](codex-local.md#复核方法和限制)准备模型，使用新的输出目录。重新推理时结果可能波动。

```sh
python3 -B tests/codex_inline_audit.py "$data" --gateway "$GATEWAY" --sidecar "$SIDECAR"
out=$(mktemp -d)
python3 -B tests/codex_local.py --port 18080 --gateway "$GATEWAY" --sidecar "$SIDECAR" \
  --vocabulary --step-resources --output "$out/matrix.jsonl"
```
