# HOK_QQBot Web 模块规范

本文件只适用于统一仓库的 `src/glorybond/apps/web/`，继承根 `AGENTS.md`。此目录不是独立项目或独立Git仓库；依赖、密钥、非密钥配置、忽略规则和部署工作流全部由根目录统一管理。

## 项目总结构

- `app.py`：FastAPI 主应用入口，集中定义页面路由、管理后台路由、Redis 连接、模板渲染和队列写入逻辑。
- `chat_trace.py`：公开聊天运行记录的 token/载荷校验及 Jinja 渲染；`app.py` 的 `/chat-trace` 路由仅委托该模块，Redis 读取仍由入口注入。
- `admin_chat_traces.py`：从共享 DB0 `hok:chat:traces` 有界摘要索引读取管理员运行列表，按群号、状态、摘要/QQ/运行ID筛选并分页，不批量读取完整模型 payload；索引上限来自 NBot 的 DynamicVariables.ChatTraceMaxRecords（默认1000条），过期摘要不展示。
- `database.py`：PostgreSQL 数据访问入口；只负责连接、健康检查与结构化战局 payload 查询。
- `request_analytics.py`：公开业务请求统计、敏感参数清理、IP 脱敏、异步地域解析缓存与后台聚合逻辑；只纳入人类可见业务入口，禁止统计静态资源、`/battle-data`、健康检查或管理后台自身请求。
- `health_diagnostics.py`：管理员手动深度诊断的固定命令执行与安全 JSON 解析；只允许调用 NBot 的 `tools/debugger/experiments/chat_runtime_diagnostic/main.py`，不接受来自请求的命令、模型或地址参数，不回传子进程 stderr；同时核对 systemd 当前 NBot 进程的工作目录、重启时间和 chat 凭据指纹是否与诊断进程一致，指纹不写入响应。
- `utils.py`：业务辅助函数，保留营地查询调用签名并委托 `src/glorybond/integrations/camp.py`，另负责文件读写与战绩存在性检查；不实现营地 HTTP、headers 或加解密。
- `runtime_config.py`：Web 运行目录与 NBot 共享配置的唯一解析入口；默认从 src/glorybond/apps/web 定位统一项目根，支持显式环境变量覆盖，只加载项目根目录 `.env` 与 `config.yaml`，并将其他服务凭据注入运行时视图；营地凭据只由SDK读取私有会话文件。不再扫描兄弟仓库或旧NBot/Web目录；其他模块不得自建配置加载逻辑。
- `templates/AdminPages/UserEdit.html` 统一编辑每个王者角色和五项开关。接口验证 AdminKey，写入检查同源请求标记和文件版本。ID 以字符串收发，`runtime_config.py` 对原始 YAML 加锁校验并原子替换，禁止将注入凭据后的配置落盘。
- `templates/`：Jinja2 HTML 模板根目录。
- `templates/CommonPages/`：普通用户侧页面模板，包括全部战绩、单人战绩、周期战绩、战斗详情、查询页、B 站订阅视频详情页等。
- `templates/CommonPages/BenefitVisualizer/`：受益受害贝叶斯收缩可视化单页面资源目录。
- `templates/AdminPages/`：管理后台页面，包括登录、仪表盘、访问地域与请求分析、直接跳转、用户信息编辑、聊天记忆查看。
- `templates/ErrorPages/`：错误页面模板，包括非法访问和链接过期。
- `templates/footer_github.html`：可复用页脚模板。
- `default_json_templates/`：默认 JSON 模板文件，主要用于本地或历史兜底数据参考。
- `tools/`：项目辅助脚本；营地加解密已归入私有 SDK，不保留 endecoder 副本。
- `tools/import_request_analytics.py`：从 Nginx combined access log 幂等回填最近公开业务请求到 Redis 访问分析库；沿用在线采集白名单、凭据清理与地域缓存规则。
- `__main__.py`：统一项目根目录执行 `python -m glorybond.apps.web` 的启动入口；模块导入使用 `web.*`。

## 部署运行方式

- 年报首页首次进入展示单屏导览，`guide.js` 以实际按钮位置为准。导览不拦截带选中页的链接、提问和截图。`annual.py` 的 `POST /2026-report/share` 校验同源、角色、版本和活动状态，只接收 `PageSelection`。`rendering/annual_share.py` 在离线、启用沙箱的 Chromium 中读取已校验的模板和媒体，生成稳定帧。图像在 Redis 最多存 60 秒，只向配置群的原队列提交一次性引用。使用模拟发送测试，勿向真实群投递样例。
- `annual.py` 共用 `annual_reports.WEB_PATH` 前缀。`/2026-report/` 接收公开 `?key=…` 或受邀链接片段，年报下的 `content`、`assets`、`ask`、`share`、`battle` 和 `player` 均从该目录解析。旧二维码 `/2026-report?key=…` 仅重定向。构建器的 `frame-src` 保留目录末尾的斜杠，允许小窗在战局和玩家列表间切换。短链接只匹配当前 player key 和清单中显式公开的 `publicKey`，不得按昵称、别名、数字 ID 猜测。年报专用授权只从私有清单读取，页面和问答复用同一角色校验，不接受请求中的授权字段。分享版的提问使用同源请求，每次加载生成新的会话随机数。中性入口位于 `templates/CommonPages/AnnualReport/entry.html`。私有页面、素材和查询投影只读写 `RUNTIME.data_dir/annual/2026`，不得放进公开产物目录。个人页面和回答禁缓存、禁索引，媒体按内容摘要私有缓存。旧邀请的令牌经 Authorization 提交，不能加入访问统计、URL 查询串或日志。活动问答只查本人 5v5 范围，不接入聊天工具、记忆或消息出口。「问 AI」使用简洁的流式对话框，保留输入框，仅临时失败显示「重试」。`matches.js` 对场次汇总始终先开筛选列表，单局才进入详情。`team.js` 转盘头像与箭头只切换队友，昵称居中，名单入口在统计下方。回答中可唯一匹配的场次与筛选列表对应，不按推测的队伍人数补赛制。`/2026-report/battle` 只按明确公开的角色和已发布战局的开局分钟打开小窗，服务端取已校验页面中的时长。`database.battle_at` 用结束时间索引及完整账号、角色匹配唯一参赛记录，客户端提供的场次必须与匹配结果一致，切换视角须再核对唯一参赛身份。战局和玩家列表通过同一页面地址的 `data=1` 获取数据。原 `BattleDetail.html` 复用 `/battle-data` 的读取函数，首层返回由父窗核对来源后关闭。`/2026-report/player` 复用 `SingleBattleList.html` 与已归档数据。名单中另有公开年报的参赛人可看自己的全年记录，其余只列原角色年报中的共同对局。列表返回位置由原历史记录恢复。小窗的同源 POST 重新校验年报和对局，`battle_actions.py` 复用普通网页的收藏和 QQ 队列，分享与分析只允许群内交付、只读归档，无通用 Web 密钥，不允许触发营地补查。`gestures.js` 锁定主方向，横滑、拖动地图和惯性滚动不得触发翻页，拖过底栏后屏蔽同一次手势产生的按钮点击。首尾不循环。发布先验证 Nginx 白名单的 `2026-report` 和 Web。QQ 领取已开放，`qq-ready` 只对已校验的清单生效。`qq-paused` 可单独暂停发链接，不改变已授权的网页访问。构建器按常玩分路嵌入开场，三路另备交战循环，游走到发育路后经中路和野区循环支援。`quiz.js` 从每份快照生成可判定的问题，封面「竞猜模式」显示实际题数，「浏览模式」保留完整数据。作答只记首次，答题模式不能跳过问题查看后续章节。时段、同队记录、日历不出题。胜率和对手平均底蕴各要求每名候选队友至少 10 局对应记录，至少 3 位候选，极值并列不出该题。本命英雄前先猜常用前三的场均评分，显示精度并列不出题。默契搭档按评分名次分别比较被带飞和被吃分次数。末题反馈内联展示逐题答案、对错和正确率。目录只留回看入口，返回时保持原章选项。尾页和导出图不列答题成绩。`sound.js` 仅在已开声且进入尾页后加载该角色最常用英雄的原声，与字幕共用转场时钟。每次进入只播放一次，期间压低音乐，静音、离开或切后台即停。`print.js` 只在导出时绘制无文字二维码。切到尾页时，导出海报须等常用英雄和高光局原画就绪。改动取景或视频后运行 `node --test tests/web/test_annual_media.cjs`。操作见[年度战报](../../../../docs/web/annual.md)。

- 部署服务器上的 FastAPI 进程由 `hok-web.service` 统一管理，禁止在发布流程中再使用 `nohup` 或按端口手工结束进程。
- 根GitHub Actions在 `/srv/modules/hok/apps/HOK_QQBot` 同步一次代码，并重启Bot和Web。两项服务共享根 `.venv`、`.env` 与 `config.yaml`，Web启动为 `.venv/bin/python -m glorybond.apps.web`，不再直接运行独立目录的 `app.py`。
- Aliyun代码位于 `/srv/modules/hok/apps/HOK_QQBot/src/glorybond/apps/web`；`hok-web.service` 的WorkingDirectory为统一项目根，归属 `hok.target`。共享公开产物仍在 `/srv/modules/hok/data/file_transfer`，Nginx路由与端口保持原值。
- 个人网站、Clash、Nginx、Redis、PostgreSQL及CI runner保持现有独立职责，不移入本Web模块。服务维护与恢复见[服务器维护说明](../../../../deployment/server_modules/README.md)。
- 公开 `file_transfer` 使用 Nginx 可读取的共享组，目录设置 setgid，使 Bot/Web 在 `UMask=0027` 下生成的 JSON、图片和子目录继承读取组。根部署流程调用 `deployment/scripts/public_artifact_permissions.py` 校验并修复现有产物；保留安装器已配置且 Nginx 可读的公开组，跳过目录内软链接，私有文件权限独立维护。

## 数据路径约定

- 临时组合查询结果继续以浏览器可访问路径 `file_transfer/temp_files/<filename>.json` 传给模板。
- 单局战绩详情以 PostgreSQL 的 `hok.battle_details` 为主数据源，通过 `/battle-data/{game_seq}` 返回；仅在数据库未命中时读取 QQBot 数据库写入失败所产生的应急 JSON。客户端独有对局由 NBot 转换为同一营地详情结构，使用稳定负 int64 ID；/battle-data 与 /jump-battle 验证有符号 int64，负 ID 仅读本地详情，缺失返回404，不回退营地 API。utils.fetch_battle 对未知营地身份 null 做字符串比较，不拿客户端 UID 当营地角色。
- 运行路径统一由 `runtime_config.py` 解析。`BOT_PATH` 指向统一项目根，`WEB_PATH` 默认为根目录下的 `src/glorybond/apps/web/`，`HOK_NAPCAT_ROOT` 指向 NapCat 安装目录，`HOK_ENV_FILE` / `HOK_CONFIG_FILE` 可选覆盖 NBot 根目录 `.env` / `config.yaml`，`HOK_DATA_DIR` 指向应急数据目录，`HOK_FILE_TRANSFER_DIR` 指向 NBot 与 Web 共享的公开产物目录。Web 不得再读取 `variables_static.json`、`redis.json`、`.env.local` 或其他独立配置。
- 除 PostgreSQL 单局战绩的 `/battle-data/{game_seq}` 适配外，不要为同一份 JSON 数据额外新增 API 代理接口，除非用户明确要求。
- 不要为历史目录、调试目录或示例数据做冗余 fallback。
- `key` 表示 `temp_files` 下对应 JSON 文件名；如未带 `.json`，可在后端补齐 `.json`。
- 对 `key` 做路径穿越防护，只允许纯文件名，不允许目录分隔符、空文件名、`.` 或 `..`。

## 路由与模板风格

- 新增普通页面时优先遵循现有模式：`@app.get(...)` -> `templates.TemplateResponse(...)` -> 向模板传入 `request` 和必要数据路径。
- B 站订阅视频跳转页使用 `/bili-video?key=...`，后端直接从 Redis 读取临时视频 payload 后按 User-Agent 302 分流；电脑端跳转到 B 站官网视频页，移动端跳转到应用宝中转页；不要渲染中间内容页，不要新增额外 JSON 代理接口。应用宝中转页的 `android_schema` 传入 B 站移动端当前唤端实现对应的 `bilibili://video/{aid}?page=0`，缺少 `aid` 时降级到移动端 HTTPS 视频页。
- 页面数据路径尽量在后端计算后传入模板，不要让前端拼接业务路径或 Redis key。
- 管理后台路由保持在 `/admin/...` 命名空间下，并继续使用 `AdminKey` Cookie 和 `SECRET_KEY` 校验。
- 公开 `/health` 只执行不产生外部模型费用的快速服务检查；`/admin/funcs/health-check` 由管理员手动触发 DeepSeek 普通请求及工具续传深度诊断。深度诊断不得接入 Web/NBot 启动、systemd 重启、GitHub Actions 或公开匿名接口，并禁止并发重复执行。
- HOK_QQBot 与 Web 的全部 Redis 数据统一使用 `REDIS_DB`（DB0）和 `hok:` 根命名空间；Web 只创建一个 Redis 客户端。访问分析使用 `hok:web:analytics:*`，查询参数中的 key、AdminKey、token 等凭据禁止写入统计，后台只返回脱敏 IP。地域查询必须异步执行并按 IP 缓存，不得阻塞普通页面响应。
- NBot 与 Web 共享的网页临时载荷保存为 `hok:web:artifact:<token>`，URL 仍只暴露 token；收藏集合为 `hok:battle:liked_ids`；网页分享与底蕴分析队列分别为 `hok:queue:battle:share`、`hok:queue:battle:analyze`。Web 是两条业务队列的生产者，NBot 是消费者，修改名称或载荷结构时必须同步修改Bot/Web模块及根目录的DB0收敛迁移脚本。
- 临时链接有效期统一由根config.yaml的Redis.REDIS_TEXT_EXPIRE_SECONDS提供，当前为86400秒（1天），读取不续期。普通载荷、聊天运行记录及其摘要索引使用同一有效期，不再读取DynamicVariables.ChatTraceExpireSeconds；/benefit的文件直连沿用现有URL，按对应temp_files JSON的mtime校验相同时限，缺失或到期返回410。该入口校验不改变底层文件清理周期、业务数据与私有JSONL保留策略。
- 错误场景优先复用 `templates/ErrorPages/illegal.html` 或 `templates/ErrorPages/expired.html`。
- 不要新增无必要的全局路由、兼容旧路由、调试接口或临时 fallback。

## Chat 运行记录页

- `/chat-trace?key=<16位hex>` 从 `hok:web:artifact:<token>` 读取 NBot 发布的 `kind=chat_trace, version=1` 载荷；已有 48 位 hex 链接兼容读取至自然过期。非法 token 在读取 Redis 前拒绝，缺失/过期/错误类型返回 410，Redis 暂不可用返回 503。
- 管理控制台“AI 运行记录”入口为 `/admin/funcs/chat-traces`，详情为 `/admin/funcs/chat-traces/{key}`，两者必须先验证 AdminKey Cookie，再读取 Redis，返回 no-store/no-referrer/noindex。列表由 Jinja 直接渲染，每页25条，筛选沿用 GET 参数，不新增 JSON 代理；详情复用原轨迹模板并提供返回列表入口。公开 `/chat-trace` 持有效key即可匿名查看，不读取AdminKey鉴权，也不因旧visibility=admin字段跳转登录；新NBot记录标记visibility=public，既有16/48位链接按统一1天政策收敛有效期。渲染器的admin_view仅控制已鉴权管理详情页的返回列表入口，不作为公开页面的权限开关。QQ详细回复转发末条附本轮轨迹链接；运行索引包含结束的正常/失败/取消/后台提醒，完整私有JSONL不迁移或删除。
- `templates/CommonPages/ChatTrace/` 在宽屏并列显示左侧对话和右侧 DeepSeek Harness 轨迹查看器，1050px 及以下使用对话/轨迹切换。右侧保留输入/模型/工具三条时间带、轮次步骤和概述/参数/结果/Schema/计时详情，以及搜索、折叠、耗时/摘要开关、JSON 导出和原图预览。`conversation.css/js` 单独维护参考 DeepSeek Harness 的深色对话、用户气泡、助手正文、折叠执行过程、真实思考、token 明细和双版本回复；对话样式限定在 `#chat-view`，不得改动轨迹内部样式。回复从持久化 `output.message` 事件读取，按事件 ID 去重并保留阶段性发送，旧记录回退到 question/answer；角色名和详细/群聊版本仅展示实际保存的字段。用量以各轮 API usage 为准，未采集不能显示成零，缓存不重复计入合计。左侧执行步骤只导航到原轨迹详情，不另造工具结果。`conversation_icons.js` 集中维护 20×20、1.5px 描边的内联 SVG 和工具名分类映射；新增工具时同步核对映射，未知名称使用通用工具图标。SVG 几何固定，使用 createElementNS 构建，不接受载荷中的路径或属性；图标作为装饰并保留可读标签、原工具名和真实状态。页面品牌使用 GloryBond，底部通过 `footer_github.html` 复用仓库徽标；紧凑深色页脚样式限定在 `.record-footer`。CSS/JS 使用 Jinja include，禁止增加全局静态路由或重复 JSON 代理接口。
- 页面展示每轮实际发送给业务模型和模型返回的完整 JSON payload，包含消息、系统提示、工具定义、工具结果及模型 API 返回字段；并按 DeepSeek Harness 的模型可见事件方式，在每一轮模型步骤前独立列出 `System Prompt`、`Context Injection` 和全部 `Tool Definitions`。优先从实际 provider request payload 提取，缺失时才读取 NBot 调用适配器前保存的 `context_injection` 快照；上下文步骤不得只显示空统计。所有工具参数和 observation 同样完整展示。每轮参数/结果面板不截断正文，左侧仅作摘要；支持结束原因、token 用量、空正文补试、失败阶段和异常链。凭据由 NBot 发布前脱敏，不采集 HTTP headers；删除旧 2 MiB 载荷限制。旧记录没有采集 payload 时明确标注，禁止伪造补全。
- 分享页使用不可猜测的随机链接和 Redis TTL，响应 `no-store`、`no-referrer`、`noindex`；无第三方脚本。载荷嵌入必须使用 `tojson`，前端对不可信文本使用 `textContent`，禁止拼接 `innerHTML`。图片只允许 `/file_transfer/chat_plot_<uuid>.png`。
- 访问分析纳入 `/chat-trace`，沿用 key 脱敏，不记录问题、答案和工具正文。
- Aliyun `/srv/modules/hok/nginx/site.conf` 的 FastAPI 路由白名单必须包含 `chat-trace`；修改前备份，`nginx -t` 通过后 reload。先发布 Web 路由与反向代理，再发布 NBot 链接生产端。
- 本功能用户说明维护在 `docs/web/chat.md`，并从根 `README.md` 链接；不向仓库外新建文档。

运行记录的数据库工具图标包含独立底蕴查询 `analyze_power_database`；查询与字段解释由共享 agent 的 `power_data` 目录管理，Web 不另建数据接口。

## Git 提交规范

- 所有代码修改和提交都必须直接在 `main` 分支上完成。
- Commit message 必须使用英文。

## 编码与维护规范

- 保持变更最小化，优先修正根因，不做无关重构。
- 项目现有代码大量使用单文件 HTML/CSS/JS；修改模板时保持当前风格，不引入构建工具。
- 不要因为浏览器资源 404 就在 `app.py` 中补全局资源路由；应修正模板资源引用或使用 Jinja include。
- 发生用户可见页面、功能入口或公开使用方式变更时，必须同步更新上级 `README.md`；路由、模板、配置、部署方式、目录职责等实现细节只记录在 `AGENTS.md` 或开发文档中。
- 忽略规则只维护在根 `.gitignore`，不再创建Web独立忽略文件、依赖清单或部署工作流。
- 不要提交 `__pycache__/`、临时 JSON、运行时生成文件或本地环境文件。
- 如需读取中文模板内容，注意 PowerShell 默认编码可能显示乱码；优先用 Python 按 UTF-8 读取或只做结构性检查。

## 校验命令

- Python 语法校验：`local_debugger/.venv/bin/python -m unittest discover -s tests/web`
- 前端脚本语法校验：`node --check src/glorybond/apps/web/templates/CommonPages/BenefitVisualizer/app.js`
- 搜索旧接口残留：`rg -n 'wzry_benefit_debug|sample\.json|/app\.js|/styles\.css|StaticFiles|benefitvisualizer' src/glorybond/apps/web/app.py src/glorybond/apps/web/templates/CommonPages/BenefitVisualizer`

## 管理员账号登录态

- 管理控制台入口 `/admin/funcs/account-sessions`，模板 `AdminPages/AccountSessions.html`；只经 AdminKey Cookie 鉴权，页面和 API 统一 no-store/no-referrer/noindex。GET `/state` 只读缓存，不自动调用外部服务。POST `/action` 限定 camp/camp_online/official/napcat 和 check/start/poll/select_role，校验独立 HMAC CSRF header，拒绝 cross-site 请求，select_role 只接受 camp 或 camp_online 的有效 challenge_id 和整数 role_choice，角色身份始终由服务端保存的真实角色列表提供；不接收路径、命令、凭据或任意 API 参数。
- `account_sessions.py` 按 `runtime_config.RUNTIME` 固定路径启动 NBot `glorybond.accounts.worker`，复用 NBot venv；不导入 NoneBot、不启动第二个机器人。固定 stdin/stdout JSON RPC 串行执行，取消/超时关闭进程，不重放授权交换；stderr 丢弃，不把原始异常、二维码 URL、token 或 session 返回前端。Web shutdown 回收子进程。
- 浏览器只在显式生成二维码后按6秒间隔轮询，隐藏页面暂停，过期或退出销毁图片；全部文本用 textContent。真实二维码只经受保护接口提供 data URI，不落公开目录。服务端 DB0 限速/租约独立于页面，刷新页面不会绕过。
- 营地主号和在线副号分别由 SDK 在 `HOK_DATA_DIR/account_sessions/` 下的 `camp-session.json`、`camp-online-session.json` 管理。在线副号卡片从 `accounts/rate.py` 的 `CAMP_ONLINE_QPS` 读取每秒请求上限。两个入口独立维护二维码、缓存和租约，发布前在同一文件锁内通过 SDK 比较账号并拒绝重复绑定，适配层只传路径、租约和不含凭据的版本标识；官方会话仍由独立登录适配层保存至 `.env`；管理员允许切换不同账号，营地多角色选择只展示标签与局部索引，不披露登录材料。NapCat 使用自身会话并在成功后同步 QQ 身份/重启账号，在线时支持同步当前账号，WebUI token 只存在 `.env`。营地查询前由SDK的 `reload_session()` 加载新登录态；Web配置不读取营地token或完整会话。用户说明见 `docs/accounts.md`，并从根README链接。
- `PlayerClient.enabled=false` 时，登录适配层阻止官方客户端检查、扫码及轮询并显示停用，关闭已有授权挑战；营地和 NapCat 的授权流程继续使用，不清理已保存的官方凭据。

## 客户端战绩展示

- templates/CommonPages/battle_helpers.js 经 Jinja include 在各战绩列表和详情页使用；parseBattlePayload 只将 JSON 中不安全的整数字面量转换成精确字符串，保留引号内文字，兼容旧数字 ID 和新字符串 ID，不新增数据代理路由。
- 玩家资料用 battleProfileRole 按字符串化后的 targetRoleId/roleId 匹配，兼容数字与字符串 ID；只有未指定目标且角色唯一时才采用该角色，不回退到其他已绑定角色。
- 客户端对局沿用 /jump-battle → /battle-data 的现有点击链路；总览对负 ID 不要求营地 relay/server 参数。评分缺失显示—，不以0参与页面均分；详情展示未知 KDA/比例为—。未绑定其他玩家的营地身份保持未知，不猜造营地个人页参数。
- 网页分享不按模式名称过滤；负 int64 对局须已保存本地详情才可进入既有分享队列。BattleDetail 的装备读取 finalEquips，共鸣四槽读取 selectedSkills（名称、描述、显式来源英雄），不从技能 ID 推算英雄；富文本描述只作为去标签后的悬浮提示，所有新增文字/属性经 battleText 转义。评分优先采用已验证的 gradeDisplay。

## 战绩列表性能

- AI战绩列表与 `#查询` 共用 `/query` 和现有数组载荷；可选Description/Notice仅作转义后的说明，保留玻璃材质、分页和详情入口。每条记录自带roleId时，详情/分享/分析必须使用该条视角，不能借第一条的角色。缺失胜负不进入胜率分母，缺失KDA/评分显示未知；多人视角和结果截断在列表说明中明示。
- 个人页及从战局跳转的选手页遇到隐藏战绩时，只向页面提供选中角色的昵称、头像、段位称号、游戏等级和区服。资料有效但战局请求失败时单独提示战绩暂不可用。全隐藏周期沿用资料卡，混合周期排除隐藏日。

- /all、/person、/period、/query 沿用既有 key 解析，通过同一路径的 data=true 返回紧凑列表 JSON；battle_list_data.py 按文件 mtime/大小缓存最多8份投影，剔除 clientMatch/clientPlayer，原始协议只用于 NBot 私有归档与详情转换。页面仍使用已有链接，不新增反向代理路由。
- 单人、周期和历史查询页通过 battle_list_pager.js 首批渲染20局，距视口底部480px时在空闲时段每批追加10局（最长等待120ms）；手动加载立即执行且取消待执行任务。地图/日期筛选时销毁旧观察器和排队任务，从20局重新展示，统计按全部筛选结果计算。无 IntersectionObserver 时滚动/尺寸监听按帧合并，无空闲调度时使用定时器；追加后重新观察末尾，避免短批次停止加载。列表图片继续延迟加载，详情按点击读取。
- `battle_list_history.js` 用 `history.replaceState` 保存离开时的卡片位置和控件状态，不写链接、密钥或战绩载荷。`battle_list_pager.js` 按 `gameSeq` 和该行 `roleId` 区分视角，重建时恢复已加载行数，正常筛选仍从20局开始。浏览器往返缓存命中时通过 `pageshow` 复用原卡片，手动滚动取消对齐。总览同步恢复排序、玩家筛选和战绩浮窗。
- `glass_motion.js` 经 Jinja include 统一总览、个人、周期和查询页的顶部留白；ResizeObserver、resize 与显式更新合并到一帧，尺寸不变不写样式。CSS 变量限定内容容器，布局只更新到终点，再用240/250ms的 transform 恢复原位移与 ease；连续点击从当前可见位置接续。固定工具栏必须在 `.container` 外，不能被 transform 改变固定定位参照；初次布局、视口宽度变化和减少动态效果偏好不播放位移，离页取消、恢复重测，不永久设置 will-change。
- `ios_glass_theme.css` 的离屏高度使用 `auto <估值>` 保留已测量尺寸；保留现有材质、模糊半径、阴影及响应式策略。隐藏跳转遮罩延迟 visibility 到淡出结束并暂停 spinner，隐藏提示框暂停图标动画。总览卡片与筛选列表一次性提交 HTML，事件立即绑定，禁止循环 `innerHTML +=` 重建先前节点。参考、验证结果与边界见[Web 性能维护](../../../../docs/web/performance.md)。
