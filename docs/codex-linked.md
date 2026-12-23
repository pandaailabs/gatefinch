# Codex 两步查询的 Sidecar 版本对比

2026 年 12 月 23 日在本机使用 Codex CLI 0.177.3，模型为 `gpt-6.3-astra`，低推理等级。

**在可以预先确定两步工具类型的任务上，合并目录查询省下了每题一次 MCP 调用。** 新版 15 题全部使用一次搜索、两次业务调用。两版都答对全部题目，rc.8 在 15 对任务中有 11 对更快。查询第二条业务记录所需的编号仍来自第一条的实际响应。

| 指标 | rc.7 Sidecar | rc.8 Sidecar |
| --- | ---: | ---: |
| 任务成功，严格只返回正确值 | 15/15 | 15/15 |
| 首搜前五命中 | 30/30 | 30/30 |
| 首次业务调用正确 | 30/30 | 30/30 |
| 使用成对搜索的任务 | 0 | 15 |
| MCP 搜索调用 | 30 | 15 |
| MCP 业务调用 | 30 | 30 |
| MCP 调用合计 | 60 | 45 |
| 模型轮次 | 119 | 99 |
| 总输入 token | 1,364,764 | 1,133,208 |
| 缓存输入 token | 1,319,332 | 1,084,007 |
| 未缓存输入 token | 45,432 | 49,201 |
| 输出 token | 4,277 | 3,684 |
| P50 秒 | 36.63 | 33.00 |
| P95 秒 | 45.19 | 43.22 |
| 累计秒数 | 560.93 | 518.92 |
| 超时 | 0 | 0 |

总输入下降 17.0%，未缓存输入增加 8.3%，累计耗时下降 7.5%。缓存、网络和模型采样会影响结果。不能据此推断费用下降。若要先读取结果才能决定后续动作，仍需逐步搜索。单步调用没有合并机会。

## 方法和限制

- [30 条合成任务记录](experiments/codex-rc8-linked.jsonl)来自 5 道新的中英文关联查询，涵盖工单、版本、告警、调度任务和变更。相同的 5 道题每版各做 3 轮。每轮各版均答对 5/5。实际模型回合使用临时只读目录，只有本机合成服务。每题启动新的 Sidecar 进程。
- 两组各自连接相同构建的 rc.8 Gateway，使用相同的 200 个工具、授权、别名和演示身份。只替换 Sidecar 版本。交替提交顺序，最多 4 个并发进程。相同的用户指令要求每步先找到工具，没有指定是否合并。新版的工具描述介绍了 `queries` 参数。换版也包含中文别名匹配变化。
- 成对查询在一次 MCP 调用中返回两组候选。按输入顺序独立计入两步首搜，空列表与错位都计为未命中。业务成功需逐次核对工具名、请求编号、响应编号、关联编号和结果值。三轮均保留 120 秒超时和失败样本的计分规则。本次没有失败或超时。全部模型请求的输入、输出计数之和与对应 CLI 整题用量一致。
- 这是对两步查询的专项验证。上版的 [Codex 直连对照](codex-paired.md)和 [FastMCP 同题实验](codex.md)各有独立任务集。第 6 节的 80% 初始工具 token 目标仍未得到 Codex 数据支持。本次没有复跑更广的 20 题直连对照。
- [旧搜索词回放](experiments/codex-rc8-previous-replay.json)用上一轮 75 条 Sidecar 首搜词对比相同文本输入。启用别名的 rc.8 从 73 次命中提高到 75 次，无别名时 69 次，FastMCP BM25 15 次。修复前已经看过这些查询。回放只检查已知问题，不代表独立模型结果。

## 离线复核

校验冻结文件时请使用 rc.8 源码归档。后续版本可以复算试验记录，已修改的源码文件会与当时的校验和不同。Python 3.11 或更新版本即可读取已有合成记录，[校验和](experiments/codex-rc8.sha256)覆盖冻结的题库、运行脚本、评分逻辑和关键 Sidecar 模块。

```sh
shasum -a 256 -c docs/experiments/codex-rc8.sha256
python3 tests/check_codex_linked.py
python3 tests/codex_linked_report.py docs/experiments/codex-rc8-linked.jsonl
```

## 重新执行模型实验

准备两个版本对应平台的 Sidecar，以下示例假定可执行文件分别在 `target/prior/bin/` 和 `target/debug/`。使用已登录的 Codex 和新的输出路径。重新执行会使用模型额度。

```sh
cargo build --locked --workspace
uv run --no-project --python 3.12 --with opentelemetry-proto==1.46.2 python tests/codex_linked.py \
  --model gpt-6.3-astra --before target/prior/bin/gatefinch-sidecar \
  --after target/debug/gatefinch-sidecar --output target/linked.jsonl
python3 tests/codex_linked_report.py target/linked.jsonl
```

实测使用 macOS arm64 的 release Sidecar 和本地 debug Gateway。要复现实测构建类型，可按[安装说明](../packaging/README.md)准备两个版本的 Sidecar 并替换路径。
