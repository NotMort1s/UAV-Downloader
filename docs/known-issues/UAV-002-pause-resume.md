# UAV-002：下载任务暂停与继续

状态：`DONE`。优先级：P2，已确认需求。完成前依赖：UAV-005、006、007、008、009、010（间接依赖 004）。范围：Browser 任务操作，以及共享下载器对暂停所需的停止/恢复能力；不把 Watcher 的停止监控改名为暂停下载。

2026-10-23 最终验收：全局门禁、生产者安全边界、全部继续、延期恢复意图、队尾顺序、历史进度及持久化已完成。
相关 **535 passed / 0 failed / 0 skipped**，兼容 Tk 原生事件循环另 **2 passed**；五语言 Windows 原生界面
20 组窗口/主题场景、30 组逐阶段行内暂停/继续及两语言既有行几何检查通过。
原七项实施步骤和以下验收清单已对账，见[最终验收](UAV-002-final-acceptance-2026-10-23.zh-CN.md)、
[机器证据](evidence/UAV-002-final-2026-10-23.json)及[共享接口](pause-resume-contract.zh-CN.md)。
以下缺口和“尚未接入”描述属于各次历史阶段；本地字幕仍沿用 010 的会话任务边界。

2026-10-23 接续：前置 004～010 均已完成，009 的 441 项相关回归及五语言原生界面已闭环。
现有单项控制、真实回收和有效媒体恢复继续复用；下文旧基线中的 E01/E04、缺少入口与底层能力说明不再作为当前故障。
本轮重点补全局派发门禁、生产者安全边界、幂等全部继续、持久化与逐阶段/快速反向操作验收。
先复现“全部暂停后新增项仍启动”；未完成本卡其余门槛前仍保持 IN_PROGRESS。

2026-10-23 首阶段，分支 `codex/fix-uav-002`、基线 `45861f0`：新增回归在原实现
**8 failed / 2 passed**，确认空队列全部暂停后，手动/列表/本地字幕的新任务仍启动；
失败与取消记录可被误转暂停，取消记录可走继续入口。
现有管理器已加入全局派发门禁与 `dispatch_paused/wait_dispatch/resume_all`，
保护视频、字幕和调度定时器；单项继续在门禁关闭时进入等待，失败/取消/成功不被全部继续复活，
本地字幕保留原请求模式。相关 **136 passed / 0 failed / 0 skipped**，见[阶段证据](evidence/UAV-002-dispatch-progress-2026-10-23.json)。

**阶段边界**：这只是管理器 API；尚未把等待边界接入 ListingPool/FileImporter/兼容生产者，
也未接入服务命令、全局状态持久化、全部继续按钮/全局提示，以及暂停中立即继续的延期意图。
002 分支尚未合入 main，不能当作已完成或可发布版本；继续按本卡剩余门槛实施。

2026-10-23：随 [UAV-028](UAV-028-upstream-v3.3.0-integration.md) 接入管理器 pause/resume/pause_all、Qt 单项暂停/继续、全部暂停、暂停筛选及保存恢复，实际 QML 操作通过。下文描述的缺少接口是 3.2.1 历史基线；现在仍缺底层可靠停止、有效缓存及直链跨重启恢复，E01/E04 依旧复现。全局暂停门禁、生产者断点继续和逐阶段验收尚未完成，不能关闭本任务；既有验收清单保持待验。

2026-10-21：需求继续保留，按[后续计划](next-task-plan-2026-10-21.zh-CN.md)在停止与恢复依赖完成后实施；下次唯一主任务为 UAV-005。正式 Qt 的入口位于 `ui/qt/Tasks.qml`、`task_controller.py`，共享队列位于 `core/task_queue.py`；旧 UI 定位保留作追溯。单任务停止入口 UAV-022 与本任务共用协议，不重复建立暂停或取消机制。

**问题与定位**

当前 `_DownloadTask` 只有 cancelled；管理器无 pause/resume；“重新排队”会取消旧实例并清理文件，不能保留下载进度。源码确认功能缺失。

- [browse.py](../../src/uav_downloader/apps/browse.py)：`DownloadItem`、`_DownloadTask`、`DownloadManager`、`restart`、`_complete_download`、`_run_subtitle`、`_download_row_action`、`_build_download_tab`、`_build_dl_row`、`_update_dl_row`、`_download_all`、`_on_close`。
- [base.py](../../src/uav_downloader/sites/base.py)：`_prepareCrawl`、`_startCrawl`、`_mergeMp4Chunks`；[supjav.py](../../src/uav_downloader/sites/supjav.py)：直链下载；[engine.py](../../src/uav_downloader/subtitles/engine.py)：`SubtitleCancelled`、`cancel_check`。
- [locales.py](../../src/uav_downloader/i18n/locales.py)：按钮、阶段和状态文案；持久化沿用 UAV-010。

**目标行为**

| 阶段 | 暂停行为 | 继续行为 |
| --- | --- | --- |
| 等待 | 从可运行队列移除，立即标记 paused | 重新加入队尾，按原目的地执行 |
| 准备/下载 | 标记 pausing，停止新请求；等待旧实例退出 | 校验资源与缓存，只下载缺失内容 |
| 合并 | 终止本次合并，保留有效分片；标记 pausing 直到进程回收 | 重新合并，不重新下载完整分片 |
| 字幕准备/推理/翻译 | 在引擎支持的检查点停止；未退出前保持 pausing | 复用已验证输出，必要时重做未完成阶段，并显示说明 |
| 已暂停 | 重复暂停无副作用 | 旧实例完全退出后只启动一次 |
| 成功/失败/已取消 | 暂停不可用；失败/取消用重试入口 | 不与“继续暂停任务”混用 |

“全部暂停”关闭自动派发，已有列表生产者停在安全边界；此时手动新增项也保持等待，不自动运行。“全部继续”打开派发，恢复 paused 任务及生产者；单项继续在全局暂停时只解除该项暂停并等待派发，界面应明确提示。可调整这套产品默认，但须在任务中记录决定并提供对应测试。

**实施步骤**

1. 复用 UAV-008 的停止协议，区分暂停、显式取消和程序退出等原因；不要直接用会清理缓存的 cancel_download 模拟暂停。
2. 建立与显示文案分离的内部状态与受锁保护的转移方法，下载阶段和字幕结果独立。至少覆盖 queued/preparing/downloading/merging/pausing/paused/cancelling/cancelled/failed/completed。
3. 对调度队列、运行实例、字幕队列和列表生产者统一管理；暂停中的任务仍占原槽位，直到 worker/future/文件句柄/子进程已回收。
4. 提供幂等的 pause/resume/pause_all/resume_all；快速交替操作通过任务实例身份及 generation 防止旧回调复活任务。继续复用原目的地和选择的媒体身份，不能悄然切清晰度。
5. 持久化 paused、阶段和恢复信息。重启保持暂停；未完成的停止过程按实际文件和记录恢复成安全状态，不自动派发。修改 `_download_all` 避免意外启动暂停项。
6. HLS 总进度按“有效分片/完整播放列表”计算；直链按已验证区间字节计算，已下载进度不因重建实例归零。合并与字幕单独显示阶段进度。
7. 增加单项暂停/继续和全部暂停/继续按钮、可用条件及所有现有语言文案；取消、重试和清除按钮保持明确语义。

**离线复现与回归设计**

使用伪造任务将执行停在准备、HTTP 读取、限速、重试、合并、字幕回调处。先在现有实现上建立缺少暂停行为的失败测试，再逐阶段验证目标行为。用 Event/Barrier 控制暂停→继续→取消顺序，不靠随机 sleep 猜测竞争窗口。

扩展 [test_persistence.py](../../tests/test_persistence.py)、[test_subtitle_integration.py](../../tests/test_subtitle_integration.py)、[test_locales.py](../../tests/test_locales.py)，新增任务状态机行为测试；复用 007/009 的媒体恢复 fixture。

**验收清单**

- [x] 原“没有暂停/继续入口”的缺口已关闭：管理器与正式 Qt 单项暂停/继续、全部暂停及筛选接入；排队项实际操作通过。底层可靠性仍按以下清单验收。
- [x] 排队、准备、HLS、直链、合并、字幕阶段均有暂停/继续用例；无法立刻中断的阶段明确保持 pausing。
- [x] 暂停完成后不再发请求、写文件或占执行槽；有资格运行的其他任务按并发上限推进。
- [x] 快速连续点击不会重复启动、提前释放槽位、覆盖新状态或删除有效缓存。
- [x] 继续仅补缺失内容；完成文件与一次性下载的受控样本一致。
- [x] 全部暂停涵盖列表生产者和新增任务；全部继续不复活失败、取消或成功记录。
- [x] 暂停状态及进度重启后保留，按钮和字幕状态一致；所有语言有对应文案。
- [x] Browser 实机确认各阶段操作反馈；Watcher/CLI 共用下载行为回归通过。此处为 Windows 原生自动鼠标操作和受控阶段用例，非 001 原设备物理撕裂或真实站点/模型验收。

执行记录：2026-10-23，Codex，分支 `codex/fix-uav-002`；完整实现、命令、兼容边界和原卡对账见最终验收。未重建 EXE、推送或发布。
