# Local Agent Studio

可直接运行的本地聊天 UI，统一使用 Python 3.13。`glorybond.agent` 仅作为 `agent_runtime` 的外部适配层，QQ 通过 `glorybond.apps.qq.agent` 复用同一内核、工具与角色服务，以 QQ 输入和输出适配器接入。

## 模型配置与切换

当前本地与生产使用 `ModelProfiles.active: original`，暂停 OpenAI 官方 API。QQ 聊天、回复整理、角色生成和业务文案使用 DeepSeek 官方 `deepseek-flash`，保留百炼 `kimi-k3` 备用；本地文字聊天使用 ZenMux 的 `deepseek/deepseek-v4.1-flash`。识图恢复豆包 Seed 2.1 Pro，文档及音视频恢复 DeepSeek，生图恢复第三方 APIMart 的 `gpt-image-2`。停用的是 OpenAI 官方供应，第三方生图继续保留。配置回切时仅更新 active，检查 `.env`、进程及服务配置没有 `HOK_MODEL_PROFILE=openai` 覆盖，私有配置单独经 SSH 同步后通过现有部署工作流重启。

私有 `config.yaml` 保留原来的顶层模型配置。`ModelProfiles.active: original` 使用原配置，`active: openai` 应用 `ModelProfiles.profiles.openai` 的模型覆盖；也可用 `HOK_MODEL_PROFILE` 指定。切换后重启 Bot/Web 和正在运行的本地控制台，不迁移或清空聊天、登录态及业务数据。私有 `.env` 新增 `HOK_OPENAI_API_KEY`，其他密钥原样保留。切回只需改 active，无需重新填写旧模型与密钥。

OpenAI profile 的 ChatAPI、VisionAPI、DocumentAPI、MediaAPI 与 LocalAgent.llm 均配置 `base_url: https://api.openai.com/v1`、`api_key_env: HOK_OPENAI_API_KEY`、`protocol: openai_responses`、`reasoning_effort: medium`；ChatAPI、LocalAgent.llm 与文档聊天用的 DocumentAPI 的 `model` 为 `gpt-6.2-sol`，VisionAPI 与 MediaAPI 保留 `gpt-6.1-sol`。ASRAPI 使用同一账号的 `gpt-transcribe / protocol: openai`；ImageGenerationAPI 使用 `gpt-image-2.6-flare / protocol: openai`，默认 medium 画质、PNG，保留参考图参数及原产物交付方式。各服务显式配置 proxy_url，本地可直连，生产使用现有 Clash。本地 profile 明确覆盖的视觉、文档、媒体和ASR使用本地服务设置，不继承服务器回环代理；original 延续原先的 worker 继承方式。profile 按完整服务替换，OpenAI 不继承原百炼备用；未配置 profile 的旧部署行为不变。示例结构：

```yaml
ModelProfiles:
  active: original # 当前使用顶层原配置；改为 openai 并重启可启用下方覆盖
  profiles:
    openai:
      ChatAPI:
        base_url: https://api.openai.com/v1
        api_key_env: HOK_OPENAI_API_KEY
        model: gpt-6.2-sol
        protocol: openai_responses
        reasoning_effort: medium
        proxy_url: ''
      # VisionAPI、DocumentAPI、MediaAPI、ASRAPI、ImageGenerationAPI
      # 及 LocalAgent.llm 按上文分别配置，密钥只写变量名。
```

`openai_responses.py` 把现有消息及 function tools 映射到 Responses，`store=false`，本地回传完整输出项、加密推理与 phase，不依赖服务器会话。每轮最多两个工具与总预算沿用内核；流中断不执行部分调用。识图继续作为普通工具，读取后只向主上下文提供文字。文件通过同账号 Files 上传，使用原生 input_file；旧供应商的历史引用不能跨供应商使用，切换后需要重新附上。ASR和内容分析缓存包含供应商身份，切回可复用原转写；缓存命中不重复计算用量。search/fetch 仍为独立 DeepSeek 工具，主提示词不添加供应商或某类工具的优先级。

运行记录保留 OpenAI 原生 usage，并统一展示输入、输出、缓存及推理 token；缓存与推理明细不重复相加。6.1 Sol、GPT-Transcribe、Flare 的估算以美元记录，原供应商人民币另计；价格快照见 `run_costs.py`，估价不等于账单。6.2 Sol 尚无本项目价格快照，用量照常记录，费用显示未知。已实测两工具续轮、识图、文件上传读取、分段转写、缓存、生图及参考图编辑；自动回归也覆盖切回原配置。协议与价格见 [Responses](https://developers.openai.com/api/docs/guides/reasoning)、[文件输入](https://developers.openai.com/api/docs/guides/file-inputs)、[转写](https://developers.openai.com/api/docs/guides/speech-to-text)、[生图](https://developers.openai.com/api/docs/guides/image-generation)。以下原供应商配置说明适用于 original。

## 启动

在仓库根目录执行：

```bash
local_debugger/.venv/bin/python -m glorybond.apps.console
```

然后打开 http://127.0.0.1:8765/ 。首次缺少环境时，先执行 `python3 tools/debugger/setup_env.py`。端口可用 `--port` 覆盖，其他非密钥设置在根 `config.yaml` 的 `LocalAgent`。

本地 Web 的“＋ 附件”支持图片及文档。文档在点击发送时上传到 QQ 渠道配置的官方 DeepSeek 账号。PDF、Word、PPT 使用图文解析，文本与表格使用 user_data。每轮最多 4 份，每份 16 MiB，引用有效期 24 小时。带有效文件引用的轮次（含图片、追问和工具续轮）通过同一官方账号的 deepseek-flash 请求，避免将账号专属文件 ID 发给其他端点。

本地 Web 的文字模型使用 `https://zenmux.ai/api/v1` 的 `deepseek/deepseek-v4.1-flash`，`LocalAgent.llm.api_key_env` 引用现有 `.env` 的 `LLM_API_KEY`。远程 QQ 的文字模型使用 DeepSeek 官方 `https://api.deepseek.com` 的 `deepseek-flash`，`ChatAPI.api_key_env` 引用同一 `.env` 的 `HOK_DEEPSEEK_API_KEY`。识图独立使用共享 `VisionAPI`，不随本地文字端点覆盖而替换密钥。进程环境可覆盖文件值，`HOK_ENV_FILE` 可覆盖密钥文件路径。纯文字 ReAct、回复整理、联网角色生成及远程业务单轮文案沿用对应渠道的文字模型，SSH 工具与远程 Redis/PostgreSQL 继续使用原连接。未提供配置的密钥时拒绝启动，不回退发送其他供应商旧密钥。删除 `LocalAgent.llm` 并重启即可继承服务器文字模型配置；切回其他供应商需同步修改端点、模型和密钥变量。

QQ 的 `ChatAPI.fallback` 支持 DeepSeek 故障时切至百炼 `kimi-k3`，凭据仅通过 worker private 设置传递，并参与日志脱敏。本地 `LocalAgent.llm` 独立覆盖时继续使用本地模型配置；移除覆盖后继承服务器的主备模型和超时设置。

首次克隆先运行 `git submodule update --init --recursive`。需要已配置并能免交互连接的 `ssh Aliyun`。启动时通过 SSH 读取运行中的服务器配置和 API 源码，不上传项目、不部署 HTTP 服务、不修改数据库 schema。模型在本地调用已配置的 ZenMux；查询、记忆、搜索、图片及 Python 执行通过外部 SSH 适配器调用。

当前本地 `LocalAgent.llm.proxy_url` 与远程 `ChatAPI.proxy_url` 均为空，模型直连。模型客户端只采用对应渠道的显式代理，禁用环境代理继承。本地端点覆盖不继承远程的 loopback 代理地址。

## 豆包识图接入

1. 登录[火山方舟](https://ark.volcengine.com/region:cn-beijing/apikey)，在 API Key 管理中创建并保存 Key。已有方舟 Key 可继续使用。
2. 在控制台的模型开通入口开通 **Seed 2.1 Pro**，模型 ID 为 `doubao-seed-2-1-pro-260628`；确认该 Key 所属项目有权调用。Key 创建与模型开通是独立步骤，返回 `ModelNotOpen` 时先检查开通状态。官方步骤见[快速入门](https://docs.volcengine.com/docs/ark/quick-start-beginner?lang=zh)，可用 ID 见[模型列表](https://docs.volcengine.com/docs/ark/model-list?lang=zh)。
3. 将 Key 写入现有 `.env` 的 `HOK_ARK_API_KEY`，在现有 `config.yaml` 配置以下非密钥设置。需要单独管理识图 Key 时，可改用自己的 `api_key_env` 变量名。

```yaml
VisionAPI:
  base_url: https://ark.cn-beijing.volces.com/api/v3
  api_key_env: HOK_ARK_API_KEY
  model: doubao-seed-2-1-pro-260628
  protocol: ark
  proxy_url: ''
  first_token_timeout_seconds: 45
  timeout_seconds: 120
```

QQ 的 worker 读取该配置，仅将 Key 放入 private 设置，QQ 和本地 Web 各自调用该视觉端点；公开模型选项、界面、轨迹和日志不包含 Key。本地 Web 从服务器 worker 继承 `VisionAPI`，因此也需先同步服务器配置和源码，再重启本地适配器。配置同步与发布沿用[现有部署流程](../../../docs/DEVELOPMENT.md#production-updates)，只更新目标字段，保留服务器当前登录会话和其他配置。

图片在主请求中只表示为附件编号，主对话、推理、工具决策和最终回答沿用渠道文字模型。`images/read_image` 是普通发现工具，按需使用 `VisionAPI` 把图片转写为文字；豆包只接收图片及转写要求，不接收主对话、角色或业务工具，不开启思考。`auto` / `original` detail 仅在方舟请求中映射为 `high`。原图仍保留用于预览，转写后不会把像素重新送进主上下文。

`read_image` 的 `image_id`、`url`、`local_path` 三选一。附件编号只能读取本轮已提供的当前、引用、入选历史和工具图片；公开 URL 沿用网页下载器的代理及公网限制，本地路径按真实路径校验 `QQAgent.image_roots` / `LocalAgent.image_roots`，默认项目 `resources/agent/images`。完整转写存入图片目录的私有 `.descriptions/`，按实际图片、模型和提示词复用；命中时 `cached=true, usage=null`，不会重复调用豆包。失败和截断不缓存；工具结果报告模型、实际用量和耗时。

`generate_image.reference_image` 可使用同一来源结构，例如 `{"image_id":"附件编号"}`、`{"url":"公开图片直链"}` 或 `{"local_path":"授权绝对路径"}`。参考图经相同校验和缩放后传入原有生图 API；无需先识图。GPT Image 的参考图字段为 `image_urls`，支持 URL 和 data URI，见 [APIMart 参数说明](https://apimart.ai/model/gpt-image-2)。生图服务、模型、轮询和产物交付不变，主对话不接收参考图像素。

## 功能

### 音视频读取

`media/read_media` 是普通的按需发现工具，QQ 与本地 Web 共用 `agent/media_inputs.py`。参数为 `question` 加 `attachment_id` / `url` / `local_path` 三选一；QQ原生视频、语音的当前消息和有效引用由可信入口绑定附件编号，签名地址不进入模型上下文。Web暂不增加媒体上传控件，可使用公开文件直链及授权本地路径。工具默认每10秒取一帧，完整第一音轨下混为16kHz单声道WAV，115秒分段全部同时调用官方 ASR，再将有序完整转写与采样帧一起交给 Flash 回答问题。返回分析、转写、实际覆盖范围、阶段耗时与用量；长转写在工具 observation 中最多32000字符并标明截断，Flash 已读取完整转写。

官方密钥通过 worker private 的 `media_api_key` 获取，来源为 `HOK_DEEPSEEK_API_KEY`，不借用第三方聊天或视觉密钥。固定使用官方 ASR 与 `deepseek-flash`；普通图片仍按 `VisionAPI` 路由。需安装 FFmpeg/FFprobe，解码只允许本地音视频容器，不加载播放列表或外部资源；取消等待请求和解码器结束。

`QQAgent` / `LocalAgent` 可配置 `media`：`enabled=true`、`max_bytes=50000000`、`max_duration_seconds=600`（只可调低）、`frame_interval_seconds=10`、`max_frames=120`、`timeout_seconds=900`、`cache_seconds=86400`、`max_cache_bytes=2147483648`。超长文件在解码前拒绝，不截断；帧数超限时增大间隔并明确返回。外层每轮最多两个工具的总预算保持原样，工具内全部音频分段并发。DeepSeek ASR 账号限50个并发，10分钟来源最多6段；Flash与ASR分别受供应商账号额度约束。

`media_roots` 默认 `resources/agent/media`，本地路径解析真实路径后校验目录；QQ平台返回的本地媒体受独立 `qq_media_roots` 限制，默认仅 `HOK_DATA_DIR/bili_videos`，平台语音缓存目录需显式加入。公开直链复用既有公网校验和 Clash 下载。`media_directory` 默认为私有 `data/agent_media`，QQ按 `HOK_DATA_DIR` 投影。缓存按来源及内容摘要复用下载、解码和转写，按问题缓存分析；多个进程通过文件锁共享，失败保留已完成分段。过期清理含正在运行的宽限期，空间不足拒绝新下载。缓存命中返回本次新增用量为零；不同问题复用转写但重新计分析 token。

QQ原生媒体保留平台的 `file_size`，并参与附件键计算。只有可信引用作者等于当前机器人时，才按裸文件名和已知大小在 `qq_media_roots` 内寻找发送原件；引用消息 ID、会话和作者由入口校验，本地路径仍检查真实路径，不能由其他发送者的同名文件触发。平台大小限制同时约束网络下载与最终字节校验，语音转码则改用转换结果的大小，不能沿用原 SILK 大小。附件下载缓存使用 `attachment:v2`，不复用旧版未校验的源文件；结果附 `attachment_id` 和 `source_message_id`，正文分析缓存仍以实际文件内容去重。

### 其他功能

- 真实 DeepSeek 流式正文及接口返回的 `reasoning_content`。主执行阶段按渠道 thinking 配置支持自动工具调用中的推理，已有推理内容完整回传；旧无思考历史补空字段，只有强制或指定工具选择按 DeepSeek 协议关闭 thinking。回复表达阶段沿用渠道配置进行选句和编辑，不重新调查、计算或调用工具，界面不伪造思考过程。
- 网页支持选择、粘贴、拖入 PNG/JPEG/WebP/GIF，发送前可预览、移除；可以只发图片，也可同时发送文字。默认最多 4 张，处理后单张 4 MiB、合计 8 MiB；超限图片等比例缩小后读取。当前或历史图片以编号提供给文字模型，按需发现并调用 `read_image`；识图、视频、网页和生图工具使用同一发现与执行流程。
- 按需披露工具，动态聊天/王者 SQL、BM25/RRF 群聊检索、联网搜索、长期记忆、图表和图片生成。联网搜索调用 [DeepSeek Search API](https://api-docs.deepseek.com/zh-cn/guides/search/)，worker 启动时仅通过 private 设置传递独立搜索密钥（默认服务器 `HOK_DEEPSEEK_API_KEY`），不使用本地 ZenMux 密钥。QQ/Web 主机通过 `integrations/deepseek_web.py` 独立异步请求，最多两个 HTTP 请求同时进行，不占用串行业务 RPC；取消中止对应请求，关闭连接清理在途及排队搜索。配置与凭据不变的 worker 重连不取消搜索，空结果与 HTTP 失败明确区分。旧阿里云实现及配置保留，聊天不再调用或回退。
- `web_search(query, max_results=5, result_type="summary")` 查询最多128字符、最多10条结果。模型可选择 `snippet`、`summary` 或 `content`，默认每条分别最多400、1200、6000字符；仅 `content` 请求正文。结果标明实际摘录类型和截断状态，保留来源、发布时间及接口提供的来源评分；摘要模式不因返回中意外含正文而扩大输出。`DeepSeekSearch` 可配置 `snippet_chars` / `summary_chars` / `content_chars`，各项及总上限 `max_result_chars` 均不超过6000，取较小值；`timeout_seconds` 默认30、最高40秒。原同步入口复用同一协议及投影，省略类型时兼容 `result_type` / `need_content` 配置。官方接口没有摘要字符数参数，上述限制由适配层执行。
- 工具失败的 observation 附带 `data.error_details`：失败环节、异常类型、底层原因、有限定位与修复建议。SQL逐查询给出错误码/位置/提示，保留其他成功结果；Python沙箱给出退出码和有限stderr，网站错误保留HTTP状态。模型据此修正参数或改用其他来源。错误先脱敏后截断，不记录headers、局部变量或凭据；超时/断连写操作仍禁止自动重放。QQ、角色工具和后续注册的外部函数共用外部诊断注册表，内核协议不变。
- KPL职业赛事数据：发现 `kpl` 后调用 `query_kpl`，直接读取 [KPL小助手](https://kplll.online/) 的公开 JSON 数据。支持18类查询：赛事、日期赛程、系列赛/小局BP、战队与最近赛程、选手与逐局表现、英雄统计/红蓝方摘要、分组积分、年度积分、分均输出/经济/承伤榜、MVP次数与英雄组合胜率。先查赛事与对象目录取得本站ID，名称和日期可过滤，不能混用营地、腾讯或B站ID。返回来源、范围、样本、分页/截断及可供Python/绘图使用的dataset_id；过大详情可用fields选择字段。第三方已收录资料不保证官方实时，不把缺失数据当零，不下载网页图片或调用站点AI/反馈功能。
- QQ和本地Web的链接从第一步起均由模型按需调用阅读工具，入口不自动下载消息或引用中的网页。生产工具调用 [DeepSeek Fetch](https://api-docs.deepseek.com/zh-cn/api/fetch/)，直接提供返回的 Markdown（含内嵌链接），不额外调用摘要模型、不自动递归。抓取及重定向由供应商执行，本机不下载页面 HTML 或继承浏览器 Cookie；入口拒绝含凭据及明确的本机/内网地址。正文与状态进入工具轨迹，不拼入原问题或自动保存整篇直接历史。单链接默认12秒、API响应最多1 MiB，每次正文5000字；设置在 `LocalAgent.webpages` 或 `QQAgent.webpages`。`DeepSeekFetch.endpoint` 默认 `https://api.deepseek.com/v1/tools/fetch`，`api_key_env` 默认 `HOK_DEEPSEEK_API_KEY`，worker 只通过 private 设置提供该密钥，独立于聊天模型；每个适配器最多两个在途请求，取消/关闭清理请求。失败明确返回，不回退本地HTML提取器。
- 文档URL下载仍沿用当前主机Clash配置，所有解析结果及重定向须为公网地址。代理隧道连接已校验的公网 IP，`_OriginTLSContext` 在 TLS 握手时绑定原域名，同时保留 Python 3.13 的证书验证和 HTTPX 使用的 certifi 根证书；每跳创建独立上下文，代理本身的 TLS 不复用该绑定。HTTPcore 的 HTTP CONNECT / SOCKS 路径不使用 `sni_hostname` 扩展，单设该扩展会导致源站证书被错误地按 IP 校验。回归测试使用真实本地 CONNECT/TLS 代理，验证成功读取、错误域名/不可信证书拒绝及跨域跳转；低层HTML提取保留供独立调试/测试。
- `internet` 类别提供 `read_webpage(url, offset=0, link_offset=0)`，经发现和 `web.read` 授权后每次读一个URL。从 Fetch 的 Markdown 提取HTTP链接及标签，不按文件后缀筛选；供应商未返回的链接不宣称完整获取。正文每次5000字、链接默认每次100个且总共24000字符，分别通过 `next_offset` 和 `next_link_offset` 续读。可通过渠道 `webpages.max_links`（最多200）及 `max_link_chars`（最多48000）调整；续读重新获取页面，候选链接不代表已访问。
- 每轮模型可选择最多两个工具调用，由共享ReAct并发执行并等待全部返回后进入下一轮；链接阅读、搜索和其他工具使用相同流程。`Budget.max_tools_per_round` 默认2，原有10轮执行预算、16次工具总预算及渠道总时限保持。模型负责区分独立操作与依赖关系；超量调用明确返回未执行结果，单个失败不丢失另一结果，取消等待同批收尾并保留已完成记录。事件按序写入，模型结果按调用顺序对应；底层worker或营地协议的串行限制仍有效。
- `documents` 类别提供 `read_document(url=... 或 local_path=..., filename=...)`，与其他工具共用发现、授权和预算。复用 `document_inputs.py` 的 [DeepSeek Files](https://api-docs.deepseek.com/guides/document_parsing/) 上传解析，支持PDF、Office、TXT、Markdown、CSV、TSV和JSON，单份16 MiB。模型适配器仅将成功工具结果中主机已签发、未过期的引用转为下一轮原生文件输入，保持原工具消息；沿用同账号官方 `deepseek-flash`，不额外调用摘要模型。移除本地pypdf解析。URL下载复用网页适配器的公网、重定向、大小与代理限制；没有文件名时可用响应类型或显式 `filename`。本地绝对路径必须位于 `LocalAgent.document_roots` / `QQAgent.document_roots` 配置目录（默认项目下 `resources/agent/documents`），真实路径校验阻止符号链接越界。当前工具文件引用用于本次运行；直接上传附件的历史与有效期流程继续沿用。
- QQ/Web及后台agent任务按需使用工具，不强制历史检索或能力发现；普通聊天可零工具完成。首轮同时提供已授权的历史检索与能力发现，允许同轮独立调用；依赖结果的调用仍需等待披露。发现只返回新增能力的目录，复用已有目录和结果；旧任务自动去掉历史聊天前置流程，保留其他显式前置工具。记忆由入口绑定当前会话调用者，保存本人偏好无需提供 QQ 或玩家名。
- 能力发现的说明直接由当前授权注册表生成工具名称、简短用途和副作用，模型可看到哪些能力真实存在，再按类别取得参数；不把尚未披露参数或旧回答中的“不能查”当成能力缺失。角色和资料之后统一放置执行约定，保留交付物、对象、范围与待补资料；查询是中间步骤，最终交付仍跟随当前用户要求。创作可以通过夸张与反讽承接主题，实际统计仍准确，不将作品改成事实辩护或未执行的承诺。
- 记忆也支持自然纠正：例如“不是辅助，我一直主玩中路”或“现在不喜欢安琪拉，主玩小乔了”，不必再说“记住”。ReAct 模型结合当前直接发言与旧记忆判断，先召回相关记录，再原位更新；有多条同一事实的冲突旧记录时，`remember_memory.supersedes` 与保存在一次事务中完成替换。未被纠正的事实和其他偏好保留，相同正文重复保存不新增记录。只说“不对”而没有新说明时先澄清，临时状态和引用中的他人发言不自动入记忆；用户自己的最新说明优先于旧个人记忆，外部客观事实的纠正须核验或保留用户说法的归属。成功后才确认，`nomem` 和当前用户权限仍有效；没有关键词触发补丁或额外分类模型。
- 当消息指代不清或相关性检索缺乏当前话题依据时，可按需发现 `chat_history` 并调用 `read_recent_chat_history`。默认读取最新的最多 20 条已归档发言，不限制时间跨度，数量上限 50 条，每条返回最多 600 字的带截断标记摘录。按时间顺序展示不同发言者及引用 ID，不用于总体统计或长期事实记忆。本地调试有跨群权限，调用时须指定一个目标群，避免混入无关群聊；QQ 普通群自动绑定当前群。配置统一来自服务器 `config.yaml#AgentHistory`，有效限制同步到模型工具 schema，修改后重启适配器。
- 统一参考数据能力：`references` 类别下的 `list_reference_catalogs` 和 `lookup_reference_data` 提供玩家多种 ID、昵称/别名、英雄名称、榜单参数、段位与表达映射；重复 QQ、同名和多账号关联保留全部关系。
- 机器人功能指南：`read_bot_manual` 按“类别→功能→具体主题→正文”逐层检索。发现只给顶层目录，`browse/search` 返回当前节点的子节点卡片，`read` 读取叶节点；每次正文最多3000字符，余下内容用next_offset继续。读完说明仍缺少事实时，`code` 对同一节点说明fallback_reason后读取白名单代码。程序拒绝跳过正文、跨节点或跳页兜底；代码和手册各有来源行号与版本，不执行源码或读取任意文件。正文拆在共享chapters目录，图片不作模型输入；QQ和Web复用同一协议。维护约定见 [手册维护说明](../../../docs/manual/README.md)。
- 一次输入可有多条阶段性回复、图片和最终回复。工具输入、结果、模型上下文和执行时间线可以展开。
- 回答旁显示本轮 token 总量，输入框下显示会话总量；点击可查看输入、输出、缓存命中、命中率及各次模型请求，角色生成也计入。多次请求的系统提示、上下文和工具结果分别计入输入；缓存是输入子集，思考是输出子集，不重复相加。用量来自模型接口，未知字段显示“—”，中断、失败或缺失用量标注为部分统计。历史会话按持久事件恢复，重连不会重复计数。
- 回答作为主要内容，思考与工具调用默认折叠到“执行过程”，右上角仍可查看完整轨迹。
- 每轮最终回复同时提供“详细内容”和“群聊回复”。详细版保留结论、依据、必要数据和来源；群聊版使用自然短句、角色语气和必要限制，上限 280 字，简短偏好默认最多 100 字，并可一键复制。`output.message.data.text` 和 `run()` 返回值的 `text` 字段默认就是群聊版，两个版本在 `variants.detailed` / `variants.chat`；QQ 出口每次固定先发送详细版聊天记录转发，再直接发送简略版，私聊与群聊一致。
- 会话及完整持久事件保存在服务器 Redis DB0；浏览器保存会话列表，刷新可恢复记录。本地同时保存对话和完整调试日志，见下文。
- 延迟/周期后台任务保存在服务器，使用同一内核执行。任务仅在本地适配器运行期间调度；停机后租约到期可重新领取。
- 查询或推理使用 `agent` 任务；固定文字定时发送使用 `message` 任务，直接走同一输出端口，无额外模型调用。支持最短 1 秒周期、限定执行次数和序号模板 `{run}` / `{max_runs}`。省略具体首次时间与延迟时在一个周期后发送；后续按原计划计时，错过的时间点跳过。调度可与前台聊天同时执行。
- 支持注册额外同步/异步 Python 函数；无需改核心循环。
- 绘图统一使用浅色背景。默认极光主题从七种浅色中随机选两种渲染页眉，也可以指定偏冷的月白或偏暖的落日。短副标题靠右，长标题和说明自动换行。条形图对齐头像或名称、细横条和数值。最多显示 200 条，超过 30 条时按原顺序先左后右分栏。两栏的标签和数值统一测宽，共用刻度，突出全图最高值，含负数时保留零轴。多系列折线和散点的图例放在数据区外。环形图逐项列出原值和占比。全部图表在隔离 Python 环境生成。
- 角色库与用户偏好完全在外部适配层：网页右上角可以选角色、设置回复长度/称呼/表达偏好。本地用户由配置绑定，角色来自该用户的角色设置；选择“通用助手”可关闭虚构角色风格。角色选择与偏好按用户跨会话保存。
- 通用助手默认直接、机敏、有主见，从具体矛盾、约束和被忽略的代价抓住关键，给出自己的判断。日常接话有来有回，从当前细节和反差找切口，不靠附和或自贬维持关系。严谨程度跟随用途和错误影响，资料不足不包装成确定机制；个人表达偏好可调整语气，角色模式保持所选角色的表达和判断空间。
- 数据问答由 `capabilities.application_prompt` 要求先核对本次比较的对象、时间尺度和实际分组，缺关键对照时优先补足。按先前状态分组只用观察前的记录。`reply_style.py` 要求开头直接说明具体发现、最有用的对比及其含义，区分样本、规律和原因。估算说明关键假设，缺项只说影响判断的资料。简短偏好下，单个判断通常用两三句话说清，用户要求的指标、明细和方法按需展开。角色聊天沿用同一规则，详细正文原样保存与交付。
- `model_metadata.py` 按运行隔离模型可读信息，包含当前请求的模型标识、输出上限、阶段、耗时、工具调用数和已报告 token 用量。QQ、本地控制台及后台任务共用；回复整理和角色生成计入同轮统计，缺失统计保持未知，缓存与推理明细不重复计入合计。实际请求载荷和响应继续保存在运行记录，日常回答省略统计尾注。
- `run_history/read_run_history` 按需查询历史运行，参数为可选 `run_id` 或 QQ `message_id`；省略时优先采用可信的机器人引用，没有机器人引用则查看本人当前会话最近记录，`use_quote=false` 可显式忽略引用。`offset` / `limit` 分页，每次1至3条，排除本次查询。QQ只允许当前机器人、本群或本人私聊；本地Web限定当前本人会话。详细转发与简略回复均在真实QQ回执后建立Redis关联，固定7天、不续期；旧消息或过期关联不按文本猜测。本地日志未删除时仍可按运行编号查询，不受公开轨迹链接1天有效期影响。
- `run_history.py` 流式读取有界日志，仅投影运行状态、问题短摘、模型和工具名、阶段时间、用量与费用，不返回系统提示词、思考正文、SQL、工具参数或结果正文。本人最近记录按文件更新时间选择，最多检查50个文件，单次128MiB、单行8MiB；引用/编号只读目标。并发工具的 `duration_seconds` 是执行器耗时，`result_recorded_at` 是整批返回后按顺序保存的时间；`tool_work_seconds` 可重叠，`tool_wall_seconds` 合并每批首个调用到首个结果的区间。模型首token时间是首个已记录流片段的延迟。运行时长不含QQ投递；残缺或取消记录标记统计不完整。
- 用量汇总包含主模型、回复整理、角色生成和识图/音视频工具的新消耗，`usage_counter_calls` 明示各字段覆盖的调用数，缓存与推理明细不重复计入总量，命中内容缓存不再次计费。`run_costs.py` 以2026-11-29的[DeepSeek官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)与[方舟模型价格](https://docs.volcengine.com/docs/ark/model-pricing?lang=zh)估算，保留来源、日期和假设。DeepSeek可能处于工作日高峰而未核验节假日时返回峰谷范围；ASR返回限时优惠至标准价范围。旧记录未保存端点时按模型名估算并说明；新响应记录供应商主机名，非官方或未知模型不套官方价。带明确币种的接口金额与估算分列，不同币种不相加；搜索、抓取、文档、生图未报告可核对计费量时费用保持未知，整体标记部分覆盖。历史折扣、赠金、失败请求消耗及实际扣费以供应商账单为准。
- `roleplay` 类别提供 `list_roles`、`select_role`、`add_role_from_web`、`set_reply_preferences`。可直接说“联网添加《原神》的安柏并选用”或“以后回复简短、少用表情”。添加会实际联网检索并生成背景、性格和语言档案，保留网页来源及独立模型请求/响应轨迹；失败不保存。自建角色按所属用户隔离。本人切换对接下来的最终回复生效，后台 agent 任务读取执行时的最新角色。
- QQ超级管理员可在前三个角色工具传入`target_user_id`，为目标查看角色目录、切换角色或联网添加并选用。共享角色服务检查`roleplay.manage_others`，QQ适配层验证真实超级管理员及当前群成员；目标回复偏好不披露或改写，调用者身份和回复角色保持原样。本地Web不自动获得此授权，普通用户仍仅管理本人。

## 数据与隔离

服务器实际数据源是 PostgreSQL 和 Redis，并非 MySQL。SQL 使用运行服务的 `hok_chat_reader` 账号、只读事务和 AST 白名单；整批 SQL 校验通过后才连接数据库。群聊通过受作用域约束的安全视图读取。

游戏统计通过 `scope` 在对局、装备、阵容关系聚合前统一模式与时间，默认正式5v5及自然时间。
归档的 `game_time_epoch` 与 `game_time_label` 保留来源结束时间；语义层新增 `game_start_time_epoch`，由结束秒值减有效对局时长得到，时长缺失或无效时保持 NULL。自然日/周/月筛选与底蕴活动间隔统一使用开局时间，可信入口 `as_of` 仍按结束时间限制可读战绩；既有列表卡片保持结束时间显示并明确标注。只有明确业务日才使用 `snapshot_date`。
成功结果提供返回行的十进制数值列合计与截断标记，不能把ID、均分或比率之和作为业务总量。
参考匹配显式区分精确、候选、歧义和未匹配；业务函数检索无结果不代表SQL数据不可查。
本人直接历史保留完整交付文本，同时标注旧助手结论未附原始依据，避免把旧错误当成本轮证据。
新记忆需附本轮本人原话并通过逐字来源校验；摘要与原话分别保存，角色上下文保留来源，后台任务不能自动写个人事实。

共享目录在 `resources/agent/`，内容来自仓库的已验证语义目录。适配器始终将版本化可信视图定义编译为 CTE。模型只看到语义视图名，不直接访问采集层。去重键与玩家事实采用窄 CTE 复用，JSON 详情延后关联，成员过滤仅在所有引用均有明确等值或常量 `IN` 条件时下推。仅战绩、装备消费共享事实且每处引用均限定成员时，将成员并集提前到事实物化之前；依赖图中存在阵容身份映射、底蕴活动或其他消费者时保留完整事实，内部同局锚点始终不缩小。查询默认30秒，根 `AgentSQL.statement_timeout_ms` 可配置1000至60000毫秒；6条批量查询的 RPC/工具时限分别为400/410秒，锁等待仍为5秒。

`resources/agent/reference_data/manifest.json` 声明参考目录的源字段、ID 命名空间、用途和上下文投影。当前源为服务器 `config.yaml#StaticVariables`；也支持通过清单改为独立 `static_variable.json`。每次新请求、后台执行和参考工具调用均读取最新源，返回版本摘要。常用玩家昵称、别名与 QQ 映射进入上下文，完整营地/角色/Steam ID 通过工具查询。此目录与 SQL、记忆分别提供各自的数据，参考查询的 `dataset_id` 可在 Python 中与 SQL 数据集关联并绘图。

游戏 SQL 每批从同一参考源读取主成员及额外成员的营地/角色 ID，编译为私有常量 CTE，并返回 `reference_version`。模型仍只用 `player_key` 查询公开语义关系。`chat_player_battles`、装备和阵容关系优先本人战绩；缺少本人战绩时从已收录同局详情投影配置成员自己的数据，`record_source` 区分 `battle_record` 与 `battle_participant`，同一账号同局只返回一次。额外成员的个人快照和底蕴也可按配置映射，无采集时不会生成数据；同局样本不能推断完整个人历史。验证入口为 `tests.test_agent_extra_players`、`tests.test_agent_sql_views`、`tests.test_agent_query_scope` 和 `tests.test_reference_data`。

底蕴使用独立 `power_data` 类别的 `analyze_power_database`，由 `resources/agent/power_sql/catalog.json` 披露两种数据粒度、JSON 字段、样本边界和可执行 SQL 示例。复用战绩查询的 `scope`、只读校验、可信身份、dataset 与图表链路，执行目录独立，战绩工具不再查询底蕴关系。整局 JSON 支持任意业务字段统计，同局未知成员也保留；详见[查询边界](../storage/sql/CHAT_AGENT.md#底蕴-json-查询)。

底蕴目录统一声明数据粒度、字段来源和统计分母：整局/个人指标分别提供，完整已收录战绩的活动间隔在范围筛选前计算，稀疏评估样本不代表实际对局序。可空人机标记按完整阵容和明确授权状态计算。模型自行组织查询，不按问题关键词匹配预设分析或结论。

服务只监听本机 loopback；请求校验 Host、Origin、本地会话 cookie 和写请求头。SSH 密钥、模型 key、DSN 不进入浏览器或新文件。运行记录保留完整输入和工具资料，因此本界面作为受信任的本地管理员控制台使用。

输入图片与校验元数据存于被 Git 忽略的 `file_transfer/agent_inputs/`，不会覆盖生成图表或修改原图。Redis 会话、运行记录和 SSE 用 `attachment://<id>` 引用图片，刷新、重启后仍可预览与继续追问。合规静态图片按原文件发送；超限图片等比例缩小，压缩前原件保存为同编号 `.source`，`resized_from` 记录原尺寸、格式、帧数、字节数与摘要。模型与轨迹使用处理后的确切字节；动画按帧序抽样为最多 4 帧的 PNG 拼图并注明帧号，原 GIF/动态 WebP/APNG 仍保留，超限原件存入 `.source`。拼图单独保存，元数据记录来源和抽样索引；实际模型请求快照引用真正发送的 PNG，默认限制源动画 240 帧及累计解码像素，配置在 `LocalAgent.images`。包含图片的实际请求快照会显式标注 `image_payload_storage`，`GET /api/images/{id}` 可还原对应原图或模型拼图的确切字节；轨迹中不反复嵌入 base64。需要保留图片会话时应一起保留此本地目录，文件被删除时会明确报错。

上传和 QQ 下载先按原文件预算接收，再按内容检测格式、解码并等比例缩放。`max_source_bytes` 默认32 MiB、`max_source_pixels` 默认8000万；模型单图仍按 `max_image_bytes`（4 MiB）、`max_side`（8192）与 `max_pixels`（3200万）处理。多图超过 `max_total_bytes`（8 MiB）时按各图处理后字节占比分配预算并继续缩小，历史原件不被覆盖；近期群图片工具也按处理后字节记账。JPEG重新编码为JPEG，其他静态图使用PNG并保留透明通道；动图维持原抽帧规则。QQ和Web入口在线程中解码和缩放，前端不再用原图大小套用模型预算。限制统一在 `QQAgent.images` / `LocalAgent.images`。图片存储适配器保留16 MiB像素投影上限；主对话只接收附件编号，不再反复加载历史图片像素。每次 `read_image` 只投影指定图片；图片缺失或解码失败明确报错，不把未读取的内容当作已看过。图片 token 由识图工具的供应商用量报告，主模型仅消耗附件编号及转写文字的 token。

外部适配器分别维护业务连接和状态连接：数据库/搜索/图片/沙箱走业务连接，对话、运行事件、记忆和任务走状态连接，避免慢业务调用阻塞定时通知。事件通过通用 `metadata` 标记后台来源；后台通知不覆盖正在输入或执行的前台聊天状态。

SSH 断开后，新请求在发送前会串行重建连接和 worker，重新加载启动资料；无需重启页面服务。若请求已经发送却未收到有效响应，适配器关闭该连接并报告结果未确认，不自动重放写入、任务或收费操作。下一次请求可恢复连接；是否重新执行应先查看运行记录。调用取消不会遗留响应污染后续请求。`/api/status` 实际检查两条连接及 Redis PING，连接故障返回中文 HTTP 503，不再把缓存配置当作服务健康。

本地 UI 通过 `LocalAgent.player_key` 从服务器权威映射唯一解析 QQ，作为稳定的 `Principal.user_id`；“我”绑定到该用户，游戏查询使用其已配置的账号。本人长期事实与 QQ 共用 `hok:memory:facts:<QQ>`，每次对话自动读取用于个性化；回复偏好和角色选择单独存储于 `hok:agent_runtime:console:roleplay:<用户摘要>:*`。旧匿名会话的事实按原身份保留。会话对话记录仍按会话隔离，状态、任务和产物使用 `hok:agent_runtime:console:*`。独立模块无 QQ 类型、角色、配置、数据库和界面依赖。

内置角色可独立修改 `resources/agent/roles/*.json`（修改后重启本地适配器）；默认角色设置在 `LocalAgent.default_role`。角色包的可选 `voice` 包含 tone、habits、avoid 和原创表达样例 examples，旧角色记录仍兼容；联网新增角色也生成这些信息。`src/glorybond/agent/roleplay.py` 负责角色上下文与用户事实快照，`identity.py` 单独负责本地 HOK 身份与权限策略，`roleplay_models.py` 负责数据校验，`roleplay_store.py` 负责隔离持久化，`tools/roleplay.py` 负责工具注册。最终送入内核的仍是通用 `RunRequest.system_prompt` 和 `ToolRegistry`，QQ 适配器接入时可复用角色服务并传入可信用户身份。

`src/glorybond/agent/replies.py` 作为内核可选的 FinalizerPort 接入。主模型一次完成本轮理解、
角色表达和完整详细正文，详细版与直接历史保留这份原稿。已有满足纯文本与长度要求的短答
直接作为两版，不额外请求模型；较长回复通过原有无工具JSON调用生成简版。
整理器只压缩已有内容，detailed必须为null或逐字等于原稿，不重新选择对象、归因或判断强度。
输入仅保留当前问题、引用的文本来源关系、完整正文、角色名称和表达偏好；不重放工具轨迹。
简版保留原文的比较对象、判断、关键证据和必要条件。数值、链接、长度和格式仍采用原有限修复预算。空白响应不拼入下一次请求，超长时反馈实测字数和上限。
整理失败或超出输入预算时记录降级，详细版和历史保留完整正文。简版只尝试按空行取首段，须有完整句末标点并连同“（原文节选）”通过同一校验，否则沿用全文。
reply.model.*保留实际调用与用量，短答记录reply.preserved；完整作品与事实不因简版限制被截断。

`reply_style.py` 提供简明交流目标，角色表达资料在主模型阶段使用，后处理不再重复推导角色态度。
新增、切换角色及个人偏好的存储与授权沿用现有接口。

回复限制位于 `LocalAgent.reply`。本地及 QQ 本人直接历史使用 detailed，只保存一份完整答案，支持详情追问，避免两版重复或简版压缩丢失依据和作品；QQ 公共群背景仍保存实际接受的短回复。群聊短版遇到作品、改写、译文等成品时保留核心原句或片段，不换成评价或将来承诺。两个展示版本仍完整保存在运行事件中。固定文字任务保持原文，不请求回复表达模型；后台 agent 任务复用同一表达器。联网角色生成失败或格式检查失败时不保存角色。

生成的 Python 在远程 bubblewrap 内执行，关闭网络、不挂载服务器应用与凭据，限制 CPU、内存、执行时间、输出文件及产物类型。依赖缺失时拒绝执行，不回退宿主解释器。

## 本地对话与调试日志

默认启用 `LocalAgent.local_logging`，目录为仓库根目录的 `log/agent_console/`：

```text
log/agent_console/<session_id>/
  dialogue.jsonl           # 用户输入、各条回复、产物引用、警告与运行状态
  runs/<run_id>.jsonl      # 该次请求与完整事件轨迹
```

每行一个 UTF-8 JSON 对象。运行日志包括接收请求、模型实际上下文与请求/响应 payload、真实思考及流式片段、工具参数和 observation、详细/群聊两版答案、token 用量、错误与取消状态；上下文生成失败时也记录原问题和错误栈。后台任务使用相同日志出口。输入图片继续引用 `file_transfer/agent_inputs/` 中的原始文件，产物保留其引用，不重复嵌入已外置的图片字节。

`src/glorybond/agent/local_logs.py` 只属于外部适配器，通过事件出口写盘，不影响独立内核。日志按事件 ID 去重，重启后读取已有 ID；页面加载旧会话时会补存服务器仍保留的历史事件。流式片段从本功能启用后记录，旧服务器历史中没有保存的片段无法补回。凭据沿用 SSH 适配器的脱敏规则，日志文件默认权限为 0600；目录已被 Git 忽略，不随 commit 上传，也不按 Redis 的七天 TTL 清理。日志写入失败只记录警告并继续发送，可从 `/api/status` 的 `local_logging.last_error` 或事件 `local_log_error` 检查。配置修改后重启本地服务。

## 复用内核

安装独立包：`pip install ./vendor/react-agent-runtime`。独立包仅依赖 Pydantic。外部提供 `ModelPort`、`StatePort`、`OutputPort` 和 `ClockPort`，然后构造 `AgentRuntime`。任意业务函数通过 `ToolRegistry.register(...)` 注入，默认按权限向模型披露；需要渐进披露时声明 `initially_visible=False`，再由应用自己的发现工具选择披露。

任务首次时间可选 `run_at`（带时区的 ISO 8601 日期时间）或 `delay_seconds`（延迟秒数），互斥；具体几点优先提交 `run_at`。程序拒绝过去或超过一年后的具体时间，不自动改到次日。创建和列表返回北京时间 `next_run_at_text`，确认回复使用该实际时间。周期后续仍按原计划递推并跳过错过的时间点。

任务领取、实际开始与结束分别记录；`runs` 是已结束尝试数。任务列表的 `execution` 返回最近执行结果与群消息真实QQ回执，无回执为未核实，不能据到点或completed声称送达。回执表示对应历史消息已发送，不证明所有轮次或所有分批均已交付。

本应用的工具定义在 `src/glorybond/agent/tools/application.py`，由 `register_application_tools(..., service=..., catalogs=...)` 接入。SQL 方言/校验器、参考查询、数据集投影和持久任务转换也都在 `agent_console/`；数据库 schema 从共享目录的 `schema` 字段显式传入。应用提示词、工具名称和群聊规则不进入内核。`description_provider` 和 `result_projector` 是工具可选的动态描述/结果投影回调；内核只执行回调和通用预算约束，不识别返回值的业务结构。

QQ 接入时以可信事件构造 `Principal`，把群号及经过验证的跨群授权放入 `attributes.chat`，由外部适配器解释；群聊固定当前群，跨群只允许验证过的管理员私聊。`OutputPort` 将 `output.message` / `output.artifact` 转给项目统一消息出口。旧后台任务的群字段由外部任务转换器兼容读取。

当前版本可以恢复会话记录和后台任务；正在执行的模型请求在本地进程重启后不会自动重放，避免重复发送或生成收费图片。外部发送接口若无幂等能力，也不能保证严格只发送一次。

## 检查

绘图主题、默认主题和说明放在 `resources/agent/plots/catalog.json`，可独立修改并重启本地适配器。参数和字段校验在 `tools/plotting.py`，可信渲染库在 `plot_renderer.py`；一般 Python 也预置 `render_chart`、`apply_plot_style` 和 `plot_themes`。热力图长表传 `value` 数值列，缺失格默认留空，明确确认后才传 `fill_value=0`；重复格需先在 SQL 聚合或显式传 `aggregation`。结果截断自动显示提示，趋势线不生成额外观测点。

标准 `render_plot` 可识别 `hero_name`、`player_hero_name`、`英雄` 等列。自定义列名可通过 `hero_field` 指定图上展示的分类、分组或散点标签列。具有 `reference.read` 权限时，worker 用英雄目录核对正式名，复用战局图片缓存和配置的公开头像地址，按英雄去重后最多取 200 张，每批最多 40 张，依次加载。传入沙箱的只有缩略图和列名，无法唯一匹配或取图失败时保留文字。普通 `execute_python` 不触发头像请求。热力图长表的文字分类按查询首次出现顺序排列，星期等有序分类请在查询中明确排序。

未指定 `AgentPlots.font_path` 时默认使用战局卡片的 Noto Sans SC。沙箱只读挂载项目字体文件，在临时目录用 FontTools 生成本次所需的常规和粗体字形。旧脚本中的 `midnight` 现在对应月白主题。每次渲染从主题的 `wash` 中抽取两种浅色，随机改变中心、倾斜方向、覆盖范围和细纹，向下淡入 `background` 底色。背景使用独立随机数，不消耗分析脚本的随机序列。条形图的普通条、最高值、突出数字和底轨分别使用 `bar`、`bar_highlight`、`bar_ink` 和 `track`。

```bash
local_debugger/.venv/bin/python -m unittest tests.test_agent_runtime tests.test_agent_console tests.test_agent_tasks_memory tests.test_reference_data tests.test_agent_roleplay tests.test_agent_plotting
local_debugger/.venv/bin/python -m unittest tests.test_agent_images
local_debugger/.venv/bin/python -m unittest tests.test_agent_finalization tests.test_agent_replies
local_debugger/.venv/bin/python -m unittest tests.test_agent_local_logs
local_debugger/.venv/bin/python -m unittest tests.test_agent_bridge
local_debugger/.venv/bin/python -m unittest tests.test_agent_local_model
node --test tests/test_agent_usage.js tests/test_agent_image_ui.js
```

自动测试使用脚本模型，不调用付费服务。真实 SSH/SQL/Python/API 的检查在开发时手动完成，不接入启动或部署诊断。

群聊相关性检索用 PostgreSQL GIN 存储分词结果。QQ 和本地 Web 的 worker 在只读快照中用相同的分词规则计算 BM25，再按 RRF 融合多个查询。新发言、编辑、补导与删除由归档侧维护。见[群聊倒排索引](../storage/sql/CHAT_AGENT.md#群聊倒排索引)。

共享 SQL 限制由根 `config.yaml#AgentSQL` 管理，字体与 QQ 合图布局为 `AgentPlots`。事实校验和 BM25/RRF 在 `src/glorybond/agent/tools/memory.py`，由适配器传入 worker，与旧 Hok 聊天代码没有依赖。

KPL网络、体积和返回预算为根 `AgentKPL`，默认15秒、2MiB、列表最多100条、嵌套列表最多50条、数据正文16000字符。协议目录在 `resources/agent/kpl/catalog.json`；HTTP客户端与工具schema在外部适配层，内核没有KPL依赖。启动时将当前目录与客户端代码提供给业务SSH worker，服务器配置优先覆盖本地公开默认值；首次部署前可在本地直接调试新工具。选手分均榜使用网站实际分页，其他已验证列表由适配器过滤后分页，不给不支持分页的接口强塞page/pageSize。时间带时区时按上海日期过滤，无时区时间仅使用源日期。重启适配器加载修改，自动测试可运行 `local_debugger/.venv/bin/python -m unittest tests.test_agent_kpl`。

## 共享模型与缓存

DeepSeek 请求的稳定运行说明放在首条 system，动态运行统计放在末尾独立 system；该覆盖层不进入对话存储，完整 reasoning_content 和工具消息保持不变。QQ 参考目录与角色背景先于本轮时间，改善跨请求公共前缀。

OpenAI 6.2 Sol/Astra 将每轮变化的运行统计放入请求级 `instructions`，稳定说明仍留在 `input`。同次运行的工具发现通过 `additional_tools` 在上下文末尾追加定义，续轮按原位置重放，保持顶层工具定义和顺序。状态按运行、生成阶段、供应商端点、模型和账号隔离，仅完整成功响应更新；当前工具被撤销、既有定义、请求设置或输入前缀变化时，按当前授权重新构造。该状态只用于进程内协议适配，不进入模型可读运行信息或本人直接历史，运行结束即清理。主模型、回复整理与角色生成分别处理，保留 `store=false` 和原有加密推理、工具调用关联与取消流程。其他模型协议沿用原有方式。

首轮仍需写缓存；未达到最低长度、超过缓存有效期、上下文或工具授权变化时仍可能不命中。是否命中以原生 `usage.input_tokens_details.cached_tokens` 为准，写入量由 `cache_write_tokens` 单独记录；同阶段续轮携带前次响应 ID 请求缓存诊断，`prompt_cache_diagnostics` 随私有运行记录保存，不读取或保存供应商会话。2026-12-03 使用合成输入及不执行外部动作的工具完成真实 API 对照：旧代码两轮均零命中，修复后两次续轮分别命中 2,512/2,957 和 2,563/3,009 输入 token，诊断均为 `cache_hit`。该结果验证缓存复用，不代表整次聊天按相同比例提速。回归入口为 `tests.test_openai_cache` 和 `tests.test_model_metadata`。规则见 [OpenAI 缓存](https://developers.openai.com/api/docs/guides/prompt-caching)、[追加工具定义](https://developers.openai.com/api/docs/guides/keep-prefix-unchanged)、[缓存诊断](https://developers.openai.com/api/docs/guides/prompt-caching/diagnostics)与 [DeepSeek 缓存](https://api-docs.deepseek.com/guides/kv_cache/)。

## 聊天上下文组装

`chat_context.py` 是QQ/Web共用的宿主输入投影。原始问题、完整历史和业务存储不被裁剪或改写。
当前问题连同引用作者、正文和媒体一起呈现；个人直接历史按完整轮次选择，群背景保留作者、
原提问者、提及对象和回复关系，公共副本按可信消息关系去重。旧无ID记录保守处理。

预算位于QQAgent.context / LocalAgent.context：history_tokens=1800、group_tokens=1400、
background_tokens=3000、reference_tokens=1200、memory_tokens=500；这些是文本估算，
不是供应商窗口或计费用量。当前输入、最新完整直接轮次与显式引用祖先优先保留；网页输入
沿用原有独立限制。每次model.request的context_assembly及QQ轨迹中的assembly保留分项诊断。

完整目录和资料留在原存储，参考映射按当前用户、引用作者及本轮明确名称投影；额外资料继续
用现有references / chat_history工具按需读取。角色记忆只投影相关条目，不把所有近期事实附加进来。
工具回合中的推理、调用和结果原样保留，后台任务没有前台选择约定时沿用原协议。

第三方新引用以显式回复关系组织当前背景，同作者的无关联旧话题不自动并入；
后续追问保留该引用轮次的原文、图片与完整答案。省略的本人历史通过chat_history类别的
read_direct_history按需读取，该工具无用户/会话选择参数，只使用可信请求绑定的当前会话，
不会授予其他用户或群聊读取权限。新有时间记录受本轮时间边界约束，旧未知时间明确标记。

## 战绩列表与局内复盘

共享game_data目录保留 `create_battle_list(query, scope, title)`，复用SQL筛选生成既有 `/query` 页面。`read_battle_analysis(game_seq)` 已暂停：共享工具注册、模型目录和worker RPC均撤下，旧对话的披露记录也不能调用。每日入队和定时归档独立运行。恢复 AI 查询仍需明确启用。参数与范围见[数据查询边界](../storage/sql/CHAT_AGENT.md)，用户示例见[AI聊天](../../../docs/manual/chapters/chat.md)。

局内复盘工具暂停不改动其他聊天能力的生成预算。QQ和本地聊天的 `max_tokens` 当前均为32768，缺省值共用 `provider.DEFAULT_CHAT_MAX_TOKENS`；显式配置仍优先。思考与答案共用输出额度，4096及16384在六局比较实测中曾被思考耗尽，32768已完成同类调用；不按问题动态扩充预算。协议适配器识别 `finish_reason=length`，以 `ModelOutputLimit` 报告真实限制并保留异常上的已报告用量，不执行该批工具或把残缺答案写入成功历史，也不自动重试或切换供应商。运行用量仍只汇总已有事件，失败轮次未持久化的用量不能当作零费用。

DeepSeek V4/Flash的 `reasoning_effort` 由模型服务配置沿既有配置投影透传，支持low/high/max，官方兼容medium为high；仅思考模式发送，指定/强制工具和非DeepSeek协议继续使用各自参数。强度与max_tokens分别控制思考投入与硬上限，不使用问题特例。[官方参数说明](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/)中length也可能表示上下文长度限制；只有已报告completion_tokens达到max_tokens时才归因为单轮额度耗尽。aborted、content_filter和资源中断的部分输出同样不作为成功结果。

共享表达规则按证据约束判断：直接记录、计算结果与推断分别表述，严格沿用字段定义和事件类型。问题中的评价不视为事实前提，局部名单和零统计不证明行为未发生；未记录的过程、现场条件和原因保持未知。不增加特定问题分支或输出关键词修补。
