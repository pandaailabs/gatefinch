# rc.14 本地 Codex 的双查询实验

**保留 rc.14 现有工具定义。** 补全分支属性后，搜索参数错误由 11 次减为 1 次，但其中 9 次来自同一题。实验版少调用 5 次 MCP，多用 8,519 个输入 token，少答对 1 题。这个样本不足以证明整体质量提升。实验补丁和追加说明均未放进试用包。

## 同题复测

[现版](experiments/codex-pair-pilot-rc14.jsonl)和[实验版](experiments/codex-pair-branch-rc14.jsonl)共用一个临时工作区、网关和隔离演示身份。每题分别新建两个 Codex 会话，相邻题交换先后。移除实验 MCP 工具后，逐题核对首轮消息及其他工具的 SHA-256 和模板 token 数。20 对全部一致。两版都追加[同一份只读说明](experiments/codex-paired-guide-rc14.txt)。

| 单轮 20 题 | rc.14 | 补全分支属性 |
| --- | ---: | ---: |
| 答对题数 | 16/20 | 15/20 |
| 首次搜索前五命中 | 16/25 | 18/25 |
| 首次尝试前可见 | 20/25 | 20/25 |
| 成功双查询次数 | 0 | 4 |
| 搜索次数 | 46 | 39 |
| 搜索参数错误次数 | 11 | 1 |
| MCP 调用 | 68 | 63 |
| 模型请求 | 85 | 81 |
| 每题首轮工具定义 token | 788 | 1091 |
| 总输入 token | 377086 | 385605 |
| 未缓存输入 token | 18595 | 19067 |
| 中位用时（秒） | 7.45 | 7.37 |
| 总用时（秒） | 175.49 | 184.53 |
| 与 CLI 用量核对一致 | 16/20 | 17/20 |

[完整统计](experiments/codex-pair-study-rc14.json)保留所有失败、逐类结果和用量。[调用回放](experiments/codex-pair-replay-rc14.json)检查合成业务响应和搜索前五。现版有 3 题达到九轮上限，实验版有 2 题。两版各有 1 题生成其他工具调用，被适配器拦截。这些题缺少 CLI 汇总，推理服务计数仍全部保留。

- 现版的 11 次搜索参数错误分布在第 4、6、19 题，分别为 1、1、9 次。原记录未保留可复原的参数。其余 35 次搜索和 22 次业务调用已回放。
- 实验版 4 次双查询分布在第 18、19、7 题。前两题达到轮次上限。第 18 题另有一次搜索返回参数错误，用保留的三个字段重试得到 1 个候选，未复现原错误，无法确定原始参数。其余 38 次搜索和 24 次业务调用已回放。两组都核对了直连和 Sidecar 的 200 对参考结果。

环境为 macOS arm64、Codex CLI 0.177.3、llama-server b8960 和 [Qwen3.5-4B-Q4_K_M](codex-local-vocabulary.md#限制与复核)，使用同一组 200 个合成工具、三个操作别名和已知题目。固定种子 7124，温度 0.15，先做第 16 至 20 题，再做第 1 至 15 题。每题最多 9 轮。只测 Sidecar，一轮 20 题。缓存受运行次序影响。该实验不能代替两种入口分别跑三轮的验收，也不能推算其他客户端、模型或新题的表现。

## 首搜缺口怎么计算

[本地正式三轮](codex-local-vocabulary.md)在 75 步中有 43 步首次搜索命中前五。[评分器](../tests/codex_report.py)把一次独立搜索记给当前待完成的业务步骤。两步任务先后发出两次搜索、再做第一次正确读取，两次搜索都归给第一步。显式的 `queries` 则将两组候选按顺序分配给两步。

12 步已经到达却未分配到首次搜索，其中 9 步的目标在第一次读取前就出现过。另有 6 步没有走到。把搜索和第一次业务尝试按时间排序，54 步在尝试前看过目标，4 步未看过，17 步没有尝试。这里的可见性包括重搜和提前返回的候选，只用于诊断。保留正式首搜 43/75。主力 Codex 同题组为 75/75，有 15 次双查询，本地正式三轮为 0 次。

## 为什么检查参数结构

在 [Codex 实际交给本地适配器的工具定义](experiments/codex-pair-signatures-rc14.json)中，数组元素的三个 `anyOf` 分支保留了 `required`，但各分支的 `properties` 为空。数组保留 `minItems: 2`，未保留 `maxItems: 2`。[隔离的 Rust 改动](experiments/codex-pair-sidecar-rc14.diff)在每个分支内重复声明已有字段。服务端校验、搜索排序和运行时权限都保持原样。独立实验构建通过 Sidecar 的 28 项测试、格式检查和 Clippy。

[参数生成实验](experiments/codex-pair-probe-rc14.jsonl)只提供一个工具，并在指令中给出应生成的完整参数。三组中英文输入，种子为 7124、7125、7126。对每组和每个种子更换工具定义。先按现版定义构造两个变体，随后验证补全分支的定义与真实实验版经过客户端转换后的定义一致。此处没有执行 MCP 调用。

| 生成时的定义 | 参数完全正确 | 两个空对象 | 其他 |
| --- | ---: | ---: | ---: |
| 现版 | 0 | 9 | 0 |
| 去掉数组元素的 `anyOf` | 3 | 0 | 6 |
| 每个分支补全属性 | 9 | 0 | 0 |

## 初测为什么单独保留

[现版初测](experiments/codex-pair-preliminary-control-rc14.jsonl)答对 17/20，首搜命中 16/25，有 67 次工具调用。[实验版初测](experiments/codex-pair-preliminary-branch-rc14.jsonl)答对 15/20，命中 19/25，有 64 次工具调用。两组各自启动，移除实验工具后实验版每题仍少 9 个输入 token。严格对照检查拒绝合并，以上数字仅供追溯。

[现版回放](experiments/codex-pair-preliminary-control-replay-rc14.json)核对 35 次搜索和 29 次业务调用。第 18、6、7 题各有一次参数错误，原记录中没有可回放的参数。[重新观察这三题](experiments/codex-pair-inspect-rc14.jsonl)只记录参数类型和字段形状。仅第 6 题复现了 `queries: [{}, {}]`，不能判定另外两次的原因。[实验版回放](experiments/codex-pair-preliminary-branch-replay-rc14.json)核对 31 次搜索和 33 次业务调用。

## 本地复核

从源码根目录使用 Python 3.12 或更新版本。下面两条命令只复算记录，不调用模型。

```sh
d=docs/experiments
python3 -B tests/codex_pair_schema.py --results "$d/codex-pair-probe-rc14.jsonl"
python3 -B tests/codex_lookup_paths.py "$d/codex-pair-pilot-rc14.jsonl" \
  --variant "$d/codex-pair-branch-rc14.jsonl" \
  --sidecar-sha256 ed55e38b3714ebcd685922c60591e5bf42e8eaa3268e1bb588115d65c12cced2
```

有原始可执行文件时，第二条命令追加 `--replay "$GATEWAY" "$CONTROL" "$CANDIDATE"` 可复核实际调用。重建的二进制散列可能不同。要重新实验，在独立源码副本用 `patch -p1 < docs/experiments/codex-pair-sidecar-rc14.diff` 应用实验改动，构建第二份 Sidecar。将上述三个变量设为相应的可执行文件路径，按[本地模型步骤](codex-local.md#复核方法和限制)启动推理服务，再运行以下命令。新实验请单独记录构建和输入摘要。

```sh
out=$(mktemp -d)
python3 -B tests/codex_pair_schema.py --port 18080 --gateway "$GATEWAY" \
  --control "$CONTROL" --candidate "$CANDIDATE" --results "$out/probe.jsonl"
python3 -B tests/codex_search_pilot.py --port 18080 --gateway "$GATEWAY" \
  --sidecar "$CONTROL" --output "$out/control.jsonl" \
  --variant "$CANDIDATE" --variant-output "$out/branch.jsonl"
```
