# 战绩网页性能维护

本次优化覆盖总览、个人、周期和历史查询，以及共用玻璃主题的跳转提示。沿用 Jinja、HTML/CSS/JS，不增加构建工具、外部前端依赖或业务请求。玻璃渐变、模糊参数、阴影、圆角和响应式外观保持原配置。

## 实现

- 总览玩家卡片与筛选项先生成全部 HTML，再一次写入容器。原来的循环 `innerHTML +=` 会反复序列化、解析和重建已有节点；排序后立即绑定点击和键盘事件，取消100ms的不可交互间隔。
- `CommonPages/glass_motion.js` 合并顶部尺寸通知；仅在留白变化时更新容器自身的 CSS 变量。原来240/250ms的 padding 动画改为终点布局加短时 transform 位移，保留 ease、时长及最终位置。重复切换从当前显示位置接续，不保留长期合成提示；视口宽度变化与减少动态效果偏好直接更新布局。
- 周期和查询页的固定工具栏移到内容容器外，与个人和总览页一致，避免内容的 transform 改变 fixed 的定位参照。顶部工具栏本身不随内容动画移动。
- 列表保持首批20局、追加10局，在距视口底部480px时调度下一批，空闲等待最多120ms。手动加载立即响应，重复交叉通知合并，换筛选取消旧任务。旧浏览器的滚动检测按帧合并；短批次重新观察末尾，避免停止追加。
- 列表用 `history.replaceState` 记录所点卡片相对视口的位置和筛选状态。浏览器保留页面时直接沿用现有卡片。需要重新取数据时，先还原筛选和已加载数量，再按战局编号与角色匹配卡片。顶部留白重新测量时跳过切换动画，前几帧校正离屏高度估值。用户主动滚动或切换条件时停止校正。
- `contain-intrinsic-size: auto ...` 记住已显示卡片的真实高度，减少离屏后恢复估值导致的滚动位置修正。隐藏的跳转遮罩淡出完成后不可见，停止 spinner；隐藏提示框也暂停图标动画。

## 验证

2026-12-04 使用本机独立无头 Chromium、合成资料与对局数据进行前后对比，不连接生产接口。桌面视口宽1440px、手机视口宽390px，高度均为900px。CPU降速4倍时，120张总览卡片每轮连续四次重绘，两轮优化后采样的观测范围为：

| 场景 | 修改前 | 修改后 |
| --- | --- | --- |
| 桌面宽度，卡片重绘脚本 | 575–1001ms | 11–31ms |
| 手机宽度，卡片重绘脚本 | 903–974ms | 7–34ms |
| 手机宽度，顶部收起400ms内的 LayoutCount | 16 | 5 |

这些数字是本地特定样本的脚本耗时和布局计数，不代表完整渲染耗时、线上加载耗时或真机帧率。Apple Safari/iOS QQ内置浏览器尚未做真机性能测量。

另使用180局合成对局检查个人、周期及查询页面的首批与连续追加、快速三次展开收起、往返滚动、跳转遮罩显示/淡出。桌面与手机尺寸下，个人与周期页首批、收起后的截图最大通道差异不超过2/255，元素最终位置一致；固定工具栏不移动。总览桌面初轮对比截图逐像素一致。

回归命令：

```sh
PYTHONPATH=src local_debugger/.venv/bin/python -m unittest discover -s tests/web
for test in tests/web/*.cjs; do node "$test" || exit; done
node --check src/glorybond/apps/web/templates/CommonPages/glass_motion.js
node --check src/glorybond/apps/web/templates/CommonPages/battle_list_pager.js
```

## Liquid Glass 参考

- [Apple 官方 Landmarks 示例](https://developer.apple.com/documentation/swiftui/landmarks-building-an-app-with-liquid-glass)展示 SwiftUI 的原生材质与形态变化。它是 Apple 平台示例，不能直接嵌入现有 HTML。
- [Apple 自定义玻璃效果文档](https://developer.apple.com/documentation/swiftui/applying-liquid-glass-to-custom-views)建议使用 `GlassEffectContainer` 协调多个效果，并明确指出容器或独立效果过多会影响性能。
- [rdev/liquid-glass-react](https://github.com/rdev/liquid-glass-react)是 MIT 开源 Web 实现，包含折射、色散与弹性；其 README 说明 Safari/Firefox 的位移折射支持不完整。
- [nordify/css-liquid-glass](https://github.com/nordify/css-liquid-glass)用预生成、九宫格复用的位移贴图减少尺寸变化时的重建，可作为后续折射实现的参考。
- [Chrome 团队的动画性能说明](https://web.dev/articles/animations-and-performance)建议避免逐帧触发布局与绘制，优先使用 transform 和 opacity。

本次采用减少重复计算、限制活跃动画和避免逐帧布局的原则，没有复制上述项目源码。引入新的折射、色散或弹性库会改变当前视觉与兼容性，应作为单独的视觉改版评估。
