# 项目结构

应用源码统一放在 `src/glorybond/`。`src` 只是源码目录，`glorybond` 是 Python 包名；例如 `from glorybond.agent.chat_context import ChatModel`。Bot、Web 和本地聊天控制台独立启动，共用业务模块、配置与存储。

```text
src/glorybond/
├── apps/
│   ├── qq/             NoneBot 插件、事件路由、消息出口与 QQ AI 适配
│   ├── web/            FastAPI 页面、管理后台及原有 Jinja 模板
│   └── console/        本地聊天网页入口与静态资源
├── features/
│   ├── game/           战绩、玩家、英雄、排行与分析
│   ├── subscriptions/  B站和 X 订阅流程
│   ├── chat/           聊天业务、日报提示和轨迹组装
│   ├── kpl.py          职业赛事业务
│   └── facade.py       既有业务门面与跨模块编排
├── agent/              共用模型协议、上下文、工具、记忆、角色与任务
├── accounts/           登录会话、认证、凭据存储与登录 worker
├── integrations/       外部 API 与私有 SDK 的宿主适配
├── storage/            文件缓存、数据库入口与 SQL 定义
├── rendering/          图片、图表和消息卡片绘制
├── config/             配置投影与运行路径
├── runtime.py          进程内服务引用和动态状态
├── time.py             时间转换与业务时间函数
└── common.py           既有通用库导入和日志辅助
```

`apps` 处理渠道输入、身份、权限和交付；`features` 组织用户功能；`integrations` 处理外部协议。比如分享 B站视频由 `apps/qq/handlers/bili_video.py` 接收，经业务门面调用 `integrations/bili_media.py`，文件由 `storage/files.py` 缓存，最后沿 QQ 消息出口发送。订阅使用同一条下载与交付路径。

[2026 年度战报](web/annual.md)的 QQ 入口 `apps/qq/handlers/annual.py` 根据当前 QQ 绑定返回短链接或邀请，`apps/web/annual.py` 校验清单的分享范围、角色开关和旧邀请，提供年报、素材和独立的只读查询。`features/game/annual_dialog.py`、`annual_cache.py`、`annual_questions.py` 分别管理短期会话、按角色加载与战绩问答。`storage/annual_reports.py` 校验发布包和访问范围，`storage/annual_archive.py` 用固定的只读查询生成个人投影。离线检查见 `tools/maintenance/annual_reports.py`。

`agent` 与 `accounts` 不依赖 NoneBot 启动。真正注册机器人事件和定时任务的入口是 `glorybond.apps.qq.plugin`，导入包目录本身不会启动机器人。Web 模板继续使用已有 HTML/CSS/JS，不引入前端构建系统。现有业务门面继续保留稳定调用接口，避免在移动目录时同时改变业务规则。

QQ 的 `dump_today` 保存当批战绩后，`features/game/battle_analysis.py` 通过既有门面将合格对局去重入队。入队完成后才激活批次。`apps/qq/scheduler.py` 的 `battle_analysis_archive` 每五分钟最多处理一局，`storage/battle_analysis.py` 持久化时隙和本批暂停状态，`storage/sql/battle_analysis.sql` 幂等升级队列表。营地对局号使用原始字符串，整数主键仅用于定位。旧队列不重放。原始 JSONB 保留在私有库，AI、模型 SQL 和 Web 均不增加回顾入口。

QQ 异常统一在 `apps/qq/errors.py` 组装诊断，事件入口绑定会话目标，业务层通过回调交付部分失败，消息出口发送原生合并记录并阻止诊断递归及自动化触发。后台错误钩子由 `scheduler.py` 注册，详情见[错误报告](ERROR_REPORTING.md)。

B站与 X 定时订阅的连续失败通知由 `apps/qq/interval_jobs.py` 管理，检查与异步投递分别计数。调度上下文将任务来源绑定到消息队列，投递按实际 QQ 回执确认；`storage/notification_state.py` 用 Redis 原子保存失败次数和本次连续故障是否已通知。

戳一戳文字由 `apps/qq/handlers/poke.py` 绑定可信群、用户与时间，经 `features/facade.py` 读取有时间边界的本群聊天和本人历史。`features/chat/prompts.py` 在一次模型请求中选题并生成正文；`storage/poke_history.py` 用 Redis 保存有界、短期的生成话题及素材ID，已用旧素材在选题前排除，当前群聊保留；不充当送达回执或事实来源。

Steam 在线详情由 `integrations/steam.py` 直接向 `api.steampowered.com` 请求。`GetPlayerSummaries` 确定可见的当前应用，`IPlayerService/GetPlayerLinkDetails` 每批最多查 100 个在玩账号。`ICommunityService/GetAppRichPresenceLocalization` 仅按应用读取简中和英文翻译，进程内最多缓存 64 个应用、每份 6 小时。两个附加方法未列入 Steamworks 的公开接口文档，缺失时按可用字段展示。`features/game/online_status.py` 仅在本次查询中按应用和分组标识合并成员，输出显示文本、人数和连线跨度。渲染、文字和 AI 复用结果，无额外登录或后台采集。

QQ `#在线` 沿用 `features/game/online_status.py` 的营地与 Steam 并发查询。在线遍历和单人状态通过 `_OnlineBatch` 选择账号。每个 `userlist` 配置项查一次营地资料，保留单独登记的小号。在返回的 `roleList` 中本地匹配登记的 `roleId`，不按区服追加请求。仅 `gameOnline=2` 时再查一次该角色的对局，获取英雄、模式、时长及同局标识。`integrations/camp.py` 的副号池仅开放这两种读取，共享 Redis 限速。报警和补查留在业务层，主号仍复用常规业务实例。文字与状态图共用分组，只有明确请求图片的入口加载头像和图标。营地按登记角色取 `roleIcon`，与日报复用 `integrations/wzry.py` 的头像地址检查。`integrations/steam.py` 从同一份玩家摘要中选取头像，按公开应用编号解析商店图标，`storage/files.py` 复用战局素材缓存，`rendering/gen_online_status.py` 使用共享画布绘制。分区图标使用腾讯发布的[王者荣耀](https://apps.apple.com/cn/app/id989673964)和 Valve 发布的 [Steam Mobile](https://apps.apple.com/us/app/steam-mobile/id495369748) 应用图标，分别保存为 `resources/bot/honor_of_kings.jpg` 和 `resources/bot/steam.jpg`，不在查询时下载。AI 的 `online_process` 仍返回原有文字和错误汇总。

QQ `#在线` 沿用 `features/game/online_status.py` 的营地与 Steam 并发查询。文字与状态图共用分组，只有明确请求图片的入口加载头像和图标。营地按登记角色取 `roleIcon`，与日报复用 `integrations/wzry.py` 的头像地址检查。`integrations/steam.py` 从同一份玩家摘要中选取头像，按公开应用编号解析商店图标，`storage/files.py` 复用战局素材缓存，`rendering/gen_online_status.py` 使用共享画布绘制。分区图标使用腾讯发布的[王者荣耀](https://apps.apple.com/cn/app/id989673964)和 Valve 发布的 [Steam Mobile](https://apps.apple.com/us/app/steam-mobile/id495369748) 应用图标，分别保存为 `resources/bot/honor_of_kings.jpg` 和 `resources/bot/steam.jpg`，不在查询时下载。AI 的 `online_process` 仍返回原有文字和错误汇总。

观战由 `apps/qq/handlers/live_watch.py` 调用共享营地适配层；SDK管理唯一的持续直播和最新帧，`features/game/watch_lineup.py` 只投影观战响应，通过 `rendering/gen_battle_power.py#render_lineup` 展示已有指标，账号标识只用于成员匹配。对局预言与赛后底蕴共用 `gen_battle_power.render`，使用不同标题与对局号显示规则。图片IO归 `storage/files.py`，阵容的会话/对局去重与实际回执归 `storage/watch_lineups.py`，统一沿 QQ 队列交付。

观战后的结束战绩确认由 `apps/qq/handlers/watch_reports.py` 编排，`features/game/watch_report.py` 从已有详情路由投影精确对局参数并匹配历史行；`storage/watch_reports.py` 保存短期确认和跨重启任务；群确认按机器人和群共享，任一同群成员可回答，首个有效回答原子消费，私聊仍按本人会话隔离。任务保留原请求者和原目的地，`scheduler.py` 注册检查。单局生成复用个人战绩处理器，统一消息出口复用同一文字/图片组装。

QQ 时长排行由 `features/game/game_activity.py` 汇总王者与 Steam 记录，调用 `rendering/gen_gametime_table.py` 生成单张 PNG。顶部游戏分布最多 8 项。主榜按同人合并，Steam 明细从合并前的账号记录生成。`integrations/steam.py#steam_player_names` 仅为有时长的账号分批请求 GetPlayerSummaries，按账号匹配 `personaname`，渲染层只接收昵称和时长。王者图标来自 `storage/files.py#load_online_status_icons`。Steam 的 `appid` 与 `img_icon_url` 取自本轮近期游戏记录，经 `integrations/steam.py#steam_app_icon_url` 校验后复用在线图的 CDN 读取及图片缓存。个人文字查询不取图或查询昵称。

根目录只保留项目说明、统一依赖、启动脚本及这些职责明确的目录：

| 目录 | 内容 |
| --- | --- |
| `src/` | 应用包和三个私有 SDK 的导入链接 |
| `tests/` | Bot、共享能力和 `tests/web/` 页面测试 |
| `docs/` | 架构、开发、发布说明，`manual/` 功能手册与 `web/` 页面指南 |
| `resources/` | 字体、图片、公开演示素材和 `agent/` 参考目录 |
| `deployment/` | Actions 发布入口、systemd 模板、安装和服务器维护 |
| `tools/` | `debugger/` 本地调试、`maintenance/` 数据维护、`publication/` 发布边界检查、`examples/` 独立示例 |
| `vendor/` | 三个私有 SDK 的固定 submodule 引用 |

SDK 保留各自公开包名 `agent_runtime`、`hok_research`、`hok_camp_client`，通过 `src/` 下的链接指向 `vendor/`，不把实现复制进公开仓库。功能手册的源码索引随路径同步迁移，并由 `tools/maintenance/validate_agent_manual.py` 校验。

`.env`、`config.yaml`、`data/`、`file_transfer/`、`log/` 和已有虚拟环境仍保存在私有运行目录。目录重构不迁移数据库、Redis 键、登录会话或公开 URL。原有本地调试环境 `local_debugger/.venv` 继续复用，调试代码入口改为 `python -m tools.debugger`；可用 `HOK_DEBUG_VENV` 指定其他环境。

启动及验证命令见[开发与部署](DEVELOPMENT.md)。生产发布会更新 Web 的 Python 模块入口并保留原 systemd 用户、环境文件、端口和其他主机设置；更改前保存原 unit，重复发布不会重复迁移。
