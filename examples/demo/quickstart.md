# 用一张工单试用 Gatefinch

需要本机 Docker、Compose 插件、POSIX shell 和支持 stdio MCP 的客户端。请在 macOS 或 Linux 的项目根目录操作，使用本机 Unix 套接字连接 Docker。示例只包含合成数据。无需安装 Rust 或 Python。首次从源码构建需要联网下载镜像和依赖。

## 1. 启动

Docker 在虚拟机内运行时，把项目放在宿主机和虚拟机都能以同一绝对路径访问的共享目录。两个示例服务会只读挂载 `examples/demo/upstream.py` 和 `examples/demo/ready.sh`。如果报挂载源不存在，先在原目录执行 `sh examples/demo/quickstart.sh down`，再换到共享目录重试。

```sh
sh examples/demo/quickstart.sh up
```

如果已按[本地候选包说明](../../packaging/README.md#服务镜像)校验并加载同版本 Linux amd64 镜像，可改用 `sh examples/demo/quickstart.sh up --image` 跳过编译。ARM 主机需要 amd64 模拟支持。两种方式都会使用 `python:3.12-slim-bookworm` 运行示例上游，本机没有该镜像时会下载。

等待终端显示 `Ready` 和一段配置。新项目会选中开发者身份。启动时先等两个示例服务分别收到有效会话的 `tools/list`，再通过 Sidecar 检查授权目录，全程不读取工单。服务重启后，重新发现工具可能需要数十秒。两套示例上游都与 Gateway 共享回环网络，无需映射端口。

## 2. 让客户端接入

选一种方式。临时试用 Codex CLI 时，在同一目录运行以下命令。启动后直接进入第 3 步。这个参数只给本次进程添加演示服务，不写入 `config.toml`。客户端已有的其他配置仍可能生效。

```sh
demo=$(sh examples/demo/quickstart.sh config --codex-cli) && codex -s read-only -c "$demo"
```

也可手动保存配置，适合需要重启客户端或使用图形界面的情况。

- **JSON 客户端**　把启动输出中 `mcpServers` 下的这一项合并到已有配置。需要重新查看时运行 `sh examples/demo/quickstart.sh config`。
- **Codex TOML**　运行 `sh examples/demo/quickstart.sh config --codex`，将输出的整段 TOML 加到当前使用的 Codex 配置文件中，默认位置为 `~/.codex/config.toml`。已有同名段时只替换该段。

手动保存后重载客户端，打开新会话。请保留配置里的项目名、本机路径和 Docker 套接字。移动目录前先关闭此项目，移动后重新生成配置。配置包含本机路径，请勿公开分享。

## 3. 依次提问

若客户端要求确认调用，核对请求来自本次配置的 `gatefinch-demo-数字` 服务，再确认当前演示操作。即使使用只读模式，客户端也可能要求确认。遇到 `requires approval` 时，先在支持交互确认的客户端重试。请求此时还未到达网关，无需反复改搜索词、重新登录或关闭全局审批。

> 请只用刚接入的 Gatefinch 演示工具，先搜索工单详情，查 OPS-42，告诉我关联构建号。

> 用刚查到的构建号查询构建结果。哪个步骤失败了？预期值和实际值分别是什么？

客户端初始只会列出五个 Sidecar 工具。第一次搜索会载入所选身份。若找不到工具，在项目根目录运行 `sh examples/demo/quickstart.sh check`，按提示恢复服务。客户端和终端需有权使用同一个本机 Docker 引擎。

## 4. 在同一会话切换身份

保持客户端开启，在另一个终端进入原项目目录，运行以下命令。

```sh
sh examples/demo/quickstart.sh guest
```

> 请调用 open_login 切换到访客，重新查询 OPS-42，再尝试用 run 调用 builds.get 查询关联构建。请报告两次工具调用的实际结果，不要复述之前的答案。

访客应能读工单，但搜不到构建工具，直接调用也应被拒绝。切回开发者时运行 `sh examples/demo/quickstart.sh developer` 并再次调用 `open_login`。修改所选身份不会替已登录会话切换身份。演示目录的访问者有权选择两种身份，只适合本机试用。

## 5. 清理

退出客户端。如果手动添加过配置，只移除本次添加的段落。在原项目目录运行以下命令。脚本按目录区分项目，不清理其他副本和镜像。容器移除后，临时身份会一并消失。

```sh
sh examples/demo/quickstart.sh down
```
