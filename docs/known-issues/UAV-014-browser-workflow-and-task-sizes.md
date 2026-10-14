# UAV-014：浏览操作、加载反馈与任务大小

- 状态：`DONE`
- 日期：2026-10-14
- 基线：`b257ee3`，已完成 UAV-013 的 Qt 主线
- 工作分支：`fix/browser-workflow-and-task-sizes`

## 已确认范围及实现

1. 浏览页移除与站内检索无关的网址输入；任务页提供可折叠的链接导入，明确“加入任务”和“添加并开始”。导入完成后收起空编辑区，通过链接启动时自动展开。主要站点及历史兼容入口说明保留；视频链接可排队，已适配列表页通过“添加并开始”抓取，误用排队按钮时提示对应操作，不做部分导入。
2. 浏览页分为检索、保存位置、加载/选择操作及分页。搜索框宽度受限，窄窗口自动换行；卡片高度适配视口。目录按钮明确为选择文件夹/打开下载目录；浏览和任务页共用目录，成功保存后再更新显示。目录用于新任务，已有任务保留其目的地。
3. 目录优先级为 GUI 显式启动路径、上次保存路径、默认 `download`。命令行 `--nogui` 默认值和 `-o/--output` 继续兼容。选择保存走原设置命令线程；失败保留原生效目录；打开目录走原后台校验及桌面接口，缺失时给出实际路径和创建时机说明。
4. 搜索、分类、站点显示与实际请求同步。站内搜索不伪装为之前分类；刷新保留当前条件和页码，失败可重试该请求，并保留最近结果。加载、成功、无结果、末页和失败有独立文案；加载时显示网站、页码、耗时及高对比度动画。筛选目录和封面另有加载提示。
5. 下载任务新增已保存字节、总字节、最终文件大小、数据类型、分片数及历史记录标记。MP4 使用成功写入计数，不读取预分配 `.part` 长度作为已下载量；未知总量仍更新速度和字节。HLS 按预期分片文件计已有缓存，加上新写入数据，不额外请求分片大小、不伪造精确总量。最终文件发布后在下载线程读取大小，进入字幕阶段继续保留。
6. 快照字段和 Qt 角色尾部追加，原选择角色编号不变；只通知变化角色，保留委托复用和刷新频率。来源切换、重新排队时重置大小；旧任务回调不能更新新上下文。CSV 保留原列并追加大小列，旧/无效字段按未知处理；重读显示“上次记录”，不将持久化数值作为实时磁盘测量。
7. 使用已有 Qt Basic 控件，针对加载图标和进度条设置对比色，四种语言有相应文案。未更换语言、GUI 架构或网络下载策略。

## 验证记录

- [x] 新增 10 个回归覆盖预分配、未知大小、缓存分片、来源/上下文、字幕与 CSV、旧字段、目录保存、64 位 Qt 角色、列表排队和浏览重试。
- [x] 完整测试 880 项通过，0 失败/错误/跳过。
- [x] 四语言 × 实际 DPR 1/2：浏览操作、渲染帧变化、目录保存与新进程恢复、命令行路径优先级。
- [x] 实际 MP4 Range、HLS/FFmpeg、不提供 Content-Length 的串行直链；最终大小与文件实测相等，MP4 校验和与输出解码通过。
- [x] 原 v3.1.4/v3.2.1 Browser/Watcher 四语言操作 88 项，两个早期关闭屏障及设置/链接启动回归。
- [x] 1000 行、四页切换及实际媒体压力验证；261 次操作，无停顿/QML 错误，心跳 P95 16.91 ms、最大 52.79 ms。此运行不截图。
- [x] 三个 Windows 构建、各 12 个 QML 资源与最终源码一致、ZIP CRC；PE 版本保持 3.2.1.0。
- [x] 三个构建 × 四语言启动/保存/退出，12 次均通过。

完整机器证据及 19 个修改源码/测试/验收工具的 Git blob 指纹见 [UAV-014 验收证据](evidence/UAV-014-workflow-2026-10-14.json)。八组界面验收及各自两次新进程重读合计 56 项；包含 24 个实际媒体输出。最终分类占位文案与搜索语义又以日语窄窗口及两个新进程复验。原设置/链接启动及配置重读合计 14 项。证据不包含用户配置、Cookie、代理凭据或个人临时目录。

复验入口：`tests/test_browser_workflow_sizes.py`、`tools/manual/check_browser_workflow.py`、`tools/manual/check_v314_features.py --include-v321`、`tools/manual/check_qt_early_close.py`、`tools/manual/check_settings_ui.py`、`tools/manual/check_qt_tasks.py` 和 `tools/manual/check_qt_executable.py`。

系统 DPR 为 2，使用 `QT_SCALE_FACTOR=0.5/1` 测得 DPR 1/2，没有改系统设置。站点列表、更新结果和文件夹选择结果使用隔离样例；目录保存与打开、下载内核、循环地址 HTTP、文件写入、FFmpeg、CSV、新进程重读和 Qt 事件/渲染均实际运行。文件夹选择的结果调用与正式对话框共用保存槽，没有宣称自动操作 Windows 原生文件夹选择器。

HLS 分片写入量和最终 MP4 大小可能不同；未完成时总大小保持未知。已有缓存统计不替代 UAV-007 的完整性核验；持久化大小不实现 UAV-009 的恢复。UAV-001 的原设备物理撕裂及其他既有问题继续按原任务维护。

本地验收产物：`dist/workflow-20261014`。旧 `dist/settings-20261014` 和 `dist/v3.2.1-qt` 保留；没有发布 GitHub Release。

## 修改位置与复验

- `ui/qt/Tasks.qml`、`BrowsePane.qml`、新 `DestinationBar.qml`、`TaskTransfer.qml`：导入入口、目录分区、加载文案/动画及任务数据展示。
- `ui/qt/browse_controller.py`、`settings_controller.py`、`task_model.py`：请求上下文、状态通知、目录保存及大小角色。
- `core/config.py`、`preferences.py`、`task_service.py`、`entrypoints/browse.py`、`apps/qt_tasks.py`：目录默认值/显式参数优先级及列表链接操作指引。
- `core/task_queue.py`、`sites/base.py`：线程内字节/分片及完成文件统计、持久化兼容。
- `i18n/qt_strings.py`、`tests/test_browser_workflow_sizes.py`、`tests/test_persistence.py` 和两个媒体验收工具：四语言与回归覆盖。

以上源码路径均相对于 `src/uav_downloader`，测试及工具路径相对于仓库根目录。修改提交到本地主线，工作分支保留；没有推送远程。

```powershell
.venv/Scripts/python.exe -m pytest tests -q --timeout=20
$env:QT_SCALE_FACTOR = '0.5'  # 当前 DPR-2 环境得到实际 DPR 1
.venv/Scripts/python.exe tools/manual/check_browser_workflow.py --language zh-Hans --output build/workflow-zh-Hans-100.json
$env:QT_SCALE_FACTOR = '1'
.venv/Scripts/python.exe tools/manual/check_browser_workflow.py --language zh-Hans --output build/workflow-zh-Hans-200.json
.venv/Scripts/python.exe tools/manual/check_qt_tasks.py --stress --real-media --small-window --language ja --output build/workflow-stress.json
```

启动检查通过 `tools/manual/check_qt_executable.py` 对 Browser、Watcher 及 portable Watcher 分别执行；各语言结果、文件大小、SHA-256 及资源核对记录见机器证据。下载检查使用循环地址样例，不代表四个外部网站此刻均可访问；原设备物理视觉验收沿用 UAV-001 的边界。
