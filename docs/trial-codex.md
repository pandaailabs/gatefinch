# Codex 按试用指南完成三问

2026 年 12 月 23 日，在两个独立目录打开 rc.14 试用包。每次都从[试用指南](../packaging/trial.md)提取三个问题，顺序发给同一个 Codex 会话。模型两次都查到了工单和构建，切换访客后两次都被拒绝读取构建。两次的首个搜索请求也都出现过参数错误，随后由模型自行修正。

| 从启动命令开始累计 | 第一次 | 第二次 |
| --- | ---: | ---: |
| Compose 就绪 | 6.089 秒 | 10.150 秒 |
| 从 OPS-42 得到 B-17 | 16.835 秒 | 18.556 秒 |
| 查到 unit-tests 预期 42、实际 41 | 24.553 秒 | 25.829 秒 |
| 访客再查工单，构建被拒绝 | 40.465 秒 | 42.640 秒 |
| 三问共计推理次数 | 15 | 13 |

计时从解包后启动脚本开始，包括检查服务、打开客户端、推理和调用工具。两次使用相同模型、种子和已缓存的 Docker 镜像，分别新建客户端目录、会话和 Compose 项目。没有测量人工阅读、下载或点击确认的用时。独立试用者仍为 0/2。搜索稳定性另看 [200 个工具的三轮对照](codex-step-matrix.md)。

## 区分两种拒绝

- **客户端审批**　Codex 使用只读、非交互配置，不给演示工具预先授权时，第一问连续出现 9 次 `requires approval`，达到测试上限。网关业务审计为 0 条。遇到该提示时，核对演示服务名，在交互客户端确认本次调用。无需更换关键词或重复登录。
- **网关授权**　测试客户端仅对已核验的临时演示项目逐个批准五个 Sidecar 工具。访客可以调用 `run`，能读取工单，读取关联构建时网关在授权阶段拒绝。两轮共核对 8 条业务审计，6 次正常读取各转发一次，2 次拒绝均未转发。试用包没有预设审批，也没有改动全局配置。

[逐轮记录](experiments/trial-codex-rc14.json)保留事件分类、用时、推理计数和摘要。[检查程序](../tests/trial_model.py)在内存中用请求 ID 匹配每次业务调用与审计，检查身份、工具、阶段和上游尝试次数。第三问先将演示账号设为访客，模型必须调用 `open_login`，重新读取工单，再收到对同一构建的明确拒绝。回复只核对关键答案标记，不对整段文字做语义评分。

## 复核方法

本机为 macOS arm64，隔离 Debian arm64 虚拟机运行 Docker 20.10.24+dfsg1，Compose 5.1.1，包内 Linux amd64 镜像通过模拟执行。Codex CLI 0.177.3 使用本地 Qwen3.5-4B-Q4_K_M，llama-server b8960，种子 7124，温度 0.15。每问最多 9 次推理。测试取启动器生成的临时配置，核对本机 Unix 套接字、目录、Compose 命令和项目名，再交给真实 Codex app-server。[测试适配器](../tests/trial_model_client.py)统一模型看到的工具命名空间，复用[本地模型适配](codex-local.md#复核方法和限制)。三个问题的业务工具调用均由模型发起。没有测试交互式终端确认界面。

在隔离测试机准备 Python 3.12 或更新版本、Codex CLI、Docker Compose，并按上述链接启动本地模型，端口使用 18080。将 `TRIAL` 指向已核对来源的本地试用包，运行目录需允许 Docker 挂载。

```sh
mkdir -p "$PWD/target"
out=$(mktemp -d "$PWD/target/trial-test.XXXXXXXX")
set -- --archive "$TRIAL" --port 18080 --temp-root "$out" \
  --trial-sha256 89c9d401b09549ca1695a8944ac6026fb156a054a07f44a6c6cbfc0d4cbc8151
python3 -B tests/trial_model.py "$@" --approval-control --output "$out/control.json"
python3 -B tests/trial_model.py "$@" --output "$out/first.json"
python3 -B tests/trial_model.py "$@" --output "$out/second.json"
```

带 `--approval-control` 的命令在本次客户端版本上预期退出码为 1，还要确认第一问的事件均为 `client_approval_required` 且 `audit` 为空。另可运行[无模型接入检查](../tests/onboarding.py)，[本轮结果](experiments/trial-onboarding-rc14.json)包含重新导入镜像、停止构建服务和恢复后查询。

前一份试用包的 8 次调试单列。最初 2 次适配器误判客户端上下文，未请求模型。随后 4 次达到轮次上限，增加诊断后复现了审批拦截。限定演示工具审批后 2 次完成，后一次增加网关审计核对。调试共 60 次推理，当前包共 37 次，含对照组 9 次。97 次请求与本地模型服务完成记录及逐次输出 token 数相符。原始日志和请求 ID 不随包分发。
