# Codex 如何选择 MCP 工具

新版见 [rc.9 三方对比](codex-three-way.md)。三条路径同批各跑三轮，均答对 60/60。下文保留早期 rc.6 的单轮实验和预登录对照。

**在这组题中，Codex 直连最快，Gatefinch Sidecar 在两种按需发现方案中搜索更准。** 直连与 Sidecar 的 20 道任务都答对。FastMCP BM25 答对 19 道。单次差一题不足以判断整体能力高低。已有可靠登录的 Codex 客户端可以直接连接 Gateway。需要托管登录、会话恢复和按需发现的团队仍适合 Sidecar。

新版本的[三轮 Codex 验证](codex-paired.md)单独测量了首次请求、工具调用轮次和总输入。下方表格保留 rc.6 数据。rc.7 开始，本机演示允许搜索直接载入已选身份，团队模式仍需首次浏览器登录。

## rc.6 同题实测

2026 年 12 月 23 日，Gatefinch 0.0.1-rc.6。[三路 60 条记录](experiments/codex-rc6.jsonl)和[预登录 20 条记录](experiments/codex-rc6-prelogin.jsonl)保留首搜结果、合成业务调用和用量。每条路径各跑一次 20 题。

| 入口 | 成功 | 首次业务正确 | 首搜前五 | 登录后首搜前五 | 模型发出的 MCP 调用 | P50 秒 | P95 秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 直连 | 20/20 | 25/25 | 无 | 无 | 25 | 23.68 | 30.57 |
| Gatefinch Sidecar，冷启动 | 20/20 | 25/25 | 4/25 | 24/25 | 91 | 33.78 | 40.47 |
| Gatefinch Sidecar，预登录 | 20/20 | 25/25 | 24/25 | 24/25 | 51 | 27.99 | 36.59 |
| FastMCP BM25 | 19/20 | 23/25 | 9/25 | 9/25 | 224 | 32.37 | 48.06 |

| 入口 | 搜索 | 会话 | 业务 | 累计秒数 | 总输入 | 缓存输入 | 未缓存输入 | 输出 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 直连 | 0 | 0 | 25 | 491.83 | 1,022,672 | 921,357 | 101,315 | 2,889 |
| Gatefinch Sidecar，冷启动 | 46 | 20 | 25 | 698.22 | 1,991,994 | 1,902,407 | 89,587 | 5,942 |
| Gatefinch Sidecar，预登录 | 26 | 0 | 25 | 577.06 | 1,461,894 | 1,370,982 | 90,912 | 4,343 |
| FastMCP BM25 | 198 | 0 | 26 | 706.17 | 1,966,637 | 1,868,037 | 98,600 | 6,312 |

每个成功任务都严格只返回了目标值。80 个回合均有用量记录，没有超时。三路实验和预登录对照都只使用合成数据。

### 哪些任务少了调用

按[题库](../tests/eval_fixture.py)的四种任务拆分上面的模型调用。数字包含搜索、登录、重试和业务调用。两步任务的第二步要使用第一步返回的真实关联编号。

| 题型 | 题数 | 直连 | Sidecar 冷启动 | Sidecar 预登录 | FastMCP BM25 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 指定工具名 | 4 | 4 | 16 | 8 | 8 |
| 自然语言 | 6 | 6 | 24 | 12 | 69 |
| 同名工具选择 | 5 | 5 | 20 | 10 | 37 |
| 两步关联 | 5 | 10 | 31 | 21 | 110 |

指定工具名时两种已登录的搜索路径持平。两步任务全部答对，预登录 Sidecar 比 FastMCP 少用了 89 次调用，占两者总差距 173 次的一半以上。按题号逐题比端到端耗时，直连有 19/20 题快于 FastMCP，预登录 Sidecar 为 18/20，冷启动 Sidecar 为 9/20。预登录组单独运行，负载和并发度有差异。

- **冷启动成本**　20 个新 Sidecar 进程都先收到一次 `login_required`，随后调用登录并重新搜索。25 步中只有后续的 5 步有机会直接命中，实际 4 步命中。预登录后少了 40 次模型发起的 MCP 调用。对照脚本另发出 20 次演示登录，未向 Codex 隐瞒任何业务失败或修改搜索结果。
- **用量与速度**　预登录 Sidecar 相对直连，累计输入增加 42.9%，未缓存输入减少 10.3%，累计耗时增加 17.3%。这次 Codex 大量使用缓存，多轮输入和输出仍有成本。不要直接套用小模型全量展开工具定义时的节省比例。
- **漏搜和纠正**　第 16 题查变更关联仓库的活动。预登录 Sidecar 的“仓库 + 活动记录”没搜到，换成 `repositories + activity` 后成功。rc.6 复合词规则检查描述，未覆盖“活动”这样的短别名。FastMCP 路径第 7 题取构建标签，模型调用了 `builds.get`，正确工具为 `builds.labels`。第 20 题模型先尝试不存在的 `versions.get`，随后用 `releases.get` 和 `deployments.history` 纠正。两次额外业务尝试均计入。
- **提示词影响**　FastMCP 路径第 5 题首搜 `service maintainer` 没有结果，模型随后也搜索了登录词，最后用 `services.owner` 命中。共同指令中的登录提示可能增加这类探索。不能把全部重试归因于排序算法。

## 相同搜索词回放

[回放脚本](../tests/codex_replay.py)将 FastMCP 组和预登录组每个步骤的第一条搜索分别发给两个检索器。精确工具名转为查询文本，其他输入按资源、动作、自由文本顺序用空格连接。两边仅收到相同的自由文本，不传来源过滤。每个单元格为 25 个预期步骤中的前五命中数。合成环境的 50 步均有首搜记录。[回放结果](experiments/codex-rc6-replay.json)不含额外模型请求。

| 搜索词来源 | Sidecar 有别名 | Sidecar 无别名 | FastMCP 有别名 | FastMCP 无别名 |
| --- | ---: | ---: | ---: | ---: |
| Codex 使用 FastMCP 时 | 23 | 22 | 9 | 9 |
| Codex 使用预登录 Sidecar 时 | 24 | 22 | 5 | 5 |

两组词均来自当前目录和提示词，独立性有限。回放覆盖检索本身，不能替代模型重新规划或其他数据集验证。

### rc.8 再次回放

固定 FastMCP 3.4.17 BM25 和 200 个工具，在 rc.8 对[相同的两组词](experiments/codex-rc8-rc6-replay.json)重跑。选用 FastMCP 组自己生成的词可以减少对 Gatefinch 提示方式的依赖。关闭别名后，Gatefinch 在这组词上仍命中 22/25。FastMCP 默认索引没有使用自定义操作别名。不同的分词和索引配置尚未比较。

| 搜索词来源 | rc.8 有别名 | rc.8 无别名 | FastMCP 有别名 | FastMCP 无别名 |
| --- | ---: | ---: | ---: | ---: |
| Codex 使用 FastMCP 时 | 23/25 | 22/25 | 9/25 | 9/25 |
| Codex 使用预登录 Sidecar 时 | 25/25 | 22/25 | 5/25 | 5/25 |

另有[两步题回放](experiments/codex-rc8-linked-replay.json)。输入来自同一组 5 道题分别使用两版 Sidecar 各 3 轮的搜索词。每版各 30 步，rc.8 在两组上各命中 30/30，FastMCP 各命中 3/30。两组都由 Sidecar 用户指令与工具描述引导，样本重复，没有让 FastMCP 重新选择查询词。该数字只用于核对搜索行为。上面的端到端对比仍是 rc.6。

已准备本地 Gateway 和 rc.8 Sidecar 时，可用下列命令单独复查检索，无需调用模型。

```sh
cargo build --workspace --locked
sidecar=target/debug/gatefinch-sidecar
uv run --no-project --python 3.12 --with fastmcp==3.4.17 python tests/codex_replay.py docs/experiments/codex-rc6.jsonl --prelogin docs/experiments/codex-rc6-prelogin.jsonl --sidecar "$sidecar"
uv run --no-project --python 3.12 --with fastmcp==3.4.17 python tests/codex_replay.py docs/experiments/codex-rc8-linked.jsonl --linked --sidecar "$sidecar"
```

## 比较范围

本实验检验同一 Agent 在三种工具入口下能不能完成任务、要调用多少次、要等多久。三条路径都使用 Gatefinch 的同一个合成业务目录，评估范围限于发现和执行工具。FastMCP 放在同样的授权目录前，比较的是其搜索代理，不涉及两套系统的身份、安全、审计或管理功能。

| 路径 | 提供给 Codex 客户端的 MCP 接口 | 启动状态 |
| --- | --- | --- |
| Gateway 直连 | Streamable HTTP 列举 200 个业务工具 | 客户端带临时演示凭据 |
| Gatefinch Sidecar | 独立 stdio 服务，固定五工具 | 新进程，演示身份已选，未执行登录 |
| FastMCP | [FastMCP 代理](https://gofastmcp.com/docs/servers/providers/proxy)加 [BM25 搜索](https://gofastmcp.com/docs/servers/transforms/tool-search)，通过 stdio 提供 `search_tools` 和 `call_tool` | 代理带同权限临时演示凭据 |
| Sidecar 预登录对照 | 与原版相同的五个工具 | 测试客户端在 MCP 握手后先执行一次 `open_login`，再转发 Codex 的请求 |

预登录对照是独立的补充实验，使用相同的工具定义、别名及角色，在另一套本地临时实例上运行。每个任务都使用新进程，预登录时间计入端到端耗时。脚本预先执行的 1 次登录没有经过模型，在模型调用数之外单列。此处没有模拟用户逐次登录浏览器，也没有衡量团队模式下从系统凭据库恢复的用时。

## 可比性和局限

- Codex CLI 0.177.3 的 `codex exec` 真实模型回合，指定 `gpt-6.3-astra` 和低推理等级。使用已登录的 Codex，隔离工作目录、临时会话、只读沙箱、忽略用户配置，关闭应用、插件、Shell、多 Agent 和网页搜索。只有该次合成 MCP 的已知工具获自动批准。未修改本机长期配置。
- [运行脚本](../tests/codex_trial.py)使用同一条指令和[同一套中英文题目](../tests/eval_fixture.py)的 `VALIDATION` 组。指令说明有搜索工具时先搜索，未登录时使用演示身份，每步输入 `id`，关联步骤读取 `related.id`，最后只回答 `value`。没有提供预期工具名、关联编号或答案。4 道指定工具名、6 道自然语言、5 道同名工具、5 道关联查询，共 25 步。三路按题号轮换提交顺序，最多同时执行 3 个 Codex 进程。补充对照并发数 2，部分时间重叠。
- [FastMCP 3.4.17 适配](../tests/codex_fastmcp.py)在变换前核对可见工具名与直连的 200 个名称一致。两种搜索都取前 5。每个来源使用相同的 10 个操作别名配置。Gatefinch 使用别名元数据，实测版本的 FastMCP BM25 将工具名、描述和输入参数信息编入索引。其默认分词保留至少两个字符的英文字母和数字片段。其他检索器、定制分词和目录描述可能改变结果。
- [评分](../tests/codex_report.py)从完成事件重新计算。业务成功要求按顺序使用指定工具、输入与返回编号、关联编号和合成终值均正确，最终答案含终值。仅回答终值另计。错误后纠正可以成功，实际调用全部保留。首次业务命中要求对应步骤的第一次业务调用即正确。没有到达的步骤算未命中。
- 首次搜索前五只统计 MCP 服务公开的搜索。首次尝试保留未登录失败，登录后指标只跳过 `login_required`，空结果仍是未命中。Codex 内部的工具发现可能独立发生，客户端可见的工具数不能换算为实际发给模型的定义 token。以 CLI 的 `turn.completed` 用量统计总输入、缓存输入和输出。未缓存输入为总输入减缓存输入，不能直接等同于费用。
- 耗时从创建 Codex 进程到进程结束，包含客户端启动、服务启动、登录、模型、网络和工具往返。并发进程的耗时求和不代表实际总等待时间。单题 120 秒超时。单次 20 题容易受模型采样、缓存和机器负载影响，不能作为普遍排名，也不替代 [Qwen 三轮压力测试](comparison.md)。未将超时和失败从分母中移除。

## 离线复核

以下命令只读合成记录，使用 Python 3.11 或更新版本，无需模型或外部账号。

```sh
python3 tests/check_codex.py
python3 tests/codex_report.py docs/experiments/codex-rc6.jsonl --prelogin docs/experiments/codex-rc6-prelogin.jsonl
```

## 重新运行

真实 Codex 运行会消耗模型额度。准备已登录的 Codex、Python 3.12 和 uv。使用干净目录与本地合成上游。以下命令在 macOS arm64 的项目根目录执行。模型名可以更换，同一组用同一个版本。输出需使用新路径。FastMCP 是对照测试的可选依赖，不包含在候选程序中。

```sh
cargo build --locked --workspace
packaging/build.sh aarch64-apple-darwin
uv venv --python 3.12 target/comparison-env
py=target/comparison-env/bin/python
uv pip install --python "$py" fastmcp==3.4.17
sidecar=target/aarch64-apple-darwin/release/gatefinch-sidecar
model=gpt-6.3-astra
"$py" tests/codex_trial.py --model "$model" --sidecar "$sidecar" --workers 3 --output target/three.jsonl
"$py" tests/codex_preauth.py --model "$model" --sidecar "$sidecar" --workers 2 --output target/prelogin.jsonl
"$py" tests/codex_report.py target/three.jsonl --prelogin target/prelogin.jsonl
"$py" tests/codex_replay.py target/three.jsonl --prelogin target/prelogin.jsonl --sidecar "$sidecar"
```

日常开发可直接复算已有记录或只跑最后一条回放，替换为已有记录路径即可。回放只请求本地测试目录。FastMCP 的客户端在结束会话时会对 HTTP 202 发出告警，rc.6 上使用同一会话再请求工具列表返回 404。观察到的会话已失效。rc.7 在关闭完成时对 DELETE 返回 204，复跑同词回放没有再出现这条告警。
