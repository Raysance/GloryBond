# 服务器维护

GloryBond 的 Bot 与 Web 共用一个代码检出、运行环境和私有配置，分别由 systemd 服务管理。源码发布使用根 GitHub Actions 工作流，连接与配置同步见[开发与部署说明](../../docs/DEVELOPMENT.md)。

## 职责划分

| 内容 | 管理方式 |
| --- | --- |
| 应用源码与依赖 | GloryBond 主仓库和私有 SDK 子模块 |
| 凭据、登录态与身份映射 | Git 忽略的应用配置，通过 SSH 单独同步 |
| 数据库、消息归档与运行状态 | PostgreSQL、Redis 及私有业务存储 |
| 应用进程与反向代理 | 模块服务定义及主机集成配置 |
| 维护恢复点 | 按需临时保存，验证后清理冗余副本，保留项由用户确定 |

本目录维护 HOK 模块的管理和备份能力。共享数据库、代理、证书与其他应用按各自职责管理。

## 工具索引

| 工具 | 用途 |
| --- | --- |
| [modulectl.py](modulectl.py) | 模块状态、启停、导出与主机集成 |
| [snapshot_hok.py](snapshot_hok.py) | HOK PostgreSQL 与 Redis 业务数据快照 |
| [verify_export.py](verify_export.py) | 导出清单、文件和数据快照校验 |
| [refresh_export.py](refresh_export.py) | 补齐导出包中的维护工具，保留原始快照 |
| [sync_operations.py](sync_operations.py) | 预览或同步 HOK 维护工具，备份并移除过时入口 |
| [security_updates.sh](security_updates.sh) | 手动检查与安装官方系统补丁、服务检查、私有恢复点及必要重启 |
| [update_node_runtime.py](update_node_runtime.py) | 独立 Node 运行时同主版本更新及下载校验 |
| [clash_watchdog.py](clash_watchdog.py) | 共享代理连通性检测、故障切换和订阅刷新；见[维护说明](CLASH_WATCHDOG.md) |

主机安全维护覆盖共享服务，使用独立的 root 配置，不属于 HOK 模块导出或应用部署流程。当前更新和重启由管理员手动执行，日常更新、重启与 DNF 元数据预取定时器保持关闭，仅保留开机健康检查。安装位置、手动命令、空间清理和失败处理见[主机安全维护说明](SECURITY_UPDATES.md)。

维护工具同步以预览为默认行为，显式应用时先保存恢复副本。同步范围为 HOK 维护目录，应用配置、服务定义和其他模块保持原状。一次性迁移脚本与过期交接记录随清理移除。

## 内存与交换区

主机使用 Redis 6.2 的 `list-compress-depth 1`。长列表首尾各一个内部节点保持未压缩，中间节点可无损压缩。此设置作用于共享实例，新建列表和从快照加载的列表使用新配置。应用继续读写原 JSON，保持会话有效期、持久化规则和队列语义。不要通过清空 Redis、截断历史或停用快照来腾出内存。

变更前保存私有配置和最近一次成功的 RDB。用 `redis-cli CONFIG SET list-compress-depth 1` 调整运行值，并在实例实际读取的配置文件同步这一项。已有列表不一定立即压缩。在线整理只处理指定的 AI 事件列表，分批复制到带过期时间的临时键，逐条核对字节和顺序。用 `WATCH` 监视原键和待交换的副本，事务内按原键剩余时间设置新键并原子替换。并发写入、校验失败或原键过期都要放弃替换。回退时将运行值和配置文件恢复到原值，数据仍可直接读取。

[glorybond-zram.service](glorybond-zram.service) 为当前小内存主机提供 1 GiB 逻辑交换空间，使用 zstd 和优先级 100，保留较低优先级的磁盘交换文件。只在支持 zram 与 zstd、没有其他 zram 管理器的主机启用。已有 `zram0` 时跳过初始化。此单元由主机单独安装，应用部署不修改交换区。

在本目录以管理员身份安装并检查开机配置。

```bash
systemd-analyze verify "$PWD/glorybond-zram.service"
install -m 0644 glorybond-zram.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now glorybond-zram.service
swapon --show
zramctl
```

回退用 `systemctl disable glorybond-zram.service` 取消下次开机启用，当前交换区保留至维护重启。不要在内存紧张时强制关闭在用的交换区。

排查时对照 `redis-cli INFO memory` 的分配量、`redis-cli INFO persistence` 的最近保存状态与耗时、`free -m` 的可用内存，以及 `vmstat 1 5` 后几行的换入、换出和 I/O 等待。快照开始和结束时间可从 Redis 日志核对。仅凭交换区占用量无法判断是否还在频繁换页。检查 `/health` 和 SSH，并确认应用服务的启动时间。不要用全量读取大列表来估算内存。

## 备份与恢复

- 完整导出包含应用资源、配置、数据库快照和 QQ 会话，按私有材料保存与传输。
- PostgreSQL 使用一致性转储，Redis 快照覆盖 HOK 业务命名空间并保留有效期。恢复时核对目标和冲突，保留现有有效数据。
- 需要统一静止点时使用模块导出的静止模式；操作结束后恢复原有运行状态，共享服务保持运行。
- 恢复前验证导出清单和校验值，在独立位置检查内容，再准备依赖、服务和私有配置。环境重建使用当前项目依赖清单。
- 恢复后检查成员服务、Web 健康和 QQ 连接。源码回退与私有配置恢复分别处理。

新主机安装见[部署说明](../README.md)，公开边界见[发布约定](../PUBLICATION.md)。
