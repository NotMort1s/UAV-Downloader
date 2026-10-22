# UAV-008：取消、线程退出与清理时序

状态：`OPEN`。优先级：P1。完成前依赖：UAV-004、005。范围：Browser/Watcher/CLI 使用的下载停止、线程回收、子进程与缓存清理。证据：已离线复现进行中的 HLS 请求在取消后写入；清理竞争和退出延迟需补确定性测试。

**问题与定位**

2026-10-21：E04 在 `dad1a11` 再次离线复现请求已进入后取消，释放响应仍发布正式分片。当前 Qt 保存/关闭屏障、重排旧实例门闩及磁盘错误停机已存在，均应保留；这些局部保护不能替代工作者回收和发布边界。见[证据](evidence/2026-10-21-audit.json)，新增单任务停止入口由 UAV-022 消费本任务协议。

2026-10-14：UAV-012 已接入新版磁盘错误停止、慢速重排旧实例/阶段保护，以及 Qt 重复关闭幂等性；共享下载器仍缺完整的停止、工作线程回收、清理所有权协议，不能将本专项标为完成。

当前 `_scrape()` 的网络返回、限速和文件写入路径缺少停止检查；`cancel_download()` 调用线程池 shutdown 后立即清理目录。管理器还可能再次 cleanup_temp。停止请求、停止完成和数据清理混在一起，UI 先显示已取消时工作线程可能仍在执行。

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

执行记录：未开始；统一停止上下文尚未实现。
