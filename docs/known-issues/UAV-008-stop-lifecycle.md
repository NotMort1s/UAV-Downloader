# UAV-008：取消、线程退出与清理时序

状态：`IN_PROGRESS`。优先级：P1。完成前依赖：UAV-004、005（均已完成）；生产者前置 006 已完成。范围：Browser/Watcher/CLI 使用的下载停止、线程回收、子进程与缓存清理。执行者：Codex，2026-10-23；分支 `codex/fix-uav-008`，业务基线 `f972e15`。

首阶段已有 368 项改动相关测试通过（主组 318 项，传输调用方 50 项）。原实现的停止标记被启动重置、写完后仍发布、已停止仍移动/启动 FFmpeg、准备信号量等待等 5 条失败，追加的跨卷/合并读取后仍写入 2 条失败，以及直链探测后仍绑定缓存 1 条失败，均已由相关回归修正。最初 MissAV 门等待夹具未正确观测 Semaphore 的 `__enter__`，已改为真实持有门并等待工作者启动；不把夹具故障当作业务修复证据。详见[首阶段证据](evidence/UAV-008-stop-progress-2026-10-23.json)。

最新续修（父提交 `cf28f7b`）：已补管理器/独立下载器退出确认、执行器线程回收、FFmpeg 等待与目录保留、Watcher 解析取消及有界关闭、CLI Ctrl+C。最终相关组合 **416 passed，0 failed，0 skipped，13.73 秒**，详见[续修证据](evidence/UAV-008-retirement-progress-2026-10-23.json)。与先前 368/147/181 等范围重叠，不累加计数；网络完整时限、响应关闭、UI 和兼容 Tk 等剩余范围继续保持 `IN_PROGRESS`。

**已实现的部分**

- [x] `core/stop.py` 共享停止意图，区分 retry/pause/shutdown/cancel/storage-error；原 `_cancel_job` 布尔入口兼容，False/None 不再撤销已发出的停止。
- [x] 管理器准备信号量、MissAV 站点门使用最多 50 ms 的可停止等待；拿到许可后再次检查，停止不保留许可。
- [x] HLS、直链串行/Range 退避等待可被停止唤醒；解析工厂通过线程局部 scope 继承任务停止上下文，保持旧工厂签名。
- [x] HLS 写入并关闭 `.part` 后再检查停止，不发布迟到有效分片；同卷移动和 FFmpeg 启动前拒绝已停止工作。
- [x] 合并及跨卷复制在读写边界检查停止，读取中收到停止后的数据不继续写入；读写句柄先关闭，再清理工作目录。
- [x] 传输停止不再触发 cffi→requests 新回退；镜像重试/429 等待检查上下文，迟到响应在被拒绝时关闭；直链探测取消后不创建缓存/输出，不再预分配 Range 文件。
- [x] 存储失败的保留数据意图高于清理请求，关闭明确传递 shutdown；补齐取消覆盖此前暂停的语义。
- [x] 管理器执行 scope、工作线程登记和 `wait_stopped(timeout)` 接通真实退出确认；TaskService 有界关闭及超时重试，清理/重启完成不再阻塞工作者等待自身退出。
- [x] 独立 HLS/直链的执行 scope 覆盖实际下载；SupJav 外层 scope 覆盖整个来源回退。异步提交前预留活动引用，Future 取消亦释放；取消保留执行器句柄，确认完成时按同一时限 join 线程。CPython ThreadPoolExecutor 无有界 shutdown，使用其已拥有的 `_threads` 句柄，当前 Python 3.12.10 回归覆盖。
- [x] FFmpeg 在正常、失败及取消下先 wait/reap，再清空句柄、关闭日志及清理工作目录；kill/wait 失败时继续持有资源，由服务报告停止超时。真实 Python 子进程、受控 kill/wait 失败及真实 TaskService 槽位保留均已回归。已停止的合并也不再删除可恢复 `.part`。
- [x] Watcher 每次启动前登记独立停止上下文；解析阶段可取消，取消后不新启字幕或记入 seen；存储故障保持保留意图。WatcherService 关闭有界且可重试，正常退出保留部分数据。临时解析失败的正常重试分类仍由 020 完成。
- [x] CLI Ctrl+C 先传递停止再等待下载线程，取消返回 130、保留数据并恢复旧信号处理器；处理器只写入意图，由通知线程/检查边界转发，避免中断持锁线程后重入死锁。解析、线程池、正常退出码及持锁时收信号已回归；原生请求完整时限仍未完成。

**下一步必须完成，不能因本阶段通过而关闭任务**

历史关闭复核：当时工作区接入 `StopContext.activity()`、管理器线程登记及 TaskService 有界等待，新增 4 项受控回归并调整重启交接测试，相关组合 **147 passed，0 failed，0 skipped，3.72 秒**，XML 为 `build/closure-current-20261023-01.xml`，完整命令见[关闭复核](closure-review-2026-10-23.zh-CN.md)。该记录及首阶段证据保留，最新范围以上文 416 项为准。

1. 补齐所有 HTTP 响应在成功/失败/取消下的关闭，以及整个请求/响应体的绝对时限；正在执行的原生调用仍主要受既有超时约束，慢速持续响应尚未验收，不能宣称 50 ms 内结束网络或磁盘操作。
2. UI 明确 cancelling/pausing，真实回收前保留槽位/状态；同步五语言、筛选和恢复映射，明确展示服务停止超时及重试，不能只增加英文异常。
3. 兼容 Tk 的 Browser/Watcher 关闭等待仍需接通；核查字幕组件、模型准备和推理资源的取消回收，不把 Watcher 外层线程退出等同于其所有组件均已退出。
4. 扩展各入口准备、HTTP、合并/发布、字幕与关闭的完整时序矩阵；覆盖重复停止、失败收尾及无残留工作者/子进程。媒体内容有效性、直链跨重启恢复仍分别由 007/017、009 完成。

本轮最终命令（只测试改动相关范围）：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_downloader_retirement.py tests/test_console_stop_lifecycle.py tests/test_stop_acknowledgement.py tests/test_stop_lifecycle.py tests/test_speed_limiter.py tests/test_storage_failures.py tests/test_download_storage.py tests/test_supjav.py tests/test_crawler_naming.py tests/test_listing_cancellation.py tests/test_persistence.py tests/test_subtitle_integration.py tests/test_task_service.py tests/test_slow_requeue.py tests/test_listing_pool.py tests/test_nogui_cli.py tests/test_qt_entrypoints.py tests/test_web_queue.py tests/test_smalltool_categories.py tests/test_smalltool_dates.py tests/test_smalltool_monitoring.py tests/test_smalltool_output.py tests/test_smalltool_schedule.py tests/test_watcher_stop_lifecycle.py tests/test_watcher_service.py tests/test_watcher_storage_safety.py tests/test_watcher_scan_limits.py tests/test_qt_watcher_controller.py -q --tb=short --timeout=20 --basetemp=build/uav008-retirement-delivery-final --junitxml=build/uav008-retirement-delivery-final.xml
```

首次 CLI 基线测试因未捕获 KeyboardInterrupt 中止了 pytest，改好测试收尾后得到 2 条真实失败；两个 no-GUI 旧测试依赖先导入 `apps.browse`，改为可选属性补丁，消除测试顺序依赖。新增 FFmpeg/服务组合的前两次失败是裸对象夹具缺字段，修正后集成通过，不记为业务故障。详见续修证据中的 `fixture_notes`。

本阶段未访问真实站点、未跑无关全量测试、未构建新 EXE，也未合并到 `main`；`main` 已完成到 006。下文原问题和验收清单保留，尚不勾选整阶段门槛。

**问题与定位**

2026-10-21：E04 在 `dad1a11` 再次离线复现请求已进入后取消，释放响应仍发布正式分片。当前 Qt 保存/关闭屏障、重排旧实例门闩及磁盘错误停机已存在，均应保留；这些局部保护不能替代工作者回收和发布边界。见[证据](evidence/2026-10-21-audit.json)，新增单任务停止入口由 UAV-022 消费本任务协议。

2026-10-14：UAV-012 已接入新版磁盘错误停止、慢速重排旧实例/阶段保护，以及 Qt 重复关闭幂等性；共享下载器仍缺完整的停止、工作线程回收、清理所有权协议，不能将本专项标为完成。

历史基线中，`_scrape()` 的网络返回、限速和文件写入路径缺少停止检查；`cancel_download()` 调用线程池 shutdown 后立即清理目录，管理器还可能再次 cleanup_temp。当前已补上文列出的停止检查和所有权/回收保护；UI 仍可能先显示已取消，需按剩余清单接通真实过渡状态。

- [base.py](../../src/uav_downloader/sites/base.py)：`_scrape`、`_startCrawl`、`cancel_download`、`cleanup_temp`、`_remux_to_mp4`、`_cancellable_move`。
- [browse.py](../../src/uav_downloader/apps/browse.py)：`DownloadManager.cancel_all`、`remove_item`、`restart`、`_cancel_contexts`、`_complete_download`、`_run_download`、`ModernApp._on_close`。
- [watch.py](../../src/uav_downloader/apps/watch.py)：`SmallToolWorker.stop`、`cancel_active_download`、`_download_one`、`SmallToolApp._on_close`。
- [missav.py](../../src/uav_downloader/sites/missav.py)：站点分片信号量；[supjav.py](../../src/uav_downloader/sites/supjav.py)：Range worker 和重试循环；[headless.py](../../src/uav_downloader/cli/headless.py)：CLI 调用方。

**离线复现**

1. 伪造 `_http_get()`，让其等待 Event 后返回一个合法合成 TS 片段。
2. 在线程中调用 `_scrape()`，确认请求已经进入后执行 `cancel_download(cleanup=False)`。
3. 释放 HTTP 响应并回收线程。基线仍创建正式分片文件；正确行为是不再发布新有效分片。
4. 扩展到 cleanup=True：用事件记录写句柄关闭和 cleanup 调用顺序，避免依赖不同系统的文件删除行为。

**实施步骤**

1. 建立统一停止上下文，记录停止原因、请求事件、退出完成事件和最终清理策略。保留旧 `cancel_download(cleanup=...)` 的调用兼容；暂停/退出保留数据的语义供 UAV-002/009 使用。
2. 分离“发出请求”与“等待回收”。取消排队 Future、阻止新请求，令解析/读取/重试/限速/信号量等待在可控边界观察停止信号；设置有界网络等待，不能以显示已取消代替真实中断。
3. 文件发布前再检查任务身份与停止信号。进行中的必要收尾可以关闭句柄，但不能在停止完成之后继续写入/发布。
4. worker 全部退出、文件关闭和 ffmpeg 回收后，由唯一所有者执行必要清理；遵守 UAV-004 的缓存/输出锁。移除重复 cleanup，递归删除和 join 不在 GUI 线程执行。
5. 管理器在回收前保持 cancelling/pausing 和执行槽占用，防止同 URL/同目录的新实例与旧实例重叠。保持现有 restart 清理完成门闩及旧实例检查的保证。
6. 关闭流程先作废生产者（UAV-006），请求停止，再保存一致状态并回收资源；报告实际停止超时，不能直接销毁 UI 后留下不可观察的永久等待。
7. 对解析阶段尚未绑定 job 的情况提供停止传递或返回后拒绝继续；等待 `_prep_sem` 和站点信号量的任务也要能停止。

Python 的 `shutdown(wait=False, cancel_futures=True)` 只取消尚未开始的 Future，不终止运行线程：[官方语义](https://docs.python.org/3/library/concurrent.futures.html#concurrent.futures.Executor.shutdown)。本任务不能通过强杀 Python 线程实现。

**测试与验收**

扩展 [test_persistence.py](../../tests/test_persistence.py)、[test_subtitle_integration.py](../../tests/test_subtitle_integration.py)、[test_smalltool_monitoring.py](../../tests/test_smalltool_monitoring.py)、[test_supjav.py](../../tests/test_supjav.py)；新增停止时序测试。

- [ ] 准备、信号量等待、HTTP 返回、限速、重试、合并和发布各阶段均有停止用例。
- [ ] 停止完成前不清理仍被写入的缓存、不释放槽位、不启动同存储的新实例。
- [ ] 停止完成后无新请求、新文件写入、迟到成品发布或旧状态回写。
- [ ] cleanup=False 保留有效数据，cleanup=True 只在回收后清理当前任务拥有的数据。
- [ ] 取消/移除/重排/全部清除并发操作幂等，原有旧回调保护测试继续通过。
- [ ] Browser 与 Watcher 关闭保持响应；CLI 退出无遗留线程/ffmpeg；记录网络阶段的实际停止延迟上限与限制。
- [ ] 最终控制接口和资源所有权顺序已记录，供 UAV-002/007/009 使用。

执行记录：共享停止意图及部分安全边界已实现，368 项相关测试通过；退出确认、所有响应/进程/线程回收、UI 与关闭等待仍在进行，见顶部剩余清单。
