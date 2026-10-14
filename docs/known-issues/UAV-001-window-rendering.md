# UAV-001：缩放与拖动时画面异常

状态：`IN_PROGRESS`。优先级：优先处理，视觉影响待实机定级。依赖：UAV-011（正式迁移的功能保留验收）；修改持久化调度时与 UAV-010 对齐。范围：Browser、Watcher 的窗口布局与 GUI 调度。

2026-10-14 最新功能修复：[UAV-011](UAV-011-feature-migration-parity.md) 的 FP-001～013 已完成，功能保留前置条件满足；746 项回归及新版构建记录见 [v3.1.4 补齐与验收](../v3.1.4-feature-restoration-2026-10-14.zh-CN.md)。原成果 `b79593d` 和首次核验仍保留；v3.2.1 后续接入列为 UAV-012。物理视觉验收仍未完成，因此 UAV-001 不关闭。

2026-10-14 最新续修：正式 Browser/Watcher 入口及打包已迁移到 Qt Quick，保留 Python 下载/字幕核心、CLI、诊断、既有队列迁移及独立 Watcher 状态。已生成 `dist/UAV_Browser.exe`、`dist/UAV_Watcher.exe` 和 Watcher 便携包，三个构建均通过四语言启动、保存与关闭检查。完整回归 **727 passed**；真实媒体、字幕推理和 Windows 原生移动/缩放联合检查通过。当前机器仅一个物理显示器，仍不能认定用户报告的撕裂完全消失；最新证据与待验收项见 [正式入口与构建记录](UAV-001-qt-evaluation.md)。以下较早记录保留为修复历史。

2026-10-10 路线更新：用户授权自主选择方案后，已实现 PySide6/Qt Quick 可运行对照原型；7 个最终场景以退出码 0 完成。1000 条任务持续更新时只创建 11–13 个任务行控件，诊断最大心跳延迟约 19–25 ms。选择 Qt Quick 作为生产界面迁移候选，Python 核心保留。原型尚未接入真实下载，正式入口未切换，不能认定 UAV-001 已解决。代码、命令、证据和功能保留清单见 [Qt 架构验证](UAV-001-qt-evaluation.md)。

**问题与证据**

2026-10-12：Qt 工作区已增加四站浏览、选择下载和主要设置，进度通知按连续行合并，隐藏任务页停止刷新。完整回归 680 项通过；隔离截图的 1000 任务压力测试在 200% DPI、Direct3D 11 下通过。已新增独立 Qt 预览 EXE 的构建和启动检查，不替换正式 Browser/Watcher；完整功能迁移及原生拖拽/多屏视觉验收仍未完成。详情见 [最新 Qt 续修记录](UAV-001-qt-evaluation.md)。

2026-10-10 Qt 任务工作区续修：已接入真实入队、重试、移除、取消、清空、保存、恢复和关闭流程。磁盘与取消操作由后台命令服务串行执行；完整回归 668 项通过，离线 GUI 状态机集成检查通过。可选启动命令及尚缺的浏览/设置/Watcher 功能见 [Qt 迁移记录](UAV-001-qt-evaluation.md)。正式入口暂未切换。

2026-10-10 续修：已将 DownloadManager 提取到无 GUI 依赖的 core 模块，并实现 Qt 差量列表模型、锁内不可变快照及新增/删除任务的索引保持。带 Qt 的完整回归为 662 项通过；真实下载命令接入与完整 UI 迁移仍在进行，见 [Qt 验证与续修记录](UAV-001-qt-evaluation.md)。

用户报告缩放、拖动时图像撕裂。源码确认 Browser 跨列数阈值会整批重建卡片；Watcher 只有位置变化时也会配置设置区高度。尚未复现实际动态画面，不能将重绘负担直接认定为撕裂根因。Browser 的纯位置移动本身不会触发整批卡片重建，下载行也已有差量更新。

定位：

- [browse.py](../../src/uav_downloader/apps/browse.py)：`ModernApp._on_root_resize`、`_apply_responsive_grid`、`_refresh_grid`、`_load_thumb_async`、`_autosave_downloads`、`_ui`、`_on_close`。
- [watch.py](../../src/uav_downloader/apps/watch.py)：`SmallToolApp._on_root_resize`、`_reflow_category_grid`、`_refresh_progress`。
- [theme.py](../../src/uav_downloader/ui/theme.py)：`browse_columns_for_width`、`category_columns_for_width`。

**复现与测量**

1. 使用合成标题和本地占位图片填充 Browser 卡片，禁止后台真实站点抓取；准备空队列及接近 200 个可见任务两种情况。
2. 在逻辑宽度 1080、1500 附近反复调整 Browser 窗口；记录卡片对象创建/销毁次数、缩略图提交次数、布局耗时和滚动位置。
3. Watcher 以相同 width/height、不同 x/y 的两个根 Configure 事件调用处理器；基线观察到两次设置区高度配置。该用例证明重复配置，不证明实际画面撕裂。
4. Windows 实机录制缩放、同屏拖动、跨 DPI 显示器拖动、最大化/恢复；同步记录 Python/Tk/CustomTkinter 版本、分辨率、DPI、主题和负载。分类记录闪烁、残影、卡顿或真实横向撕裂。

**修复步骤**

1. 分别保存最后的逻辑尺寸、缩放比例、目标列数和已应用列数。位置变化不做应用层布局；DPI 改变仍需更新。
2. 将 Browser 卡片放到可以原位 `grid_configure` 的容器中。列数变化只重排现有卡片，不重新加载相同缩略图；数据更新才增删控件。维护选择状态、图片引用、点击绑定和滚动位置。
3. 合并连续尺寸事件，采用有界节流/尾随防抖保证最后一次尺寸一定应用；卡片文本换行宽度也按实际可用宽度更新。
4. Watcher 只在目标设置区高度变化时 configure；复用已有分类控件。进度轮询仅更新实际变化的字段。
5. 将 CSV flush/fsync 移至串行后台写入器。主线程制作不可变快照；保存携带修订号，旧快照不能在清空/新保存后覆盖新状态。关闭时完成最后快照写入且不能阻塞 GUI 等待无界时间。
6. 根据测量决定是否需要统一 worker→UI 队列；如采用，保留 build/grid generation 和关闭保护，按批处理缩略图/状态。不要把现有 `.after()` 调度笼统描述成后台直接操作控件。
7. 如果减少重绘后仍能复现，用最小 Tk/CustomTkinter 窗口对照实际打包依赖继续定位。不要直接切换 GUI 框架、强制循环 `update()` 或套用未经验证的窗口样式。

**测试与验收**

扩展 [test_ui_theme.py](../../tests/test_ui_theme.py)，可新增独立布局行为测试；后台保存顺序补入 [test_persistence.py](../../tests/test_persistence.py)。

- [x] 纯位置移动不创建/销毁卡片，也不重复配置未变化的设置区尺寸（事件级回归测试通过）。
- [ ] 跨列数阈值保留卡片对象、图片、选择状态和有效滚动位置；同列数缩放不会裁切标题/按钮。
- [x] 最终布局与最终尺寸一致；快速切页、切语言、切主题和关闭时旧图片回调不污染界面（尺寸冒烟及 generation/关闭保护回归通过；实际连续操作视觉验收另列）。
- [x] 慢磁盘保存不占用 GUI 回调执行时间；旧快照不会恢复已清除的任务，最后保存不会静默丢失（串行发布、慢 fsync/replace、失败与关闭回归通过；用户明确放弃最后保存的情况除外）。
- [ ] 实机覆盖 Browser/Watcher、浅深主题、100/125/150/200% DPI、同屏/跨屏、空闲/下载/字幕负载和最大化/恢复；记录修改前后现象及事件延迟数据。
- [ ] 用户报告的视觉异常在可复现环境中消失；若设备条件不足，保留该验收项未完成并记录缺失条件。

**执行记录：2026-10-08，Codex，未提交**

已实现代码修复并完成离线回归，状态仍为 `IN_PROGRESS`。跨阈值保留卡片、图片和选择状态，滚动恢复与标题几何检查通过；标题/按钮实际视觉、原生拖拽和完整负载矩阵仍待验收，不将整个第二项提前勾选。测试脚本仍测得明显事件延迟，不能认定用户报告的动态异常已经消失。

- Browser：80 ms 合并布局事件，卡片原位重排，按视口调整标题和等比例图片；只有位置变化时跳过布局。后台通过队列提交 UI 回调，主线程每批最多 32 项或约 8 ms 后让出事件循环（单个回调本身不可抢占）；保留页面、语言构建代次及关闭保护。隐藏下载页暂不构建/更新下载行。
- Watcher：仅尺寸/缩放变化时处理布局，仅值变化时更新设置区高度、进度和状态控件。
- 持久化：`DownloadManager.snapshot_csv()` 在锁内生成不可变快照；`QueueSnapshotWriter` 串行合并保存，磁盘 flush/fsync/replace 全在后台执行。关闭时异步等待最后一次发布，错误或超过 10 秒提供重试/放弃提示，文案覆盖四种语言。
- 新增文件：[rendering.py](../../src/uav_downloader/ui/rendering.py)、[queue_store.py](../../src/uav_downloader/core/queue_store.py)、[布局回归](../../tests/test_window_rendering.py)、[保存回归](../../tests/test_queue_writer.py)、[离线 GUI 检查脚本](../../tools/manual/check_window_rendering.py)。另修改 Browser、Watcher 和多语言文案。
- 验证：Python 3.12.10 全量 **657 passed**（新增 20 项），最终 Browser 离线 GUI 检查 6 帧通过；详细命令、环境、结果和剩余验收见 [UAV-001 验证记录](UAV-001-validation.md)。

**与后续任务的接口约定**

2026-10-14 后续进展：Qt 浏览功能、目录选择、批量操作和更新界面已保留，完整回归 **723 passed**。真实回环 MP4/HLS 下载、FFmpeg 合成/解码及 8 线程计算负载下，1000 行窗口检查通过（最大延迟 44.87 ms）。详情见 [最新 Qt 记录](UAV-001-qt-evaluation.md)；正式入口、实际字幕与原生/跨屏视觉验收仍未完成。

2026-10-14 续修：Qt 工作区已接入真实 Watcher 核心、四种语言、Cloudflare 编辑与多服务关闭屏障，完整回归 **698 passed**。四语言小窗口合成压力检查全部通过，但仍不能证明物理屏幕撕裂已消失。当前完整功能迁移和视觉验收缺项见 [最新 Qt 记录](UAV-001-qt-evaluation.md)，状态继续保持 `IN_PROGRESS`。

CSV 字段和恢复语义保持原样，UAV-010 尚未解决。UAV-010 应扩展 `snapshot_csv()`/`load_csv()`，沿用后台写入器；GUI 不再调用同步 `save_csv()`。已有同步接口保留给测试和非 GUI 调用者，不应与同一路径的后台写入并发使用。

写入器保证同一实例按修订顺序发布；新快照到来时，尚未发布的旧快照尽量跳过。已经进入 `os.replace` 的旧写入可能先完成，但新写入会随后发布，旧写入不会反向覆盖已发布的新快照。只有最终 Future 成功才代表状态已落盘；该机制不提供跨进程互斥，也不解决 UAV-006 的迟到入队或 UAV-008 的工作线程退出时序。

**续修记录：2026-10-09，Codex，未提交**

用户确认闪烁/残影、横向断层和卡顿均出现过。新增 [ScrollableFrame](../../src/uav_downloader/ui/scrolling.py)，用于 Browser/Watcher 的滚动区域：仅抑制各滚动条画布在 `_draw()` 内强制执行的 `update_idletasks()`，由正常 Tk 主循环完成绘制，避免在布局中递归处理整个窗口的闲置事件。不修改全局 Tk/CustomTkinter 类、不禁用绘制、不强制窗口样式。

真实 CTk 滚动条绘制路径的离线回归验证了“仍更新滑块位置和颜色，但不重入布局”，兼容检查覆盖 CustomTkinter 5.2.2/6.0.0。全量 **658 passed**。普通 Browser 缩放诊断最大心跳延迟由本轮修复前约 1725 ms 降至约 437 ms；不是严格性能基准，也仍未达到流畅验收。

检查脚本增加 `--scenario resize|move|theme|dpi` 和 `--download-tab`，排除初次心跳中的启动等待，等待几何稳定后采样；保存各场景操作耗时和事件延迟。已补测 200 条下载行全部构建的情况，仍有约 2 秒停顿；Watcher 布局、主题和程序化 DPI 更新也仍有明显延迟。因此继续保留 `IN_PROGRESS`，不能仅凭代码优化关闭任务。完整数据与下一步定位入口见 [验证记录](UAV-001-validation.md)。
