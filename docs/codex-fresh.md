# rc.10 的 Codex 直连与 Sidecar 对照

2026 年 12 月 23 日 · macOS arm64 · 200 个合成工具 · 20 题各跑 3 轮

**两种入口均答对 60/60，无超时。直连在 60 对同题中快了 51 次。** Sidecar 首次业务调用 75/75 正确，首次搜索前五命中 68/75（90.67%）。三轮分别命中 23、22、23 步，第二轮低于 90%。按合计口径，成功率和首搜达标。首次输入省 80% 的目标仍未通过。

推荐需要统一管理登录和凭据续期的团队使用 Sidecar。已能可靠处理登录、续期且在意响应时间的 Codex 客户端可以直连 Gateway。此次仅比较两条 Gatefinch 路径。[与 FastMCP BM25 的对照](codex-three-way.md)使用 rc.9 和另一组题目。

## 实际模型调用

| 指标 | Gateway 直连 | Sidecar |
| --- | ---: | ---: |
| 业务成功且仅回复正确值 | 60/60 | 60/60 |
| 首次业务调用正确 | 74/75 | 75/75 |
| 业务调用 | 76 | 75 |
| 搜索调用 | 0 | 70 |
| MCP 调用合计 | 76 | 145 |
| 模型请求轮次 | 253 | 365 |
| 输入 token | 2,919,532 | 4,155,851 |
| 其中缓存输入 | 2,743,760 | 4,002,001 |
| 未缓存输入 | 175,772 | 153,850 |
| 输出 token | 8,197 | 12,888 |
| 中位用时（秒） | 23.99 | 28.61 |
| P95 用时（秒） | 34.46 | 35.65 |
| 累计用时（秒） | 1,493.23 | 1,751.21 |

Sidecar 累计用时增加 17.3%，模型请求多 112 轮，总输入增加 42.3%，未缓存输入减少 12.5%。输出增加 57.2%。输入包含多轮重复上下文，各项用量不能直接换算成账单。耗时包含启动客户端、网络和推理，不能据此估算单次网关转发耗时。

### 首搜漏在什么地方

| 题型 | 每组任务次数 | 直连调用 | Sidecar 调用 | Sidecar 首搜前五 |
| --- | ---: | ---: | ---: | ---: |
| 指定工具名 | 12 | 12 | 24 | 12/12 |
| 自然语言 | 18 | 18 | 43 | 12/18 |
| 同名工具 | 15 | 15 | 30 | 15/15 |
| 两步关联 | 15 | 31 | 48 | 29/30 |

- 中文命中 32/39，英文 36/36。第 6 题“仓库 故障报错”和第 8 题“主机 日常维护人”在三轮首搜中都没有结果，随后通过“仓库 错误”“主机 维护人”或英文找到目标。六次空结果全部保留。第 5 题的英文 linked 可找到 links，第 8 题的“日常”仍会影响角色词匹配。
- 第 2 轮第 16 题将配对搜索的第二步填成了“任务调度 关联主机”，返回 jobs.links。第二步需要的是主机历史。随后改搜“主机 历史记录”成功。13/15 次两步任务使用了配对搜索。共调用搜索 70 次，返回 83 组候选，其中按名称取 schema 10 次，同一任务内没有重复取同名 schema。
- 直连第 1 轮第 20 题先调用了客服单 tickets.get，改查工单 issues.get 后取得构建号并调用 builds.notes。额外调用计入总数。

### 首轮输入

| 轮次 | 不接 MCP | 直连 | Sidecar |
| --- | ---: | ---: | ---: |
| 1 | 10,825 | 10,831 | 10,831 |
| 2 | 10,829 | 10,835 | 10,835 |
| 3 | 10,825 | 10,831 | 10,831 |

校准请求要求不调用工具，仅回复 OK。每轮两种入口相对空白对照均增加 6 个输入 token，60 对实际任务的首次输入也逐对相同。CLI 未单列工具定义计数。[固定回环响应检查](experiments/codex-discovery-rc10.json)验证首轮定义相同，发现后直连有 200 个名称、Sidecar 有 5 个。这个检查不调用模型。

## 方法和限制

- [任务集](../tests/fresh_cases.py)中英文各 10 题，沿用同一套权限、别名和关联关系。20 个来源各作为第一步一次。相对于旧题，表述和编号不同，第 5、8 题仍覆盖已知词形问题。三次重复有助于检查波动，样本只有 20 道合成题。
- Codex CLI 0.177.3，模型 `gpt-6.3-astra`，低推理等级。每题启动独立进程，轮换提交顺序，最多 6 个并发，单题 120 秒。使用预选的演示身份，未计团队浏览器登录。计分按[三方对照的规则](codex-three-way.md#怎样理解这组对比)逐步检查关联编号、业务结果和最终回答。每轮另加三次校准，共 129 条记录，均完成用量核对。
- [源码清单](experiments/codex-rc10.sha256)校验通过，release Sidecar 全程相同。**调试版 Gateway 结束时的二进制校验未通过**。前两轮使用 cargo build 的产物，第三轮启动前 cargo test 重新链接了同版本程序。每一轮内部两种入口都使用同一份程序。保留所有轮次，时间数据包含这个变量。
- [额外的本机复核](experiments/codex-fixture-rc10.json)中，两份 Gateway 分别逐个核对了全部 200 个工具的定义、直连和 Sidecar 的合成返回值。各自再回放 151 次业务调用和 70 次搜索。全部业务值、关联编号及 83 组候选的前五顺序均与实测记录一致。此复核不调用模型，不能证明两份构建的耗时相同。

## 旧题回归

[首搜回放](experiments/search-regression-rc10.json)先用原版 Sidecar 复现每一步的前五名称和顺序，再用 rc.10 处理完全相同的搜索词。rc.7 的 73/75 变为 75/75，rc.9 的 68/75 变为 74/75。原有命中的排名均未下降。两组只测排序，新题结果不能用旧题回放替换。

## 别名热更新回放

分析漏查后，给 20 个合成来源的 `errors` 和 `owner` 分别追加“报错”和“维护人”。[回放脚本](../tests/alias_reload.py)启用本机 Gateway 与 Sidecar，保留原来的查询词、角色和目录。它将配对搜索按步骤拆开，逐一核对前五名称和顺序。**这次没有调用模型，结果仅用于部署时选择别名。** 软件默认设置、原始题库和上面的实测成绩均保持不变。

| 已记录的首搜 | 原配置 | 加入别名 | 原有命中排名下降 |
| --- | ---: | ---: | ---: |
| 默认分步 | 68/75 | 74/75 | 0 |
| [合并只读步骤](codex-reads.md) | 68/75 | 68/75 | 0 |

默认流程增加的 6 次命中来自两道题各重复 3 次。“任务调度 关联主机”仍未找到主机历史。合并流程里出现的“host get”和“ticket detail”等查询仍指向其他操作。别名能补充同义词，无法从这些查询中恢复原本的业务意图。

[本机记录](experiments/alias-reload-rc10.json)还覆盖了每个来源的两种中文复合词，共 40 次合成检查。添加别名后 0.428 秒观察到目标工具。撤销 `hosts.owner` 权限后 0.435 秒观察到它消失，按来源搜索和精确名称查询均无结果，直连与 Sidecar 调用都被拒绝。同一来源的错误查询仍可发现。恢复原配置后再次核对 150 个步骤，前五顺序全部还原。用时包含文件轮询与测试探测间隔，只有单次观测。

复现时在仓库根目录运行 `cargo build --workspace --locked` 和 `python3 -B tests/alias_reload.py`。脚本使用临时目录和合成数据。可用 `--gatefinch` 和 `--gatefinch-sidecar` 指定构建产物。本次记录使用固定的调试版 Gateway 和发布构建的 Sidecar。

## 离线复核

在 rc.10 首轮源码归档内使用 Python 3.11+。后续版本可直接重算旧记录，首条命令只适用于初次测量时冻结的源码。复测脚本和客户端说明已单独[归档](codex-reads.md)。最后一条命令会因首轮输入目标未通过而退出 1。

```sh
shasum -a 256 -c docs/experiments/codex-rc10.sha256
data=docs/experiments/codex-rc10.jsonl
python3 tests/check_codex_three.py
python3 tests/codex_paired_report.py "$data" --fresh
python3 tests/codex_paired_report.py "$data" --fresh --check
```

[回放脚本](../tests/codex_fixture_replay.py)只启动本机合成服务，支持重复传入不同的 `--gateway`。读取[旧版首搜](../tests/search_regression.py)时将 `old` 设为对应版本的本机 Sidecar 路径。

```sh
cargo build --workspace --locked
sidecar=target/aarch64-apple-darwin/release/gatefinch-sidecar
python3 tests/codex_fixture_replay.py "$data" --gateway target/debug/gatefinch --sidecar "$sidecar"
python3 tests/search_regression.py docs/experiments/codex-rc9-three.jsonl --control "$old" --candidate "$sidecar"
```

另行复跑下列实验会消耗 Codex 额度。先按[构建步骤](../packaging/README.md)准备 release Sidecar。使用新的输出路径。测量时并行的 cargo test 请设置独立的 CARGO_TARGET_DIR，避免覆盖测量中的程序。

```sh
uv run --no-project --python 3.12 --with opentelemetry-proto==1.46.2 \
  python tests/codex_paired.py --fresh --model gpt-6.3-astra --workers 6 \
  --sidecar "$sidecar" --output target/new-paired.jsonl
python3 tests/codex_paired_report.py target/new-paired.jsonl --fresh
```
