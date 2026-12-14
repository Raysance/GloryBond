# 营地 SDK 接入

营地能力使用私有 `hok-camp-client` 0.10.1，具体提交以gitlink和RELEASE.md为准。SDK独立提供登录、状态、营地好友列表与申请、业务查询、对局走势与完整回顾、直播地址及视频帧接口，不依赖本项目或Android。

项目与 SDK 使用同一 Python 3.13 运行版本。SDK CI 只运行一个含 video 扩展的测试任务，仓库检查和构建各执行一次；日常通过仓库提交与固定 gitlink 更新，不创建额外 GitHub Release。

## 会话归属

主号会话位于 `HOK_DATA_DIR/account_sessions/camp-session.json`，可选的在线副号使用同目录的 `camp-online-session.json`，权限0600，由SDK读取和保存。Bot/Web只向 `CampClient(state_file=...)` 传路径，不读取token、userKey、完整登录响应或调用 `export_session()`。每次查询前调用 `reload_session()`；同一进程复用实例，保留至少1秒的请求间隔。

管理员登录流程在临时SDK文件中完成扫码和角色选择。原会话继续可用；远端验证、挑战期限和Redis租约均通过后，在主副号共用的发布锁内通过 `same_account_as` 检查另一份会话，拒绝相同营地账号，再调用 SDK `save_session()` 带旧版本标识原子发布。并发更新时SDK拒绝覆盖，业务配置、玩家映射与.env不写入营地凭据。

旧.env完整会话只在部署时由SDK的 `tools/session/import_saved_session.py` 离线迁移。工具不联网、不打印内容、不覆盖已有目标、不修改源文件。旧营地配置字段不再用于请求。正式会话需作为私有运行数据备份，不能放进公开产物目录。

## 文件职责

| 文件 | 职责 |
| --- | --- |
| `src/glorybond/integrations/camp.py` | 计算会话路径，复用SDK客户端，通过公开截图接口保留推进中的直播 |
| `src/glorybond/integrations/wzry.py` | Bot调用入口，记录不含服务端正文的错误类型 |
| `src/glorybond/apps/web/utils.py` | 保持网页业务签名，传SDK会话路径 |
| `src/glorybond/accounts/providers.py` | 登录页面编排，只接收状态和角色标签；SDK保存会话 |
| `src/glorybond/accounts/manager.py` | 授权、限速、挑战期限与租约，成功后触发SDK提交 |
| `src/glorybond/apps/qq/handlers/live_watch.py` | 解析观战目标，先回调阵容再返回新帧，映射安全提示 |
| `src/glorybond/features/game/watch_lineup.py` | 只投影当前观战的展示字段与成员标记，复用底蕴卡片，缺失数值用“—”表示 |
| `src/glorybond/storage/files.py` | 有界读取缓存头像，为阵容图与截图创建独立产物文件名 |
| `src/glorybond/storage/watch_lineups.py` | 按机器人、会话、对局原子入队去重，独立记录投递结果 |
| `tests/test_camp_sdk_boundary.py` | 路径式调用、实例复用、公开接口及协议隔离 |
| `tests/test_event_live_watch.py`、`tests/test_watch_lineup.py`、`tests/test_watch_strength_template.py` | 解析、阵容顺序、缺失值显示、去重与回执、会话复用、并发拒绝及安全输出 |

## 业务映射

| 原调用reqtype / 功能 | SDK公开接口 |
| --- | --- |
| btlist / btlist_url | get_battle_list |
| btldetail | get_battle_detail |
| profile / season | get_player_profile / get_current_season |
| heropower / allhero / herostatistics | get_hero_power / get_heroes / get_hero_statistics |
| heroranklist / honorranklist | get_hero_rankings / get_honor_rankings |
| watchbattle（预言阵容） | get_watch_battle_info |
| 观战截图与首次阵容 | capture_watch_frame(on_battle_info=...) |

预言使用阵容资料；截图使用直播视频，不能用流状态替换原阵容返回结构。SDK负责端点、协议、签名、解密、IM等待、心跳和媒体生命周期，宿主不维护任何副本。公开 `capture_watch_frame` 返回状态、固定原因、JPEG、原始阵容快照及复用标记，不返回签名URL。命令使用 `asyncio.to_thread`；同一进程的并发截图立即拒绝，不排队。

`on_battle_info` 在目标身份校验后、等待媒体就绪前收到已有 `battleInfo`，不新增资料查询。回调只向本次独立图片线程提交任务后立即返回，头像下载与绘制不阻塞SDK处理就绪通知和心跳；截图处理返回前等待该任务结束，保证阵容先入队。等待预算仍由SDK遵循本地上限与服务端时限，不因绘图延长。宿主首次在当前会话发送该局阵容。观战、预言和对局底蕴共用卡片样式。观战展示昵称、英雄和玩家头像、英雄战力、英雄场次与英雄胜率。胜负场次均已知时才计算总场次，缺失数值显示“—”。观战不触发完整底蕴采集。优先读取原有本地英雄头像，其他图片同时加载，最多等待12秒、缓存7天。底色评分仅使用有效的英雄战力、场次、胜率，权重分别为2、1.3、2；战力按 p/(p+5000)、场次按 n/(n+100) 归一后对存在项重新归一权重，不补零，不显示为完整底蕴。玩家行底色按该评分相对全局有效均值的偏差调整红绿和深浅。阵容与截图依次入队，阵容失败不丢弃直播；Redis原子去重一天，QQ明确失败才允许后续手动请求重发，结果未知不重发。

SDK持续解码同一目标的直播，仅保存最新JPEG。重复截图等待本次请求之后的新帧，不重新申请；结束、错误、目标变化、凭据变化及关闭时清理，旧读取器未退出不新建。进程退出通过既有客户端关闭入口清理。首帧可能仍在加载或追赶，本地帧年龄不能推断真实直播延迟。等待就绪通知超时与视频解码错误分别提示；不可观战的返回值与 `watch_unavailable` 异常共用原因映射，分别说明战绩不可见、模式不支持、未标记可观战、缺少入口、当前对局歧义和观战限制等。原因不足时明确未知，不推断好友或隐私规则。宿主日志记录白名单原因、已知或数值错误码、固定状态、复用标记和总耗时，不记录玩家身份、原始错误正文、阵容正文或播放地址。

观战结束推送仅在用户回答“是”后启用，宿主用已有 `battleInfo.battleDetailUrl` 的明确战绩参数定位目标，按分钟经共享客户端请求战绩列表；按 `gameSeq`、`gameSvrId`、`pvpType`、`relaySvrId` 精确匹配已结束记录。观战中的中转编号可用无符号32位数表示，战绩列表可用对应的有符号32位数表示；宿主只在该范围内归一比较，缺失、越界和真正不同的编号不能匹配，详情请求保留结束记录中的原始表示。当前玩家已开始下一局不否定旧局的结束记录。匹配后复用个人战绩查询的归档读取、单局生成和发送流程，自动推送将开头的“最后一局”改为“观战对局战绩”。没有额外观战申请，也不新增SDK端点。缺少参数时不按时间或最新记录猜测。

## 在线查询与补查

每个 `userlist` 配置项查一次营地资料，保留单独登记的小号。在返回的 `roleList` 中本地匹配登记的 `roleId`，不按区服追加请求。仅 `gameOnline=2` 时再查一次该角色的对局，获取英雄、模式、时长及同局标识。正常请求数等于登记条目数加正在对局的登记角色数，头像下载、Steam 和异常补查另计。

`integrations/camp.py` 的 `OnlinePool` 只接受在线状态的资料与战绩列表读取。最多复用3个副号 SDK 实例，每个实例保留原间隔，`accounts/rate.py` 在 Redis DB0 用 `hok:camp:online:next` 将副号请求限制为跨进程、跨批次合计每秒最多 3 次。请求间隔向上取整为 334 毫秒，避免 333 毫秒的间隔在一秒内放行四次。此为应用上限，服务端仍可限流。发请求前在本地检查副号会话及 `same_account_as` 的结果，只有确认账号不同才允许使用副号。不会为每个玩家增加远程登录检查。

未绑定副号时走原主号。副号读取或限速失败后，`_OnlineBatch` 停止本批后续副号请求，保留成功的资料和在途成功结果。只补查失败与待查请求，沿用 `facade.wzry_get_official` 的主号实例，与常规业务共用每秒一次的间隔。QQ 命令在原会话附一条合并转发诊断，补查完整时图片不标记为部分失败。常规资料、战绩、回顾、榜单和观战不使用副号。

## 玩家状态与上次离线时间

QQ AI 的玩家状态查询通过 `hok_business` 中的 `player_status_process(realname)` 调用，业务实现位于 `features/game/online_status.py`，共用上述在线副号与补查机制，正常只读取一次个人资料。按配置的 `roleId` 在 `roleList` 中匹配角色，`gameOnline` 的 `0/1/2` 分别表示离线、在线和游戏中，其余值保持未知。`offlineTime` 仅接受有效的正整数 Unix 秒，输出原时间戳及北京时间；缺失或无效时返回未知。

这是上次游戏离线时间，不是上次登录时间；当前在线或游戏中时也可能保留旧离线记录，不能据此计算持续离线或多久未上线。宿主不返回完整资料或内部账号 ID，不联查战绩、不补造时间，也不启动后台采集。本地 Web 仍未接入 QQ 业务函数目录。离线验证见 `tests/test_player_status.py` 与 `tests/test_hok_function_calls.py`。

排行图片与每日战报也复用 `wzry_data` 已取得的同一份个人资料，将目标角色 `offlineTime` 投影为 `last_offline_timestamp`，不另发请求。“多久没打了”列保留距最近收录对局的时间，下方小字展示距上次离线的天时分秒，两者共用报表统计时刻。资料回退、失败、隐藏及无效时间不冒充本次结果，也不据上次离线记录断言当前离线。

## 对局走势与回顾接口

SDK 新增 `get_battle_winning_trend`、`get_battle_replay` 和 `get_battle_analysis`，分别返回本局胜率、经济/经验复盘资料，以及包含可用玩家位置、事件、双方经济的完整回顾。三者独立请求，返回完整业务数据，共用既有会话和限速，不自动联查或补齐采样。

前两项参数与 `get_battle_detail` 相同；完整回顾使用详情 `head.playerId`，不能改用角色 ID 或营地用户 ID。字段与时间单位以私有 SDK 的 [README](https://github.com/Raysance/hok-camp-client#对局走势与完整回顾) 和维护文档为准。SDK 负责协议，宿主接入时仍须经过共享客户端和原有授权，再处理保存及展示。

每日 `dump_today` 在战绩保存完成后提交当批符合条件的营地 5v5 对局，排除客户端来源、缺详情和重复对局。队列入库不请求回顾。只激活已完成入队的最新业务日。采集与普通战绩、Steam 和 AI 查询相互独立。

队列以 `game_seq` 整数去重，另存战绩链接中原始的 `Params.gameseq` 字符串为 `request_game_seq`。消费前校验两值一致，传给 SDK 时保留原字符串及前导零。使用已存详情的 `head.playerId` 和同局的两个服务器标识。旧队列不推测原始字符串，不补采或重试旧失败。

QQ 定时任务 `battle_analysis_archive` 在每个五分钟整点调用 `collect_next_analysis`，每次至多一局，不在启动时发请求。数据库专用连接持有会话 advisory lock，发请求前提交 `hok.battle_analysis_pacing` 中的下一时隙。错过多轮不连续补跑。返回 -30107 或 HTTP 429 时立即暂停该批，连续三次业务码 1 也暂停。连续次数及暂停状态跨重启保留，其他结果清零连续次数。仅更新业务日的批次可解除暂停。三次是本地保护设置，营地未明确每日配额。

报告原样保存到 `hok.battle_analyses.payload`，成功写入与删除队列任务同事务；已有报告不覆盖。空对象/数组标记 `empty`；`ok` 只表示非空，不保证位置或事件齐全。正常请求失败将队列任务标记 `failed`，仅存错误类型和代码，不自动重试。每次失败记录业务码及暂停状态，业务码 1 在触发暂停时才通过统一出口报告。数据库写入失败不宣称成功，保留待采任务与已提交时隙。这些表不向模型SQL开放；普通战绩、战局详情、Steam批次及Web查询均保持原流程。SQL定义独立幂等，位于 `storage/sql/battle_analysis.sql`。

归档包含业务日 `snapshot_date`、实际获取时间 `captured_at`、请求所用玩家/区服标识及完整 `payload`。这些标识和响应仅进入私有数据库，模型SQL账号未获新表权限。时间、坐标、阵营和未知字段均保留源值；不删空项、不去重事件、不压缩采样。数据库备份应包含新表。

| JSONB 字段 | 信息与用途 | 读取边界 |
| --- | --- | --- |
| `matchInfo`、`playBaseInfoArr` | 玩家、英雄、阵营及局内对象关联，支撑地图标记和事件归属 | 多种ID不可混用；昵称可能为空 |
| `reportData.playerPosInfo` | 每秒位置、复活位置与时间，支撑地图轨迹 | 坐标为游戏地图坐标，插值不是真实采样 |
| `playBaseInfoArr[].deathPosArr` | 死亡时间及位置 | 时间为秒 |
| `keyEventArr[].battle`、`battleDetail` | 团战区间、参战与击杀关系；团战伤害、承伤、治疗、控制和起止血量 | 事件时间可能为毫秒；统计值不是逐次结算记录 |
| `keyEventArr[].dtData`、`extendEventArr` | 龙塔、野怪等目标事件与参与者 | 不同数组可能共享目标详情，其他元数据仍须保留 |
| `camp1GoldArr/camp2GoldArr`、`ecoDistance` | 双方每30秒经济及差值 | 首点对应30秒，不提供每名玩家的经济时间线 |
| `camp1Gold/camp2Gold`、`winCamp` | 终局团队经济和胜方 | 阵营以服务端映射为准 |
| `reportData.skillUsedInfo/skillConfList` | 可用的技能事件与配置 | 玩家槽位存在不代表有技能记录，不能当完整技能日志 |
| `reportData.emeryInfo` | 兵线相关原始资料 | 字段未完整解析，保留原数组 |
| `equipEvent`、`highLightArr`、建议字段 | 可用的装备、高光和建议 | 空列表不补造内容 |
| `newGameReport`、`validNum` 等标志 | 判断服务端提供的报告形态 | 标志不能替代具体字段的完整性检查 |

## 营地好友列表与申请

`get_camp_friends(*, page=0)` 读取当前登录账号的一页好友列表，不接受其他用户 ID。返回完整 `data`，其中 `userList`、`roleList`、`userOffAccs` 分别保留营地用户、游戏角色、公众号条目，以及原始 `hasMore`、`nextPage` 和未知字段；不混合类别、不补字段。SDK 根据 APK 保留的 PHP 分支实现，`hasMore > 0` 时可显式请求当前 `page + 1`，调用者须限制总页数，不能把一页当作全部好友。每次仅发一次请求，沿用共享1秒间隔，不自动翻页、重试或回退其他端点。

列表接口已通过 APK 静态核对、205项SDK离线测试及36项宿主兼容测试。随后用户授权复用现有会话读取两页，第0页返回13条 `isCampFriend=1` 的用户，第1页为 `hasMore=0` 且省略列表的终止页；确认该账号当时可用，原始名单只保存在私有目录。这里只同步 SDK 能力和固定引用，不新增 Bot/Web 或 AI 查询入口。用法见 SDK [读取营地好友列表](https://github.com/Raysance/hok-camp-client#读取营地好友列表)。

SDK 公开 `add_camp_friend(friend_user_id, *, content='', remark='')`，向明确的营地用户发送一次好友申请。`content` 是申请留言，`remark` 是当前账号给对方的备注；目标必须使用营地用户 ID，不能以 QQ 号或游戏角色 ID 替代。接口复用 SDK 会话和限速，保留服务端全部返回字段，不将申请已发送视为已成为好友，超时或结果未知不自动重发。

本次仅更新 SDK 能力及固定引用，Bot/Web 和 AI 工具未新增加好友入口。后续宿主接入须沿用可信入口授权及共享客户端，由明确调用触发。协议通过 APK 静态核对及合成数据离线验证，并经用户明确授权复用既有会话确认申请成功和已是好友的返回；SDK 用户说明见其 [README](https://github.com/Raysance/hok-camp-client#添加营地好友)。

0.9.0 同时按用户要求将实例内营地 HTTP 最小起始间隔从5秒调至2秒，战绩列表、详情、翻页和好友申请都走同一入口。Bot和Web各进程复用一个业务实例，登录适配器及维护工具可创建独立实例；共享会话文件不共享请求锁和时间戳。QQ轮询、二维码冷却和自动观战心跳保留原有调度。2秒是客户端设置，未确认服务端每日好友申请上限。

## 验证与发布

先推送SDK，再更新宿主gitlink并运行DEVELOPMENT.md中的离线检查。部署安装video所需的PyAV；发布不追加真实营地请求或QQ测试消息。SDK已有一次授权的RTMP首帧实测，但不代表任意玩家、整场持续播放或精确直播延迟都已验证。

0.10.1 按用户要求将当前营地 HTTP 最小起始间隔进一步调整为1秒，继续保留实例内串行；QQ轮询、二维码与自动观战心跳调度不变。SDK离线时钟测试覆盖等待不足1秒与已达到1秒的行为。

### 已保存对局回顾的精简实现（AI入口暂停）

`read_battle_analysis(game_seq)` 的AI入口已暂停，注册、目录和worker RPC均已撤下。保留的离线实现仅从已归档JSONB生成精简报告，保留逐波团战参与者、击杀、时间、伤害/承伤/排除自身治疗/加权控制占比、大招记录、塔及龙/buff事件、经济差。位置和庞杂的原始载荷不返回模型。未采集、已采集但空返回分别说明；不调用SDK、不加入队列、不重采或补全历史漏采。后台定时归档独立运行。

事件玩家引用包含阵营、英雄与序号，限定在当前局解释；`game_started_at` 是归档结束秒值减有效时长得到的开局时间，时长未知时为null。`record_counts` 和玩家的记录片段数由程序计算；大招有记录片段数不等于释放次数。`unavailable_shares` 为每波每阵营不能计算的占比提供原因：`zero_recorded_total` 为源统计合计0，`missing_measurements` 为源值缺失或无效，其余可计算指标不列入。源合计0并不证明实际没有治疗/控制，不能改称字段缺失；目标事件参与者名单不代表完整攻防过程。
