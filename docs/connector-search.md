# 内置工具的检索与权限回归

## rc.12 写工具匹配

相同的 rc.12 Gateway、配置和合成身份下，分别运行 rc.11 和 rc.12 Sidecar。[macOS arm64](experiments/connector-search-rc12.json) 与 [Linux amd64](experiments/connector-search-linux-rc12.json) 的计数一致，Linux 在 QEMU 上运行。搜索阶段不连接数据服务。

| 固定测试 | rc.11 | rc.12 |
| --- | ---: | ---: |
| 26 条中英文请求，有示例别名且只命中目标 | 26/26 | 26/26 |
| 同组请求，不加别名时命中前五 | 8/26 | 8/26 |
| 片段或带限制条件的查询中出现声明写入的工具 | 14/15 | 0/15 |

最后一行是 13 次单查加 2 条配对复查。此前“缓存 不要删除缓存键”“数据库 只看数据库删除历史”和 `MySQL date` 会匹配写工具。rc.12 在模糊打分前检查[明确的名称与操作](sidecar.md#检索原理)。这组试验只统计候选，未发生误写。规则不能理解任意否定句，工具漏标、别名歧义和按来源浏览仍可能带来写工具。

另用[隔离的 Redis 与 MySQL](experiments/connector-live-rc12.json)独立运行两次，结果一致。每次执行 9 个工具，读写后直连回查。访客、切换到生产只读后的原会话和错误配置被拒后的原会话各尝试 10 次写入，30 次均在派发前被拒。

### 别名能否用于其他问题

在 200 个只读工具上，[20 个新关键词](experiments/alias-transfer-rc12.json)各来自一个不同的来源。热更新加入“故障”“报错”“维护人”后，目标排第一从 11 条升至 15 条，进前五从 11 条升至 18 条。但“故障标签”“报错统计指标”“故障备注”的目标都从第一降到第二。“故障发生时间线”仍没找到对应历史工具。保留按团队配置的方式。原会话中撤回权限后两条路径都拒绝调用，恢复配置后搜索顺序复原。

[历史 Codex 请求回放](experiments/search-replay-rc12.json)核对了直连和 Sidecar 的 200 对工具结果、155 次业务调用和 97 组搜索。所有测试使用固定请求，没有重新调用模型，不能更新模型首搜、任务成功率或 token 用量。

## rc.11 原始对照

2026 年 12 月 23 日，rc.11 的 [macOS arm64](experiments/connector-search-rc11.json) 和 [Linux amd64](experiments/connector-search-linux-rc11.json) 目录测试得到相同结果。Linux 程序在隔离虚拟机里通过 QEMU 执行。两组各自对比同平台的 rc.10 Sidecar，Gateway 固定为 rc.11。目录测试使用合成身份，端点指向本机保留的未监听端口。另在 macOS 上用[隔离数据库](experiments/connector-live-rc11.json)执行读写。两项测试都没有调用模型。

## 如何选择工具

配置里来源名可以叫 `cache`、`db` 或团队自定义名称。上游描述也可能没有产品名。把常用的产品名和操作词放进对应工具的 `aliases`，有助于区分同名操作。例如把下面两条配置分别加到 MySQL 来源和 Loki 来源。

```yaml
# sources.db
aliases:
  query: ["MySQL query", "数据库查询", "select rows"]
```

```yaml
# sources.journal
aliases:
  query: ["Loki query", "查询日志", "搜索日志"]
```

`search_capabilities({"resource":"MySQL","action":"query"})` 可找到 `db.query`。想找日志时把资源替换为 `Loki`。同一个产品有多个实例时，用 `source` 指定准确来源。别名不改变权限和调用名。搜到写工具时，先用完整名称核对 schema、目标环境和授权。只有 `partial` 候选时需要补充信息或改写搜索。未明确标记写入的第三方工具也可能修改数据。

## 26 条查询

[脚本](../tests/connector_search.py)组合[开发库](../examples/dev.yaml)、[Loki](../examples/logs.yaml) 和 [Elasticsearch](../examples/indexed-logs.yaml) 示例。两种日志后端分别取名 journal 和 index，避免直接以产品名作为工具名前缀。13 个工具各有一条英文和一条中文或中英混合查询。全程使用同一个开发者会话。先移除别名，再热更新加入别名，最后恢复原配置。仅当结果中只有目标且没有截断时才计入唯一命中。

| Sidecar | 示例别名 | 目标进入前五 | 唯一命中 |
| --- | --- | ---: | ---: |
| rc.10 | 关闭 | 13/26 | 6/26 |
| rc.11 | 关闭 | 8/26 | 3/26 |
| rc.10 | 开启 | 26/26 | 26/26 |
| rc.11 | 开启 | 26/26 | 26/26 |

**增长来自别名配置。** 在没有别名时，rc.11 去掉了仅靠弱匹配出现的 5 个写操作。旧项目可以补别名，或按完整工具名查 schema。这里的关键词与样例词表相关，不能将 26/26 外推到新任务或模型首搜。

5 条不支持的请求分别为 Redis drop、MySQL drop、cache truncate、PostgreSQL query 和 MongoDB delete。rc.11 都没有推荐标记为写操作的工具。尚有弱匹配的结果带 `partial: true` 和下一步提示。检索始终是词面匹配，完整命中也不保证业务语义正确。

访客和切换到生产只读配置后的原开发者会话都只能看见 8 个只读工具。对 5 个写工具，名字精确查询为空，直连和 Sidecar 直接调用均返回拒绝。恢复开发测试配置后，原开发者能重新检索写工具。测试没有对数据库执行写入。

## 从检索到读写

[实测脚本](../tests/connector_live.py)每次启动独立的 Redis 7.2.4 和 MySQL 8.4.13，使用开发示例的连接器定义和别名，只把本地角色换成演示身份。数据库只监听回环地址。[rc.14 候选程序](experiments/connector-live-rc14.json)在 macOS 上两次独立运行结果一致，下面按单次统计。

- 开发者通过 Sidecar 检索 9 个工具，18 条中英文查询各自唯一命中。脚本核对名称、参数定义和写入提示后，用返回的工具名执行 Redis 读写、TTL、删除和 MySQL 表结构、增删改查。HTTP 直连交叉检查数据。
- 访客、热更新为生产只读后的原开发者、错误配置被拒后的原开发者，分别通过两条路径调用 5 个写工具。切换到只读后，在客户端主动刷新目录前就用先前保存的名字尝试写入。错误配置包含不存在的工具别名和重新启用写入的设置。
- 30 次拒绝均按请求 ID 与网关审计对应，派发尝试合计 0 次。每组之后回读确认旧值未变、新行未插入。恢复开发配置后，18 条查询再次命中，删除测试数据后直连确认不存在。

生产只读指临时库的策略设置。未连接外部生产环境。18 条取自前述 26 条固定查询，不能叠加计算检索覆盖率。

## 已记录的 Codex 查询

[回放数据](experiments/search-replay-rc11.json)覆盖 rc.10 的三种实验流程。在 200 个合成工具上逐个核对直连与 Sidecar 的结构化结果。另核对 450 次历史业务调用和 278 组成功搜索，返回的前五个名称及顺序没有变化。检查候选组缺少 1 条被拒绝请求的完整参数，已单独列出。回放没有证明新增警告会改变模型行为，不能据此更新实际成功率、用量或耗时。

## 本地复核

```sh
cargo build --workspace --locked
uv run --no-project --with pyyaml python -B tests/connector_search.py
python3 -B tests/alias_transfer.py --gateway target/debug/gatefinch --sidecar target/debug/gatefinch-sidecar
python3 -B tests/codex_fixture_replay.py docs/experiments/codex-rc11-native.jsonl \
  --gateway target/debug/gatefinch --sidecar target/debug/gatefinch-sidecar
for suffix in "" "-reads" "-inspect"; do
  option=""
  if [ "$suffix" = "-inspect" ]; then option=--allow-partial; fi
  python3 -B tests/codex_fixture_replay.py "docs/experiments/codex-rc10${suffix}.jsonl" \
    --gateway target/debug/gatefinch --sidecar target/debug/gatefinch-sidecar $option
done
```

比较旧版时给第一条测试命令追加 `--control` 和已核验的旧版 Sidecar 路径。可用 `--gateway` 和 `--sidecar` 选择当前程序。记录中的 macOS Gateway 为调试构建，两平台的 Sidecar 均为对应候选包内的 release 构建。PyYAML 仅用于测试读取示例配置。

有 MySQL 8.4 服务端程序及 PATH 中的 `redis-server` 时，可独立复测读写。传入 `mysqld` 可执行文件路径即可，无需提供已有实例或凭据。

```sh
uv run --no-project --with pyyaml python -B tests/connector_live.py /path/to/mysql/bin/mysqld
```
