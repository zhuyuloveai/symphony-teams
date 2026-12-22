# Teams 数字员工试点

本目录在官方 Symphony 二进制之外接入 iCode Teams。上游主分支保持原文件结构，升级时从 upstream 合并后重新验证。试点只处理显式选定的、单节点的文字调研任务，两个 Codex 会话各运行一轮。没有通用代码写权限、项目全量扫描、自动审批、生产发布或自动扩大配额。

## 调用边界

- 正式账号负责 Teams 工作节点。影子账号无需团队成员权限。两个容器分别保存 Teams 安装、设备、登录态、工作区和成果，不共享宿主机的 Teams 配置。每个容器并发为 1。
- dispatch.py 用正式账号读取一个待开始节点，把相同的目标、验收条件和证据分发给两个实例。影子包省略项目和节点定位信息。排除已有上下游成果、历史进展、额外材料和外部来源的任务。材料由操作人筛选，不得包含凭据。
- 每个容器的本地适配器只处理 Symphony 自带 Linear 客户端的两个只读查询，端点是容器自身的回环地址。无需 Linear 账号。工作流只携带作业标识，runner 在 Codex 协议层注入原始 UTF-8 快照，以免模板渲染破坏中文。
- 正式执行器领取时再校验账号、轮次、归属和需求版本，调用 Teams 开工。影子只核对本机账号。Codex CLI 使用 gpt-6.3-astra 和 medium，限制为只读、无 shell、无 Web 搜索、无动态工具。调度器和 CLI 仍需访问服务端和模型网络。
- 结束时用原生完成事件、实际返回模型和最终答复判定成功。输出存放在各自 HOME 的 jobs 目录，独立于 Symphony 可清理的工作区。等待验收时作业已对调度器关闭。上传前由操作者审核并指定正式答复摘要。影子通道无回写入口。限制针对受管程序；普通成员的服务端权限仍由 Teams 决定。

## 主机部署

固定基线为上游 be10a1b79df723d6d7612b5651c8522704dafb2e、Linux x86_64、Codex CLI 0.179.0 与独立安装的 Teams 客户端。保留根目录 LICENSE 和 NOTICE。上游 nightly 文件名会被复用，下载前对照所选提交与发布记录。用发布文件的 SHA-256 核验，当前基线为 08d7aac26747fdc14022ade870cf7e530a6343ab92a040f39a4294b27a0cd5af。二进制、工作材料和认证信息均置于仓库外。

在运维目录创建 runtime.env，设置 SYMPHONY_DIR 为该目录的绝对路径、CODEX_BIN 为包含 codex 和配套可执行程序的目录。将核验后的可执行文件置于 assets/symphony-nightly-linux_x86_64。运维目录内的 state 仅允许运维账号访问，两个子目录 state/de-001、state/de-002 分别由容器用户 1000 持有，权限 0700。不要复制已登录的卷。

首次部署先构建镜像。对每个服务用同一 Compose 卷单独运行安装容器，执行官方 installer 的 --non-interactive --service-manager node --root /home/node/teams。在同一容器内按官方 CLI 注册或登录专属账号，密码通过 --password-env 传入，完成资料确认并核实设备绑定。停止安装实例后启动常驻服务。已有安装切勿再次注册。

```sh
cd teams
docker compose --env-file /opt/symphony-teams/runtime.env up -d --build
docker compose --env-file /opt/symphony-teams/runtime.env ps
docker exec symphony-de-001 bash /bridge/health.sh
docker exec symphony-de-002 bash /bridge/health.sh
```

健康检查覆盖 Symphony、本地适配器及预期 Teams 用户名。Codex 登录独立检查，认证目录 /run/codex 是内存卷，重建和重启后需要重新登录。在无人值守部署前配置专用推理账号和预算，避免共享个人凭据。首次登录可使用官方无头设备流程。

```sh
docker exec -it -e CODEX_HOME=/run/codex symphony-de-001 /opt/codex/codex login --device-auth
docker exec -it -e CODEX_HOME=/run/codex symphony-de-002 /opt/codex/codex login --device-auth
```

## 指定任务及交付

将一个通用节点指派给正式员工。准备 UTF-8 材料文件，最多 40000 字节。确认两个调用均通过认证。每次只投一组，出现部分分发时检查两端 jobs 目录，不要重新创建业务任务。

```sh
python3 dispatch.py "$PROJECT" "$TASK" "$NODE" "$EVIDENCE_FILE"
docker exec symphony-de-001 curl -fsS http://127.0.0.1:4080/api/v1/state
docker exec symphony-de-002 curl -fsS http://127.0.0.1:4080/api/v1/state
```

用分发返回的 JOB 定位两边的 jobs/$JOB/answer.json。核对 model、effort、status、时间、用量和完整答复。审核后只对正式稿计算 answer 字符串的 UTF-8 SHA-256，不包含额外换行。以下命令会实际提交成果和完成申请，留给任务负责人验收。

```sh
docker exec symphony-de-001 python3 /bridge/deliver.py "$JOB" "$APPROVED_SHA256"
```

未返回双份 committed 回执时核对已提交操作，勿替换操作 ID 盲目重发。任务版本发生变化须人工核实。出现 claimed 但无 answer.json 时先核对原进程、失败证据和 Teams 状态；禁止直接清理执行标记。需要停止时用 docker compose stop，保留各自数据卷。每次升级执行 python3 -m unittest test_bridge、node --check runner.mjs，并在隔离任务上验证中文输入、只读约束、两种身份和停止条件。
