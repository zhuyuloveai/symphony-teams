# Teams 数字员工

适配器运行在官方 Symphony 二进制之外。两套容器各有独立的 Teams 登录、设备、Codex 授权目录和作业目录。上游升级时合并 upstream 分支，核对二进制校验和，重新验收本目录即可。

## 在 Teams 派单

- 正式任务使用通用任务模板，填写目标和验收条件，将待开始的工作节点指派给正式员工。仅设置任务归属人不会触发执行。支持源码只读分析、技术调研与问题定位。不要分配需要写代码、发布、外部资源、人工审批或额外材料的任务。
- 在人类开工前给同类任务加 `AI影子` 标签。正式容器发现进行中的人工节点后，向影子容器发送脱离项目定位信息的需求快照。已存在成果、进展、外部来源或附件的任务跳过。影子容器只读挂载队列，不加入项目、不写回 Teams。标签只应加在已获准用于比较的任务上。两次轮询之间就完成的任务可能不会被采样。
- 在指派正式员工之前加上 `AI双跑`，两位员工会独立处理同一份输入，只有正式员工申请验收。正式执行与影子执行相互独立，其中一方遇到配额限制不会阻塞另一方。
- 两名员工各并发 1，每个新加坡自然日最多接收 5 个新作业。每隔约 30 秒分页拉取。只响应已就绪且分配到本人的可开工动作。正式执行时再核验身份、归属、任务和流程版本、轮次及正文。已开始的自动作业从本地记录恢复，其他人的进行中节点不会被接管。
- 默认运行 Codex CLI、gpt-6.3-astra、medium。关闭 shell、插件和网络搜索，只提供只读源码搜索与分段阅读工具，每次执行最多 40 次工具调用。模型服务和 Teams 客户端仍需联网。代码来自部署时固定的 Git 快照，工作区未提交文件和 Git 配置不进入容器。
- 运行预算从首次开工算起 60 分钟，运行失败最多重试两次。重启中断的调用会重新计算，可能重复消耗推理额度。完成事件、模型、非空答复和实际读取记录通过检查后，自动提交文字成果并请求负责人验收。标记需人工处理的答复暂停。程序不自动批准、合并或发布。普通成员的服务端权限仍由 Teams 决定。

## 主机部署

验证基线为上游 be10a1b79df723d6d7612b5651c8522704dafb2e、Linux x86_64、Codex CLI 0.179.0 和独立安装的 Teams 客户端。保留根目录 LICENSE、NOTICE。上游 nightly 会复用文件名，核对所选提交与发布文件，该基线的 SHA-256 为 08d7aac26747fdc14022ade870cf7e530a6343ab92a040f39a4294b27a0cd5af。

运行目录位于仓库外，以下示例使用 /opt/symphony-teams。创建权限 0600 的 runtime.env，设置 SYMPHONY_DIR 为运行目录、CODEX_BIN 为包含 codex 和配套程序的目录、TEAMS_PROJECT 为项目标识、TEAMS_SOURCE 为只读源码快照绝对路径。仅挂载已审核且允许模型读取的源代码。新建空目录导出快照，将下列命令中的 SRC 指向 Teams 源码仓库。

```sh
set -euo pipefail
REV=$(git -C "$SRC" rev-parse HEAD)
mkdir "$TEAMS_SOURCE"
git -C "$SRC" archive "$REV" -- business framework engineering console observability operations docs README.md | tar -x -C "$TEAMS_SOURCE"
printf '%s\n' "$REV" > "$TEAMS_SOURCE/REVISION"
```

将核验过的可执行文件放入 assets/symphony-nightly-linux_x86_64。state 仅允许运维账号访问。创建 state/de-001、state/de-002 和 exchange，分别由容器用户 1000 持有，权限 0700。主机上的其他用户不得拥有这些目录的访问权限。不要共用登录卷、复制授权文件或将运行数据放到 Git 仓库。

首次安装先构建镜像。对每个服务用相同挂载单独运行安装容器，执行 Teams 官方 installer 的 --non-interactive --service-manager node --root /home/node/teams。通过 CLI 为两位员工分别注册或登录并核对设备。将 Compose 中的 ACCOUNT 改为各自的用户名。已有安装无需重新注册。

```sh
cd teams
d=/opt/symphony-teams
docker compose --env-file "$d/runtime.env" up -d --build
install -m700 login-employees "$d/login-employees"
"$d/login-employees"
docker compose --env-file "$d/runtime.env" ps
docker exec symphony-de-001 bash /bridge/health.sh
docker exec symphony-de-002 bash /bridge/health.sh
python3 report.py "$d"
```

在受信任的交互终端使用登录脚本，按官方页面提示完成两次 ChatGPT 设备授权。各自的 CODEX_HOME 为独立持久卷内的 /home/node/codex-private，目录权限 0700。Codex 管理续期。授权失效时暂停接单并在 Docker 健康状态与日志中告警，再次运行登录脚本。Teams 拒绝权限后会保留 permission-blocked 标记，运维核对权限和未决请求后再解除。未配置外部消息通知。

## 验证与恢复

运行 `python3 -m unittest test_bridge test_worker` 和 `node --check runner.mjs`。发布前验证中文输入、读取范围、两种身份及自动申请验收。重启后查看两轮 POLL_OK、登录状态、作业回执和重试队列。Docker 的 unless-stopped 策略负责异常重启。monitor.sh 检查调度进程、适配器和轮询心跳。主动停机使用 docker compose stop 并保留数据。

jobs 下按任务、节点、轮次和版本生成唯一目录。写操作先保存意图，服务端确认后保存回执。缺少回执时按原操作标识查询，确认未提交才以相同内容重试。已交付的作业不会再次执行。遇到 paused、缺失材料或指派变更时检查对应 Teams 节点与本地回执，勿删除执行记录强制重发。不要将业务内容或认证信息附在公开 Issue 里。

report.py 只在主机本地汇总两边的模型耗时、用量和重试次数。人工作业使用初次观察时的任务更新时间与首次成果时间估算经过时长，并记录节点状态和轮次变化。该估算包含等待时间，不能直接作为人工工时或质量分数。质量请按同一验收标准独立评审。
