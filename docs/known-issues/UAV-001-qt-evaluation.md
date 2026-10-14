# UAV-001：Qt Quick 架构验证

起始日期：2026-10-10。用户授权自主选择实现路线，目标仍为消除窗口视觉异常和卡顿。当前状态：正式入口、Windows 打包和本机自动检查已迁移到 Qt Quick；原始设备动态视觉及物理跨屏验收尚未完成，UAV-001 不关闭。

**2026-10-14 v3.2.1 接入完成**：新业务核心已迁入 Qt，另修正加载中/重复关闭的保存竞态；866 项回归、四语言新旧操作及新版构建通过，产物在 `dist/v3.2.1-qt/`。详细记录见 [v3.2.1 接入与验收](../v3.2.1-integration-2026-10-14.zh-CN.md)。这是当前功能版本，下方 v3.1.4 记录保留为历史；物理撕裂仍未验收。

**2026-10-14 后续功能修复**：[UAV-011](UAV-011-feature-migration-parity.md) 的 FP-001～013 已补齐；完整回归 746 项，生产 QML 操作 19 项及三构建四语言启动/保存/退出通过。最新产物在 `dist/v3.1.4-restored/`，源码、摘要和验证边界见 [补齐与验收记录](../v3.1.4-feature-restoration-2026-10-14.zh-CN.md)。v3.2.1 接入另列 UAV-012；物理撕裂仍未验收。下方为此前各阶段的历史记录，旧构建及测量不能替代本轮验收。

## 最新续修：正式入口、原生窗口与修复版 EXE（2026-10-14）

Browser/Watcher 的正式入口已使用 Qt Quick，窗口和控件绘制由 Qt 原生运行时执行，下载、站点解析、字幕和监控核心继续使用 Python。两种界面分别显示所需页面；Browser 不加载监控工作者，Watcher 不读取 Browser 下载队列。保留 `--nogui`、URL/目标目录参数、冻结诊断、旧 `JableTV.csv` 的仅缺失时复制迁移、剪贴板入队、首次语言选择和 Watcher 独立画质设置。后台保存和关闭失败重试保持原有屏障语义。旧 Tk 模块保留作对照及兼容导入，正式 EXE 不再包含 Tk/CustomTkinter。

Windows 两个 spec 共用 [Qt 运行时打包](../../packaging/windows/qt_runtime.py)，固定 PySide6 6.10.2。QML hook 收集所需模块及依赖，GUI hook 保留 Windows 原生输入支持。最终清单核查未包含未使用的 WebEngine、Charts、Graphs、Quick 3D、Virtual Keyboard、StateMachine 或 Tk 运行时。首次清单审计仍发现自动收集的输入插件及状态机模块，已缩小 hook 范围并重构建三个包；初次构建检查保留为历史，下面只记录最终文件。保留下载/字幕依赖、FFmpeg、版本资源及许可证。CI 已增加两个 one-file EXE 和 Watcher 便携包的四语言 QML 启动/保存/正常关闭检查。本地构建是用户授权的验证交付，尚未上传项目 Release，也不具有 CI 发布来源证明。

**验证**：最终完整测试 **727 passed in 8.81s**。新增入口检查覆盖无 GUI 导入的 CLI、Browser/Watcher 独立路径、旧队列不覆盖和 Watcher 画质不修改 Browser 偏好。初次全量检查发现一个测试解析器 mock 的参数兼容问题，以及两个仍断言旧 spec 内联依赖的打包测试；修正兼容调用并按共享运行时契约更新测试后，全量通过。插件清单调整及最终 EXE 检查后再次通过完整测试。

原生窗口脚本现在向本次创建的 HWND 发送 Windows 移动/缩放系统命令与键盘事件，记录 `WM_ENTERSIZEMOVE` / `WM_EXITSIZEMOVE`。两次实际模态操作均进入/退出窗口循环，分别发生 16 次原生尺寸和位置事件，并包含最大化/恢复。1000 条记录持续更新、实际回环 MP4/HLS 下载/合成、单独 8 线程 FFmpeg 负载同时运行时，心跳额外延迟最大 **47.36 ms**、P95 **26.40 ms**，无大于 100 ms 的采样停顿、无 QML 警告，退出码 0。此方法验证实际 Windows 模态循环响应；它不是物理鼠标手拖或屏幕撕裂测量。

实际字幕负载使用 Windows 本机语音合成生成的 21.491 秒英文样本，运行已校验的快速 Whisper 模型；1000 任务、真实 MP4/HLS 和原生窗口操作同时进行，完成 11 次实际 ASR，470 个心跳采样与 ASR 重叠。最大额外延迟 **60.36 ms**、P95 **27.72 ms**，无停顿/QML 警告并正常退出。默认 `auto` 模型另外完成 4 次实际 ReazonSpeech 推理，无 fallback，471 个重叠采样；最大额外延迟 **44.12 ms**、P95 **28.63 ms**。两个 one-file EXE 的冻结诊断执行了实际 Whisper，均生成 4 个 cue；Watcher EXE 又验证实际默认 ReazonSpeech，无 fallback、时间轴有效、退出码 0。此样本只用于计算负载与打包验证，不证明日文转录质量。

随后补测实际自动字幕队列：夹具将完整合成 WAV 和尾部静音编码进 23 秒 MP4/HLS，经正常 `SettingsController.save()` 保存日文字幕模式，再由 TaskService 串行入队和原 DownloadManager 驱动真实下载、音频提取、默认 ASR、SRT 发布。两个下载各生成 2 个 cue 的 `.ja.srt`，任务经过字幕准备/辨识状态后完成，最终错误为空；影片 checksum/完整解码均通过。1000 行及原生移动/缩放同时运行，258 个心跳与字幕任务重叠；最大额外延迟 **58.59 ms**、P95 **26.62 ms**，无停顿/QML 警告，退出码 0。这是本机合成素材的源码端到端检查，仍不等同于真实站点或冻结 GUI 的媒体端到端验证。

**保留的失败**：快速 Whisper 对这份编码后的英文合成素材返回无效时间轴，16 秒截断版及完整语音版都没有生成 SRT；原内核保留影片，并在 GUI 记录“字幕失败：Speech recognition runtime returned invalid timing”。失败数据完整保留，不修改时间轴校验，也不把这些任务的“已下载”状态算作字幕成功。当前不能认定快速模式的媒体字幕链路已通过；该实例同时补充了 UAV-010 的字幕失败/恢复问题。首次检查器还曾在缺失 SRT 时于输出 JSON 前退出，已改为先记录失败结果再断言。默认模式的成功不能覆盖快速模式的失败。

正式 Browser/Watcher 在最小窗口完成首次语言选择及实际保存，检查简体中文和日文布局，以及浅/深主题切换。日文分别以 `QT_SCALE_FACTOR` 在同一显示器模拟 DPR **1.0 / 1.25 / 1.5 / 2.0**，共 8 次启动、截图与关闭全部通过，无 QML 警告。检查了关键截图的控件边界和主操作按钮。物理显示环境只有一个 3840×2160、200% 的显示器，这些进程缩放模拟不替代跨物理显示器或运行中系统 DPI 切换。

**可运行构建**（版本资源均为 3.1.4.0）：

| 本地路径 | 大小（字节） | SHA256 |
| --- | ---: | --- |
| `dist/UAV_Browser.exe` | 148,940,454 | `6adea1f89c57f070c49548f25b86cad16f5641b42ee4aae149743f91ff26bad6` |
| `dist/UAV_Watcher.exe` | 148,938,579 | `a40fe94ad4dd90812a5f0fa8e2efa397bf98bfaf335ac15c1acddea6cc9c7f2f` |
| `dist/UAV_Watcher_portable.zip` | 153,831,155 | `b2957cf50b0a59b56ab5cacfaf59ca10f4cb1e67ace17d2cd1839c94c5500869` |

三个构建的四语言隔离检查全部通过，标题、起始页面和工作区类型符合各入口，`ready: true, errors: []`，队列保存成功，退出码均为 0。便携包中的 EXE 必须连同 `_internal` 运行，不能单独复制。`dist/UAV_SHA256SUMS.txt` 记录本地文件摘要。旧 `dist/qt-preview` 是较早构建，当前应验证上表版本。原始测量及构建摘要见 [本轮正式入口证据](evidence/UAV-001-qt-formal-2026-10-14.json)。

```powershell
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --real-media --native-drag --language zh-Hans --output "$env:TEMP/uav-qt-native.json"
# 实际字幕负载：提供本机合成语音，模型按原有校验规则准备后才开始测量。
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --real-media --native-drag --subtitle-input "D:/test/synthetic-speech.wav" --subtitle-profile fast --output "$env:TEMP/uav-qt-asr.json"
# 实际“设置 → 下载 → 自动 SRT”：输入完整合成 WAV；默认模型已验证。
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --real-media --native-drag --subtitle-input "D:/test/synthetic-speech.wav" --subtitle-profile auto --subtitle-pipeline --output "$env:TEMP/uav-qt-subtitle-pipeline.json"
& ./.venv/Scripts/python.exe tools/manual/check_qt_executable.py --exe dist/UAV_Browser.exe --output "$env:TEMP/uav-browser-startup.json"
& ./.venv/Scripts/python.exe tools/manual/check_qt_executable.py --exe dist/UAV_Watcher.exe --output "$env:TEMP/uav-watcher-startup.json"
& ./.venv/Scripts/python.exe tools/manual/check_qt_formal.py --workspace watcher --language ja --theme dark --output "$env:TEMP/uav-watcher-layout.json"
```

**剩余验收**：用当前修复版在用户原始异常环境观察同屏鼠标拖动、缩放、最大化/恢复，并在不同 DPI 的物理显示器间移动，分别检查闪烁、残影、卡顿和横向断层。快速/平衡/精确模式及翻译负载矩阵也尚未完成。保留问题为 `IN_PROGRESS`，直到原始视觉异常确实消失；本机响应和截图结果不能直接勾选这项。

## 先前续修：浏览功能保留与实际媒体负载（2026-10-14）

Qt 工作区已补齐 Hanime1 完整筛选、Jable 标签浏览、全选/取消选择、加入队列后再批量下载、原生目录选择、已存队列位置/清空、更新检查及更新下载的关闭屏障。筛选值保持站点原始代码，后台刷新目录不丢失已选标签或弹窗中的条件；分页和修改关键词保留组合筛选。标签弹窗按视口复用控件，240 个标签在最小窗口视觉检查中只保留 15 个可见/缓冲行。修复了语言切换后既有任务状态未更新的问题，使用真实 QML `Instantiator` 验证无需重建任务行。

列表 URL 抓取接入 [ListingPool](../../src/uav_downloader/core/listing_pool.py)，限制为两个并行网络工作者、每个最多一个待处理页面批次，复用现有站点解析器。发布批次由 TaskService 串行处理；取消、清空和关闭作废生产者，`DownloadManager.enqueue_listing_video()` 在同一把锁内校验 cancel epoch、新增并派发，跳过重复记录。回归覆盖网络返回、锁竞争和关闭/发布交错；关闭不会等在一个无法被消费的批次上。该接口为 UAV-006 提供迁移入口，旧 Tk 列表抓取尚未接入，不能把 UAV-006 标为完成。

更新检查、网络下载与写盘在后台处理；只有下载完成后才进入原有队列/监控关闭屏障，关闭完成后才交给现有替换重启机制。源码和预览 EXE 提供检查及发布页入口，预览不能被另一种应用的发布资产自动覆盖。临时下载取消后会关闭文件再删除 `.part`，避免 Windows 文件占用导致残留。

**完整回归：723 passed in 8.95s**。新 [媒体夹具](../../tools/manual/qt_media_fixture.py) 用 FFmpeg 生成 6,249,967 字节的可播放合成素材，仅从本机回环 HTTP 传输，驱动实际 SupJav 分段 MP4/HLS 下载和 FFmpeg 合成路径。下载队列和 Watcher 各完成真实写盘；压力阶段并行完成 MP4 与 16 段 HLS，并验证三个直链输出的 SHA256、四个输出的完整解码。四个工作区在 1000 条记录持续变化、窗口每 50 ms 缩放/移动、单独 8 线程 FFmpeg 计算负载下，最大心跳延迟 **44.87 ms**、P95 **27.53 ms**，无超过 100 ms 的停顿，无 QML 警告，退出码 0。

这仍不验证真实站点解析、实际字幕模型推理或物理屏幕撕裂。第一轮 CPU 夹具只设置编码线程而未明确限制滤镜线程，出现过 867.21 ms 停顿；保留失败数据，之后显式设置解码/滤镜线程分别验证 4 和 8 线程。不同测试负载的结果不能解释为生产代码的性能提升。截图与性能仍分开执行，媒体检查未使用截图或降低阈值。

```powershell
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --real-media --cpu-load --cpu-threads 8 --language zh-Hans --output "$env:TEMP/uav-qt-media.json"
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --capture --small-window --language ja --output "$env:TEMP/uav-qt-browse-visual.json"
```

证据见 [功能与媒体负载记录](evidence/UAV-001-qt-features-2026-10-14.json)。目录选择使用本地路径/URL转换，支持空格和中文；截图确认筛选弹窗在最小尺寸下能操作。

本轮已重新构建 `dist/qt-preview/UAV_Qt_Preview.exe`，252,763,984 字节，SHA256 `bb7134344bd329f06f84af0553bff443cd5b6cc118ebaf8e2f72f3c3a5045442`。四语言隔离配置各完成启动、QML 加载、队列保存和正常退出，退出码均为 0，`ready: true, errors: []`；记录见 [本轮 EXE 清单](evidence/UAV-001-qt-preview-features-2026-10-14.json)。源代码的媒体检查不等同于 EXE 媒体/字幕端到端验证，此构建仍为预览。

**剩余工作**：切换 Browser/Watcher 正式入口与发布打包流程，同时保留原有 CLI/诊断行为和独立状态文件；执行原生拖拽、最大化/恢复及跨屏/DPI 视觉验收；补实际字幕负载验证。UAV-001 继续 `IN_PROGRESS`，不能仅依据 Qt 预览和自动化响应时间关闭问题。

## 先前续修：监控、语言与退出保存（2026-10-14）

Watcher 的扫描、版本选择、监控排程、下载和已见记录逻辑已提取到不依赖 GUI 的 [core/watcher.py](../../src/uav_downloader/core/watcher.py)。旧 Tk Watcher 保留兼容导出；CLI、下载和字幕内核继续使用 Python。新增显式存储目录的 [WatcherStore](../../src/uav_downloader/core/watcher_store.py) 和串行后台 [WatcherService](../../src/uav_downloader/core/watcher_service.py)，Qt 监控页接入真实业务，保留四站分类、按站日期/目录、版本和字幕偏好、间隔/每日排程、立即检查、停止、进度与活动日志。损坏状态会报告，不会静默替换为默认值。

分类列表按视口复用控件；切站/过滤时映射到原分类索引，其他站的选择保留。日志按批发布并限制界面保留的文本。小窗口下配置区独立滚动，防止展开每站设置后遮挡开始/停止按钮；本轮捕获并修复了 Qt 布局递归警告，最终视觉检查无 QML 警告。

Qt 界面支持 English、繁體中文、简体中文、日本語；选择值仍是稳定的后台代码，文案/字体/任务状态和分类标签通过模型更新，不重建窗口或任务行。语言和其他偏好一起在后台保存，写入失败不会更新展示模型。长选项支持省略和悬停提示，设置表格按可用宽度调整列数。

Cloudflare 设置接入共享配置，支持指定域名的 Cookie/UA 保存、更新和清除。新编辑接口先原子发布文件，再更新运行时状态；失败报告到 GUI。已存 Cookie 和 API 密钥不回填展示模型，空 Cookie 输入保留已有值。离线集成覆盖“保存 → 留空更新 UA → 清除”，没有连接真实网站，不能证明可通过网站验证。

关闭屏障现在同时等待下载队列、设置写入及监控线程结束。停止/取消和磁盘 I/O 留在后台；退出前的设置/监控保存失败进入重试/明确放弃流程，不能因关闭定时器而漏报。命令服务在保存失败后保留待重试的写入，明确选择重试时重新写盘成功后才退出；不是仅消除旧错误。新增回归覆盖两个服务同时保存失败与关闭交错、过滤后选择、语言切换保留模型索引、损坏状态保留、Cloudflare 原子保存失败及域名隔离。

**验证结果**：带 PySide6 6.10.2 的完整测试 **698 passed in 10.20s**。四语言分别在最小窗口 980×640、200% DPI、Direct3D 11、默认渲染循环下完成离线集成与 1000 条任务压力检查：最大心跳延迟 30.38–35.94 ms，P95 14.22–16.22 ms，无超过 100 ms 的采样停顿，无 QML 警告，全部退出码 0。最终布局/关闭重试改动后，中文常规窗口再验最大 42.52 ms、P95 21.79 ms，同样无警告并正常退出。覆盖真实任务失败/重试、监控扫描/下载/已见记录、Cloudflare 保存/更新/清除和恢复 1000 条队列记录，站点响应和媒体 Job 为伪造数据。另单独检查中文/日文截图及展开的每站设置；截图结果不作为性能验收数据。

```powershell
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --small-window --language zh-Hans --output "$env:TEMP/uav-qt-workspace.json"
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --capture --small-window --language ja --output "$env:TEMP/uav-qt-visual.json"
& ./.venv/Scripts/python.exe -m uav_downloader.apps.qt_tasks --queue "$env:LOCALAPPDATA/UAV-Qt-Evaluation/queue.csv" --watch-state "$env:LOCALAPPDATA/UAV-Qt-Evaluation/watcher" --dest "D:/Downloads/UAV"
```

工作区证据见 [四语言原始测量](evidence/UAV-001-qt-workspace-2026-10-14.json)。预览默认使用独立队列和监控目录，设置仍沿用共享配置；`--watch-state` 可指定已有 Watcher 状态目录，但不要与旧 Watcher 同时使用同一目录。当前存储不提供跨进程互斥。

**最新可运行预览 EXE**：`dist/qt-preview/UAV_Qt_Preview.exe`，252,739,199 字节，SHA256 `46aad00e4858b52ceeea5e6c7b99ac042e1386b98ce81c796782f58b2a9a64e7`；由 Python 3.12.10、PySide6 6.10.2、PyInstaller 6.13.0 本地构建。独立临时配置下，四种语言各启动一次，均完成 QML 加载、配置读取、空队列保存与正常退出，退出码 0、`ready: true, errors: []`，各用时约 7.86–8.47 秒。完整记录见 [EXE 验证清单](evidence/UAV-001-qt-preview-2026-10-14.json)。该构建包含本轮监控、多语言、Cloudflare 编辑及失败保存重试修复；仍属迁移预览，未验证真实站点下载/字幕，不发布到项目 Release。

```powershell
& ./.venv/Scripts/python.exe -m PyInstaller --noconfirm packaging/windows/UAV_Qt_Preview.spec --distpath dist/qt-preview --workpath build/qt-preview
& ./.venv/Scripts/python.exe tools/manual/check_qt_executable.py --exe dist/qt-preview/UAV_Qt_Preview.exe --output "$env:TEMP/uav-qt-exe-check.json"
```

**尚未完成的迁移和验收**：

- 浏览高级过滤、Jable 标签浏览、列表 URL 整页抓取与原有批量操作的完整保留；目录选择和更新器界面。
- 真实下载/字幕计算负载下的响应测试，以及 Windows 原生拖拽、最大化恢复和物理跨屏/DPI 的视觉检查。
- 功能清单完整后切换正式 GUI 入口、更新正式打包工作流并验证生成的 EXE；本地预览 EXE 不等同于正式修复交付。

UAV-001 保持 `IN_PROGRESS`。合成负载结果支持继续迁移 Qt，不能作为物理屏幕横向撕裂已消失的证据，也不能将缺少的旧功能视作已经完成。

## 历史续修：2026-10-12

Qt 工作区已接入四站浏览、分类、搜索、分页、异步缩略图与选择下载，并保留来源字幕证据。后台列表请求只保留最新待处理项，过期结果不能覆盖新站点；站点切换立即清空旧分类和卡片。设置页接入并发、分片线程、清晰度、文件名、字幕/识别质量、代理、主题、会话限速和翻译提供商配置。配置校验与写盘在任务命令线程执行，保存失败不提前更新运行时配置；API 密钥不进入展示模型。

列表模型将相邻、相同字段的变化合并成一次通知；隐藏任务页不发布进度到 QML。Qt 控件统一使用 Basic **控件样式**，解决 Windows 原生控件在深色背景下文字不可读；这与 `QSG_RENDER_LOOP=basic` **渲染循环**是两个不同设置，程序没有强制切换渲染循环或关闭垂直同步。

带 Qt 的完整回归：**680 passed in 8.26s**。真实 QML 工作区离线集成覆盖设置保存、浏览选中、下载失败/重试、最终保存和恢复 1000 条记录。2026-10-12 在 200% DPI、Direct3D 11 下，隔离截图后的压力测试：threaded 最大心跳延迟 57.70 ms、P95 34.59 ms；basic 最大 26.81 ms、P95 22.06 ms。两者均无 QML 警告并以退出码 0 完成。仍不能以这组数据证明物理屏幕撕裂消失。

测量修正：旧脚本在销毁 QML 引擎后读取窗口 DPI，已改成销毁前取值；同步抓图还可能导致后续帧等待约 1 秒，之前仅扣除抓图函数时间不能消除污染。现在 `--stress` 不截图并保留 P95 < 50 ms、最大 < 200 ms 的断言；`--capture` 单独用于视觉检查，不用于性能验收。10 月 10 日 P95 约 60 ms 的失败记录仍保留，不能把不同环境/时段的结果当成某项修改的确定性能增益。

```powershell
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --output "$env:TEMP/uav-qt-workspace.json"
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --capture --output "$env:TEMP/uav-qt-visual.json"
& ./.venv/Scripts/python.exe -m PyInstaller --noconfirm packaging/windows/UAV_Qt_Preview.spec --distpath dist/qt-preview --workpath build/qt-preview
```

另加独立预览 EXE 构建，默认使用产品数据目录下 `qt-preview/queue.csv`，不覆盖旧 Browser/Watcher EXE 或默认队列。预览版不是最终修复交付：完整多语言、Cloudflare 编辑、浏览高级过滤/整页抓取、更新器、Watcher 迁移、真实下载/字幕负载及原生拖拽/跨屏视觉验收仍待完成。UAV-001 继续保持 `IN_PROGRESS`，最终目标仍包括功能完整且经过验证的可运行 EXE。

**本地预览构建验证**：`dist/qt-preview/UAV_Qt_Preview.exe` 已生成，252,663,748 字节，SHA256 `b2293ab7de7f491f5ccff54e8eca5d62dcdf77cb361eb993b9da7c8c190c0e78`。独立进程在临时 APPDATA/队列下完成 QML 加载、配置读取、保存并退出，退出码 0，报告 `ready: true, errors: []`。未进行真实站点/媒体/字幕模型端到端验证。设置沿用原程序的共享配置，只有预览队列单独存放。

打包时发现构建 PATH 中 Poppler 的 `icuuc.dll` 被误收集；其导出符号不匹配 Qt Windows 所需的无版本 ICU API，造成 QtCore 导入失败。已比对 PE 导出确认 Windows 系统 ICU 满足需求，在预览 spec 中排除外部 ICU DLL 后重新构建并通过启动验证。VC runtime 版本差异的初始猜测没有证据支持，相关试改已撤回。

性能原始证据见 [工作区测试记录](evidence/UAV-001-qt-workspace-2026-10-12.json)，EXE 验证见 [构建清单](evidence/UAV-001-qt-preview-2026-10-12.json)。

## 本轮决策

选择 **PySide6 + Qt Quick/QML** 作为下一阶段界面迁移候选，保留 Python 下载、站点、字幕及 CLI/Docker 核心。原型已经显示出在大量任务刷新下继续评估的价值，不再把 Tk 私有绘制补丁作为长期架构方案。原型结果不能证明整个应用迁移后的性能，也不能证明物理显示链路的横向断层消失。

## 可运行原型

- [Python 数据模型和测量脚本](../../tools/manual/check_qt_rendering.py)
- [QML 卡片和任务列表](../../tools/manual/qt_rendering.qml)

使用 Qt 的 QAbstractListModel + ListView，启用 delegate 复用，仅构建视口及缓冲区内的行。每 100 ms 发布一次进度更新；提供 24 张本地合成图片的卡片页、任务页、主题按钮。全部使用合成数据，不接触项目配置、下载队列、网络或模型。

```powershell
uv pip install --python ./.venv/Scripts/python.exe PySide6==6.10.2
& ./.venv/Scripts/python.exe tools/manual/check_qt_rendering.py --rows 1000 --scenario resize --output "$env:TEMP/uav-qt-resize.json"
& ./.venv/Scripts/python.exe tools/manual/check_qt_rendering.py --rows 1000 --scenario scroll --output "$env:TEMP/uav-qt-scroll.json"
& ./.venv/Scripts/python.exe tools/manual/check_qt_rendering.py --cards --output "$env:TEMP/uav-qt-cards.json"
# 手动拖动、缩放、跨屏和主题检查：关闭窗口即可退出。
& ./.venv/Scripts/python.exe tools/manual/check_qt_rendering.py --rows 1000 --interactive
```

另支持 `move`、`theme`、`maximize` 场景。自动运行先预热 1.5 秒，再连续执行 40 次操作；心跳周期 25 ms。输出记录实际图形 API、控件实例数量、进度更新次数、心跳延迟和 QML 警告。该脚本是评估工具，没有提供真实取消/下载操作，不能作为正式下载器发布。

## 验证边界

本机环境为 Windows、Python 3.12.10、PySide6 6.10.2、Direct3D 11。结果见 [原始 JSON](evidence/UAV-001-qt-2026-10-10.json)。

最终 7 个场景全部正常退出，无 QML 警告：1000 行的缩放/移动/主题/最大化恢复/滚动，200 行缩放，24 张图片卡片缩放。各场景最大心跳延迟为 19.37–25.29 ms，P95 为 9.14–17.35 ms；任务行实例峰值 11–13。原型阶段没有修改生产入口或打包依赖，也没有重新生成正式 Browser EXE；当前 dist 文件仍是上一轮 Tk 版本。

本原型的控件、主题和业务复杂度低于完整 Browser/Watcher，因此不能把与旧界面的延迟比值当作框架性能倍数。自动化检查覆盖事件循环响应及窗口操作，未包含实际下载/字幕 CPU 竞争、原生手拖事件序列、物理多 DPI 显示器和用户看到的横向断层。主题操作只切换原型配色，不等同于现有完整应用的主题重建。

开发中曾遇到退出时访问冲突，已调整为停止定时器、关闭窗口、在 Python 模型仍存活时显式销毁 QML 引擎，并禁止退出期间 delegate 销毁回写窗口计数。最终场景必须全部以退出码 0 完成，不能只依据生成了 JSON 判定成功。

## 生产迁移必须保留的行为

1. 先把 `DownloadManager`/`DownloadItem`/任务状态从 `apps/browse.py` 提取到不依赖 Tk 的核心模块，保留原入口兼容导出及测试；定义不可变状态快照和命令接口，避免 QML 直接操作后台线程对象。
2. Qt 任务页接入真实队列：新增、取消、重试、移除、清空、保存、恢复；不能把原型中的模拟进度和禁用按钮带入正式版本。下载状态与字幕状态错误需沿用已有语义，暂停属于 UAV-002，不能伪装已经支持。
3. 迁移站点选择、分类、分页/搜索、缩略图缓存、选择批量下载、下载目标、代理/Cloudflare、多语言和字幕设置。大列表按视口创建控件，进度事件合并后发布到 GUI 线程。
4. Watcher 复用 Qt 组件和核心命令接口，保留监控/排程/持久化行为，避免维护两套互相冲突的状态机。
5. 按功能清单完成集成回归、真实下载/字幕负载测试及 Windows EXE 打包，再切换正式入口。旧界面保留到验收完成，不能用功能较少的新界面覆盖它来宣称修复。

## 续修：共用核心与生产数据模型

2026-10-10 已完成迁移清单第 1 项的核心解耦：下载/字幕管理器及状态类型移至 [core/task_queue.py](../../src/uav_downloader/core/task_queue.py)，Browser 保留原类型与帮助函数的兼容导入。字幕错误格式化移至 [subtitles/errors.py](../../src/uav_downloader/subtitles/errors.py)，UI 保留包装函数。独立子进程验证核心导入不会加载 tkinter、CustomTkinter 或 PySide6。

新增锁内生成的不可变 `DownloadSnapshot` 与 `snapshot_items()`，以及 [Qt 下载列表模型](../../src/uav_downloader/ui/qt/task_model.py)。进度变化只通知变化的行/字段；普通新增、删除任务保留其他任务的持久模型索引，不重置整个列表。旧下载/字幕/保存回归保持通过；测试注入点调整到实现所属的 core 模块。

测量原型现在使用这个生产模型和真实 DownloadManager 的快照，只有进度数据为模拟值，不执行网络下载。1000 行持续更新时仍只创建 11 个行控件，缩放诊断最大心跳延迟 25.13 ms，P95 17.37 ms；该结果仍属于合成负载。全量带 Qt 依赖测试 **662 passed**。不含 PySide6 的环境会跳过可选 Qt 模型测试，因此后续 Qt 迁移必须显式安装并执行它们。

**下一未完成项**：命令适配层与真实 Qt 任务页的新增/取消/重试/保存/关闭流程；随后迁移浏览与设置、Watcher。当前未切换正式入口，dist EXE 不包含本次核心提取后的重新构建，UAV-001 仍为 `IN_PROGRESS`。

## 续修：可操作的 Qt 任务工作区

2026-10-10 已实现上述任务命令适配层与真实任务页：

- [TaskService](../../src/uav_downloader/core/task_service.py)：后台串行处理加载、入队、重试、移除、取消、清空、保存及关闭屏障；慢磁盘、取消和清理不在 GUI 线程执行。复用原下载管理器和串行 CSV 写入器。
- [TaskController](../../src/uav_downloader/ui/qt/task_controller.py)：GUI 定时读取不可变快照和命令 Future；关闭立即禁止新命令，等待之前命令及最终保存。10 秒未完成或保存失败时由用户选择继续等待/重试或明确放弃退出。
- [Tasks.qml](../../src/uav_downloader/ui/qt/Tasks.qml)：真实 URL 入队、目录输入、任务列表、重试/重启、移除、取消全部、清空确认、保存、错误提示及关闭流程。
- [可选入口](../../src/uav_downloader/apps/qt_tasks.py)：`python -m uav_downloader.apps.qt_tasks`，尚未替换 Browser/Watcher 正式入口。

已在本机安装可选 Qt extra，源码开发环境可运行：

```powershell
# 首次开发环境还需按贡献指南安装 requirements.txt。
uv pip install --python ./.venv/Scripts/python.exe -e ".[qt]"
& ./.venv/Scripts/python.exe -m uav_downloader.apps.qt_tasks --queue "$env:LOCALAPPDATA/UAV-Qt-Evaluation/queue.csv" --dest "D:/Downloads/UAV"
```

此入口使用显式队列路径；请勿与旧界面同时打开同一 CSV（当前持久化器没有跨进程互斥）。它可以执行真实下载，字幕偏好等后端配置沿用已有配置；目前只接受独立视频 URL，浏览/搜索、完整设置、多语言控件及 Watcher 界面仍待迁移，不能把它作为功能完整的新 Browser 发布。

验证：带 PySide6 6.10.2 的完整测试 **668 passed in 12.77s**；新增测试覆盖后台慢取消、命令顺序、关闭禁止新增、保存失败重试、恢复状态、失败任务重试、清空落盘、关闭超时与显式放弃。独立 GUI [集成脚本](../../tools/manual/check_qt_tasks.py) 在临时配置下，使用伪造媒体 Job 驱动真实任务状态机，完成“入队 → 未完成 → 重试 → 已下载 → 保存 → 关闭 → 从 CSV 恢复已下载”，退出码 0、无 QML 警告。该检查没有连接真实网站或下载媒体，不能当作站点端到端测试。

```powershell
& ./.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --output "$env:TEMP/uav-qt-task-integration.json"
```

下一未完成项已推进到站点浏览/搜索/分页与完整设置迁移，随后是 Watcher、打包和原始环境视觉验收。生产入口仍未切换，UAV-001 保持进行中。

建议的验收目标：指定机器上 200/1000 条任务和持续进度更新时，普通交互心跳 P95 小于 50 ms，不出现超过 200 ms 的持续应用层阻塞；原生缩放/移动、最大化恢复、物理 DPI 切换没有可复现残影或横向断层。该目标是待执行的项目标准，不代表当前完整应用已达标。
