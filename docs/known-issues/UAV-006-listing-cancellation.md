# UAV-006：取消或清空后列表抓取继续入队

状态：`DONE`。优先级：P1。依赖：无。范围：Browser 列表 URL 批量抓取、队列入队、取消/全部清除/关闭。执行者：Codex，2026-10-23，分支 `codex/fix-uav-006`，业务基线 `9a9d175`。先确认兼容 Tk 取消竞争、共享清空误删新记录及旧 UI 回调 3 条基线失败，再补同 URL 交接的 4 条失败回归，修复后 290 项相关测试通过。[最终证据](evidence/UAV-006-listing-cancellation-2026-10-23.json)。

现已接入共享 `ListingRequest`，在启动线程前登记上下文、全部操作停止请求、完成后释放登记；兼容列表通过 `enqueue_listing_video` 的同一锁校验代次/停止信号并保留批次选项。共享 `clear_all` 将作废和记录清空放入同一临界区，清理留在锁外。同 URL 新记录等待旧实例及所有清理请求完成后派发；旧完成/进度回调按 epoch 和已有 job_id 校验归属，不改写新记录。完整停止原因、所有网络/进程回收及 UI 过渡态仍由 UAV-008 完成。以下历史定位保留。

首次阶段验证为 204 项通过（7.62 秒），[阶段证据](evidence/UAV-006-listing-progress-2026-10-23.json)中的同 URL 未完成探针保留作历史，已由本次新增失败→通过回归闭环，不改写旧记录。53 页测试改用真实管理器，验证所有 53 项已派发或排队，保留 32 并发上限。

2026-10-21：正式 Qt 的 `ListingPool`、`TaskService` 和 `enqueue_listing_video()` 已有停止事件、代次及锁内校验。当前相关 36 项组合回归通过，其中包括迟到列表响应、取消/清空/关闭与竞争边界，不把历史 Tk 故障说成 Qt 本轮仍复现。任务保持 OPEN 的原因是旧 Tk 兼容路径及专项完整验收尚未闭环；实施前先核对保留范围，复用现有协议，不重新写一套 Qt 入队机制。见[诊断与回归说明](evidence/2026-10-21-audit.md)。

**问题与定位**

以下描述对应历史旧 Tk 路径：列表抓取线程只检查 `_is_closing`，返回页面后直接添加并启动视频任务。管理器的 cancel epoch 只约束已有任务；旧生产者随后入队时获得新 epoch，因此取消或清空后仍会重新出现任务。当前 Qt 路径的不同实现和已通过边界见本文件更新记录。

- [browse.py](../../src/uav_downloader/apps/browse.py)：`ModernApp._download_url`、`_download_all`、`_crawl_listing`、`_cancel_all`、`_clear_queue`、`_clear_saved_queue`、`_on_close`。
- 同文件：`DownloadManager.add_item`、`enqueue`、`cancel_all`、`clear_all`、`_cancel_epoch`。

**离线复现**

1. 伪造列表浏览器，让第一页 `fetch_page()` 在 Event 上等待；返回值为一个合法视频 URL，第二页为空。
2. 在后台运行 `_crawl_listing()`，在第一页请求已进入后调用 manager.clear_all()。
3. 释放请求，替换真正的下载启动方法仅记录 URL。基线重新出现记录并调用启动方法。
4. 对 cancel_all、关闭、连续两次清空分别构造同样的竞争窗口；另测试已经返回页面、正在遍历视频列表时发生取消。

**实施步骤**

以下用于尚未采用协议的兼容路径及剩余验收。正式 Qt 已有的生产者、串行发布和锁内 epoch 校验应直接复用，不按这些历史步骤重建第二套机制。

1. 为每次列表抓取登记带 generation/停止信号的生产者上下文，保留其状态直至线程退出。
2. 取消/清空时原子作废相关生产者，网络调用前后、页面循环和逐项遍历均检查停止信号。
3. 添加“验证生产者身份并添加/派发任务”的管理器原子入口；校验与入队在同一把锁内，不能先在 UI 侧检查再分别 add_item/enqueue。
4. clear_all 的作废生产者、清除旧记录和队列变更建立明确原子边界。清空之后用户显式启动的新生产者不受旧取消信号影响。
5. 页面返回后的状态栏回调也携带生产者身份，旧抓取不覆盖取消/新任务的状态提示。不要将语言切换的 build generation 当作唯一下载取消 generation。
6. 为 UAV-002 留出生产者暂停/恢复入口；本任务先完成取消协议，不单独增加暂停 UI。

**测试与验收**

扩展 [test_persistence.py](../../tests/test_persistence.py)，或新增 `tests/test_listing_cancellation.py` 管理离线抓取 fixtures。

- [x] cancel_all、clear_all、清除已保存队列和关闭后，旧生产者均不能添加或启动任务。
- [x] 取消发生在网络返回前、返回后、入队前/锁竞争期间，都不能绕过原子校验。
- [x] 多个列表生产者、空页、异常页及重复视频情况受控；不残留“正在抓取”的错误提示。
- [x] 清空后显式新建的生产者可以正常入队，旧回调不影响新状态。
- [x] 测试无真实网络、无无限循环、无遗留线程，并记录最终原子入队接口。

## 最终执行记录

共 290 项改动相关回归通过，0 failed/0 skipped，11.65 秒；其中 `test_listing_cancellation.py` 22 项，包含真实 TaskService actor、真实下载工作线程、旧任务阻塞与新任务等待、旧进度拒绝、新记录保存/重载。多个并行清理按上下文引用计数；工作者完成时若清理仍在执行，登记延迟完成而不是阻塞工作线程；最后一次清理结束后才释放旧槽位并派发新任务。重复旧完成回调不会移除或改写新实例，不阻塞其他 URL 的可用槽位。

接口：`enqueue_listing_video(video, dest, epoch, *, resolution='', filename_template='', not_before=None, cancel_check=None)`。支持旧三参数调用，停止回调必须快速非阻塞。新增内部 `_cleanup_inflight` / `_deferred_completions` 与既有 restart 门闩协作；008 继续扩展此协议，不再建第二套清理所有权。工作上下文绑定既有队列 `job_id`，不改变 CSV schema。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_listing_cancellation.py tests/test_listing_pool.py tests/test_pr56_regressions.py tests/test_task_service.py tests/test_persistence.py tests/test_subtitle_integration.py tests/test_download_workflow.py tests/test_slow_requeue.py tests/test_worker_limit.py tests/test_qt_v330_integration.py tests/test_ui_theme.py tests/test_browser_workflow_sizes.py tests/test_browser_selection.py tests/test_local_subtitles.py tests/test_qt_feature_parity.py tests/test_qt_i18n.py tests/test_qt_task_model.py tests/test_qt_v321_integration.py tests/test_queue_writer.py tests/test_storage_failures.py tests/test_task_queue_core.py -q --tb=short --timeout=20 --basetemp=build/uav006-final --junitxml=build/uav006-final.xml
```

按用户要求不运行无关全量测试，没有访问真实站点或构建新 EXE。网络请求/FFmpeg 等正在执行时的完整退出上限及“正在停止”状态由 UAV-008 单独验收，不随本任务关闭。

2026-10-14，UAV-001 Qt 迁移引入了可复用的 [ListingPool](../../src/uav_downloader/core/listing_pool.py) 和 `DownloadManager.enqueue_listing_video(video, dest, epoch)`：生产者带停止事件，页面请求返回后检查；TaskService 串行发布，管理器在锁内校验 epoch 并添加/派发。17 个离线参数化/竞争检查及 Qt 集成验证了取消、清空、关闭、锁竞争、重复页、新 epoch 与关闭时批次发布。旧 `ModernApp._crawl_listing` 尚未采用新接口，下载工作者退出/清理仍沿用现有生命周期，UAV-006 和 UAV-008 不因此标记完成。
