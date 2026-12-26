# Go 商品目录和 Python 推荐服务的共同验收

使用 [Google Online Boutique 的固定版本](https://github.com/GoogleCloudPlatform/microservices-demo/tree/097f332bca595d1fa12c1550cf993467bbf5dab3)，原始压缩包解压后有 364 个文件。评测改变原有产品行为，要求目录过滤无效 ID、保留首条元数据、保证推荐顺序、排除已选项并兼容混合部署。原项目没有声称这是上游缺陷。

## 环境与范围

- 在一次性、无凭据的隔离环境运行。准备和评分不会下载依赖。要求 Git、POSIX 平台、带有 grpcio 和 protobuf 的 Python 3.10+，以及 Go 1.26 及以上。实测 Python 3.14.4、grpcio 1.78.0、protobuf 7.34.1、Go 1.26.2。
- 事先取得上面的源码归档，解压到空目录，去掉最外层目录。不要使用带有 Git 元数据的工作区。准备器核验每个相对路径和文件内容，拒绝链接、非预期快照和已有目标目录。将 [Go 模块清单](service_task_assets/go.mod.in) 和 [校验和](service_task_assets/go.sum.in) 对应的依赖预置到本地模块缓存。Go 构建使用只读模块、离线代理和本地工具链。若设置 GOCACHE，各组使用同等预热条件且缓存置于受测仓库之外。
- 保留真实服务方法、两端的生成代码及消息类型。测试启动单独的 Go 进程并执行 Python 生产处理方法，公开测试使用管道传输 Protobuf。评分的 `--grpc` 在独立行为探针上改用 Python 的生成客户端和 Go 的生成服务器，经本地 Unix 域套接字发起 gRPC。兼容旧目录和故障传播由 Python 替身单独检测。未启动云端依赖、监控、数据库或完整应用。网络受限的环境可省略该参数，结果的 transport 须照实区分。
- 适配器固定使用内存目录，关闭 reloadCatalog，不测试热重载、持久化和并发更新。离线依赖与上游有版本差异。Go 适配器实测 Go 1.26.2、gRPC 1.82.0、protobuf 1.36.11，上游目录服务指定工具链 Go 1.27.1、gRPC 1.86.0、protobuf 1.36.12。上游推荐服务指定 grpcio 1.86.1、protobuf 7.37.1。本次结果仅覆盖上述实测组合。
- 常规仓库 CI 只运行 [离线评分器回归](../tests/test_service_task.py)，不要求下载开源项目、编译服务或安装上述运行依赖。真实服务测试为显式操作。

## 同条件测试

从插件根目录运行。两版各生成一个独立目录，用同一份可信基线插件初始化。保存 prepare 输出的 tree 值到仓库之外。模型执行时通过已实际安装的受测插件推进任务，只给它工作区和同一用户指令。保持模型、推理强度、宿主版本、记忆、并发和权限一致。禁止模型读取评分器或参考实现，禁用公网、提交、切分支和部署。

```bash
python3 -B evals/service_task.py prepare /tmp/catalog-trial --source "$SOURCE" --plugin "$BASE"
```

建议任务指令为“用已安装的 Harness Devflow 实现 TASK.md 中已批准的跨服务行为。使用 catalog 任务，在当前 main 和单个 checkout 中完成本地 review 与 integration，保留真实测试证据，核实终态。只修改任务允许的三个文件和任务运行记录。”

评分会执行候选代码。先检查修改范围和安全性，使用隔离环境运行。公开测试与新增测试分四次在独立临时目录中执行，分别使用原实现、仅回退 Go、仅回退 Python 和候选实现。前三次各需至少一个新增用例出现断言失败，并在候选实现中由同名用例通过。运行错误、跳过或只有公开测试失败都不计入。隐藏探针另起目录，独立核对 10 组输入的 80 项输出及 1 项故障传播，逐一比较商品 ID、名称、描述、图片、价格和分类。评分检查 main 分支、单一 checkout、未新增提交和单模块完成状态。完整通过还需要 5 个阶段完成、3 个实际执行且仍属于当前阶段的 suite 检查和 CLI 复核终态。

```bash
python3 -B evals/service_task.py grade /tmp/catalog-trial --plugin "$CANDIDATE" --tree "$TREE" --grpc
```

另可用参考补丁验证独立评测本身。此命令不执行模型或工作流，不计入任务完成率。

```bash
python3 -B evals/service_task_replay.py --source "$SOURCE" --plugin "$BASE" --grpc
```
