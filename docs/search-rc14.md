# rc.14 短词检索与工具说明对照

**候选包只调整了检索匹配，保留原工具说明。** `CI` 之前可以命中 `incidents` 中间的两个字母，造成模型把构建状态查成事故状态。现在没有明确来源时，搜索会返回弱匹配提示或空列表。需要唯一选中构建服务，仍应使用资源原词、明确的来源或管理员配置的别名。

## 检索规则

[匹配函数](../crates/gatefinch-sidecar/src/search/terms.rs)要求 1 到 3 位的 ASCII 字母数字串在两侧都有边界。短词出现在短语首尾时也要检查相应边界。例如 `ci status` 不能整段命中 `pci status`。句点、下划线、连字符和汉字都能分隔 ASCII 词。完整名称、显式别名、已有的单复数规则与中文搜索继续有效。`source` 在排序前过滤。声明写入或破坏性的工具仍需明确匹配，执行时重新授权。

### 固定请求回放

[逐项变化](experiments/codex-search-rc14.json)来自 5 组历史 Codex 任务。先用历史候选程序核对记录中的前五，再把同样的请求发给 rc.13 和 rc.14。每组 75 个选工具步骤，沿用当时实际完成的业务步骤。未搜索、搜索失败也计入分母。

| 记录 | 原始命中 | rc.13 回放 | rc.14 回放 | 可复现的搜索列表 |
| --- | ---: | ---: | ---: | ---: |
| rc.7 | 73 | 75 | 75 | 77 |
| rc.9 三方组中的 Sidecar | 68 | 74 | 74 | 88 |
| rc.10 | 68 | 68 | 68 | 83 |
| rc.11 初始化说明实验 | 63 | 63 | 63 | 97 |
| rc.13 本地模型 | 44 | 44 | 46 | 177 |

共复现 477 次成功搜索、522 个列表。早期记录已有的 8 个差异发生在 rc.13 及以前。本次变化只影响本地模型第 12 题的 4 个列表。两次首次搜索从唯一错误候选改为弱匹配列表，目标排第 2。第三次首次搜索只有编号和前缀，返回空列表。没有已命中的首搜目标掉出前五或降序。另有 3 次非法请求未保留可回放参数。固定回放不能推断模型会选哪个候选、之后如何行动，46/75 仍低于 90%。

[macOS](experiments/connector-search-rc14.json) 和 [Linux](experiments/connector-search-linux-rc14.json) 使用 Redis、MySQL、Loki 和 Elasticsearch 的真实工具定义，未连接数据服务。配置双语别名后 26 条请求全部唯一命中，15 次歧义查询未出现声明写入的工具。[独立别名热更新](experiments/alias-transfer-rc14.json)让另一组 20 条固定查询的前五命中从 11 提高到 18，撤权后两个入口均拒绝，恢复原配置后结果相同。

## 候选版同题回归

[Codex 三轮实测](codex-rc14.md)在原别名配置下命中 67/75。三轮都漏掉了“故障报错”和“日常维护人”。[仅补充操作别名](experiments/codex-aliases-rc14.json)后，用同一程序重放原请求升至 73/75，没有损失原有命中。另两次主机历史查询的首搜关键词指向其他操作。回放不产生新的模型成绩。

[补充别名后的新题实测](codex-vocabulary.md)中，75 个步骤全部首搜命中。使用相同程序和固定请求移除三个新增别名后，前五命中为 69/75。两道受影响的题是容器报错和发布故障记录。两组真实模型测试使用不同题目，不能把差值当成别名的净效果。

## 工具说明实验

相同检索实现、同一 Gateway、同一已登录身份，仅修改[五工具中的说明字段](experiments/codex-wording-rc14.diff)。两份开发版程序在版本号更新前构建，固定可执行文件和说明摘要。使用与[上轮](codex-local.md)相同的 Codex CLI 0.177.3、本机 Qwen3.5-4B 和适配器，采用新种子 7127。20 道已知题各跑一遍，同题交替先后，客户端配置独立。此处比较两种 Sidecar 说明，没有重跑 Gateway 直连，也没有使用云端模型。

| 20 对业务任务 | 原说明 | 实验说明 |
| --- | ---: | ---: |
| 业务答对 | 14/20 | 12/20 |
| 精确名称、自然语言、同名、两步 | 4/4、5/6、4/5、1/5 | 1/4、2/6、4/5、5/5 |
| 首搜前五 | 16/25 | 3/25 |
| 首次调用参数错误 | 0 | 18 |
| 总输入 / 未缓存输入 | 442,579 / 21,250 | 605,114 / 25,488 |
| 首轮工具定义 | 788 | 822 |
| 模型请求 / MCP 调用 | 103 / 87 | 139 / 127 |
| 九轮上限 / 超时 | 4 / 0 | 8 / 0 |
| 中位 / P95 耗时，秒 | 10.59 / 21.43 | 14.31 / 23.73 |

[逐题记录](experiments/codex-wording-rc14.jsonl)保留所有异常。40 条都有模型用量，28 条有 CLI 完成事件并核对一致。7 对共同答对，1 对共同失败。测试机同时进行了本地编译和虚拟机测试，耗时仅作参考。实验说明改善了这一轮的两步任务，但整体正确率和首搜下降，故未纳入候选包。

[单独抽查首次请求](experiments/codex-wording-shapes-rc14.json)在第 1、8、16 题重做首次生成，保留字段形状，在派发前替换为固定结束响应。实验说明三次都生成了 `{"queries":[{},{}]}`，违反每项至少提供一个关键词的要求。原说明三次均生成了非空的单次查询。抽查不能证明其余失败都同因，未把这些额外请求计入成绩。

## 复算与复测

在 rc.14 源码根目录执行。第一条只读取记录。第二条需要相应平台解压后的独立 Sidecar 程序和 `target/debug/gatefinch`，不调用模型。历史程序用于复核旧查询排序，其中 rc.11 正式包可复现当时说明实验的排序。

```sh
python3 -B tests/codex_wording_report.py docs/experiments/codex-wording-rc14.jsonl
python3 -B tests/codex_search_audit.py \
  docs/experiments/codex-local-rc13.jsonl docs/experiments/codex-rc11-native.jsonl \
  docs/experiments/codex-rc10.jsonl docs/experiments/codex-rc9-three.jsonl \
  docs/experiments/codex-rc7.jsonl --control "$RC13" --sidecar "$RC14" \
  --reference codex-rc7.jsonl "$RC7" --reference codex-rc9-three.jsonl "$RC9" \
  --reference codex-rc10.jsonl "$RC10" --reference codex-rc11-native.jsonl "$RC11"
```

如需重新做模型对照，在独立的源码副本应用上面的实验说明差异，构建两份 Sidecar 并设置 `CONTROL` 和 `ALTERNATE`。按[本机模型说明](codex-local.md)启动推理服务，输出文件须为新路径。

```sh
python3 -B tests/codex_wording.py --port 18080 --control "$CONTROL" \
  --candidate "$ALTERNATE" --output wording.jsonl
python3 -B tests/codex_wording_report.py wording.jsonl
```
