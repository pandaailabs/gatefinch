# 同一条查询，换检索器会怎样

**先看查询来自哪里。** 在 200 个合成工具上，完整工具名几乎没有区分度。三种检索器都能把 200 个目标放进前五。把 20 道中英文问题整句传入，ToolHive 关键词检索命中 8 道，Gatefinch 和 FastMCP 各命中 4 道。用 4B 模型实际写出的 57 条查询，Gatefinch 关闭额外别名后命中 41 条，ToolHive 命中 27 条，FastMCP 命中 10 条。

这组实验固定查询，不再让模型改写或执行工具。它回答的是目标能否进入前五。整题表现还受模型是否发起搜索、是否使用正确编号和何时停止的影响，见[4B 模型单轮对照](codex-local-search.md)和[分步说明三轮对照](codex-step-matrix.md)。

## 结果

每行都把同一组文本交给三个检索器。前三个结果列使用相同工具名和说明，不配置额外别名。最后一列单独打开 Gatefinch 的操作别名和两个[资源别名](codex-step-guide.md#资源别名回放)。

| 文本来源 | 可用文本 / 计划查询 | Gatefinch | ToolHive FTS5 | FastMCP BM25 | Gatefinch 加别名 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 目录完整名称 | 200/200 | 200 | 200 | 200 | 200 |
| 原始问题，只检查第一个目标 | 20/20 | 4 | 8 | 4 | 5 |
| 4B，单轮 FastMCP 组 | 20/25 | 15 | 12 | 4 | 18 |
| 4B，单轮 Sidecar 组 | 17/25 | 13 | 8 | 3 | 14 |
| 4B，原说明三轮 Sidecar | 57/75 | 41 | 27 | 10 | 48 |
| 4B，分步说明三轮 Sidecar | 71/75 | 46 | 27 | 9 | 58 |
| 主力 Codex，原三轮 Sidecar | 75/75 | 57 | 27 | 12 | 75 |

- 原 4B 三轮的 57 条中，关闭别名时有 17 条只有 Gatefinch 命中，3 条只有其他检索器命中，13 条都未命中。另有 18 步未分配到首次搜索。它们仍计入[原三轮验收](codex-local-vocabulary.md)的 75 步。
- 模型生成的词可能适合自己所在入口。选用 FastMCP 组的 20 条可用文本作为另一组来源，关掉额外别名后 Gatefinch 仍命中 15 条。原始整句题中则有 5 条 Gatefinch 没命中、其他检索器命中。不能据单一来源排出通用名次。
- [逐步排名](experiments/codex-keyword-replay-rc14.json)把没进前五标成 0。未分配的首搜、搜索失败和无文本的步骤分组列出，不构造替代查询。第 0 轮表示无模型对照，完整名称按名称排序编号，整句题保留原题号。重复出现的相同文本仍计次。两次各回放 460 个查询实例，涉及 296 条不同文本。每次运行内同一检索器对相同文本返回的候选顺序一致，跨运行的目标名次和汇总也一致。

## 换检索器能补回几步

分步说明组三轮有 71 条可回放的查询。逐步核对后，Gatefinch 配置别名的纯文本回放与实际首搜是否命中完全一致。按实际首搜拆分可以看到两类问题。

- **17 步没命中**。4 步没有可用的首搜文本。10 步各检索器都没有命中。其余 3 步只有 ToolHive 命中，都是同一题在三轮中的 `container details`。把目标放进前五仍需模型选中和正确执行。
- **58 步命中**。其中 9 步另外两种检索器也都命中，15 步只有 ToolHive 同样命中，34 步另两种都没有命中。

同一批查询中，别名让 Gatefinch 的命中数由 46 增至 58。模型发出的查询保持固定，不能据此推算改变工具描述后模型会怎样改写查询，也无法从这个差值估算任务成功率。

## 复核范围

2026 年 12 月 23 日，macOS arm64。用同一个 rc.14 本机 Gateway 与开发者身份，从授权目录读到 200 个合成工具。[回放程序](../tests/codex_keyword_replay.py)复用首搜评分边界，精确工具名直接作为文字，其他结构化字段按资源、动作、查询的顺序用空格连接，去掉单独的来源过滤。程序检查名称、说明、目录摘要和可执行文件摘要。

- Gatefinch 通过发行版 Sidecar 的 `search_capabilities(query=...)` 查询。启用别名仅用于评估元数据的增量。
- FastMCP 3.4.17 通过本机代理与默认 `BM25SearchTransform` 查询同一目录，最多返回五项。
- [ToolHive v0.81.0](https://github.com/stacklok/toolhive/blob/v0.81.0/pkg/vmcp/optimizer/internal/toolstore/sqlite_store.go#L759-L789) 使用官方 Go 模块的 SQLite FTS5 检索。用[独立测试适配器](../tests/toolhive_keyword.go)写入同一批名称和说明，传入相同的 200 个授权名称。设置返回上限 5，查询作为 `SearchQuery.Description`，不另给关键词或向量。没有运行完整 vMCP、[语义或混合检索](https://docs.stacklok.com/toolhive/guides-vmcp/optimizer-tutorial)，也没有测 ToolHive 的端到端任务成功率。

在源码目录准备对应的本机程序、Go 1.27.0 和 Python 3.12。Go 只用于这项对照。首次运行需要下载公共模块和依赖，程序校验模块 zip 后，在临时目录用原始依赖清单和 go.sum 构建测试适配器。准备好缓存后可用 `GOPROXY=off` 和 `uv run --offline` 复核。运行服务不依赖 Go 或 FastMCP。

```sh
zip_path=$(GOTOOLCHAIN=go1.27.0 go mod download -json github.com/stacklok/toolhive@v0.81.0 |
  python3 -c 'import json,sys;print(json.load(sys.stdin)["Zip"])')
out=$(mktemp -d)
uv run --no-project --python 3.12 --with fastmcp==3.4.17 python -B \
  tests/codex_keyword_replay.py --source "$zip_path" --gateway "$GATEWAY" \
  --sidecar "$SIDECAR" --matrix docs/experiments/codex-step-matrix-rc14.jsonl \
  > "$out/ranks.json"
cmp "$out/ranks.json" docs/experiments/codex-keyword-replay-rc14.json
```
