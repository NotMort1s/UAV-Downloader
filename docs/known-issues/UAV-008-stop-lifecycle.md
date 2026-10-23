# UAV-008：取消、线程退出与清理时序

状态：`DONE`。优先级：P1。完成前依赖：UAV-004、005、006 均已完成。范围：Browser/Watcher/CLI 使用的下载停止、线程回收、子进程与缓存清理。执行者：Codex，2026-10-23；分支 `codex/fix-uav-008`，业务基线 `f972e15`。最终 **962 项相关测试通过，0 failed/0 skipped**；7 项实施步骤和 7 项验收门槛已逐项对账，见[最终验收](UAV-008-final-acceptance-2026-10-23.zh-CN.md)和[机器证据](evidence/UAV-008-final-acceptance-2026-10-23.json)。下面各阶段的 IN_PROGRESS/剩余清单均保留为历史，当前状态以上述最终验收为准。

首阶段已有 368 项改动相关测试通过（主组 318 项，传输调用方 50 项）。原实现的停止标记被启动重置、写完后仍发布、已停止仍移动/启动 FFmpeg、准备信号量等待等 5 条失败，追加的跨卷/合并读取后仍写入 2 条失败，以及直链探测后仍绑定缓存 1 条失败，均已由相关回归修正。最初 MissAV 门等待夹具未正确观测 Semaphore 的 `__enter__`，已改为真实持有门并等待工作者启动；不把夹具故障当作业务修复证据。详见[首阶段证据](evidence/UAV-008-stop-progress-2026-10-23.json)。

退出回收续修（父提交 `cf28f7b`，交付提交 `8ef2ed8`）：已补管理器/独立下载器退出确认、执行器线程回收、FFmpeg 等待与目录保留、Watcher 解析取消及有界关闭、CLI Ctrl+C。当时相关组合 **416 passed，0 failed，0 skipped，13.73 秒**，详见[回收证据](evidence/UAV-008-retirement-progress-2026-10-23.json)。原记录保留，不与后续数量累加。

网络续修（父提交 `8ef2ed8`，交付 `9a4e056`）：新增共享 `core/http.py`，补齐已连接 Requests 请求的停止/完整时限、响应关闭、curl 缓冲回调、直链并发同伴停止及封面原子发布；站点解析与保留的 URL 适配器均已接入。当时 **538 passed，0 failed，0 skipped，23.63 秒**，其中 48 项网络专项，见[网络证据及完整命令](evidence/UAV-008-network-progress-2026-10-23.json)。

最新界面续修（父提交 `9a4e056`）：接通取消中/暂停中/停止中/重新排队中过渡状态，五语言提示、筛选、CSV 恢复和关闭重试。**614 项相关测试通过，0 failed/0 skipped，30.36 秒**；实际 QML 五语言 × 两种 DPR 的 **10 组、70 项检查、40 个布局场景、110 次连续状态切换**通过，见[界面续修证据与命令](evidence/UAV-008-presentation-progress-2026-10-23.json)。测试数量与旧阶段重叠，不累加；兼容 Tk 关闭、字幕资源回收及全入口验收仍未完成，保持 `IN_PROGRESS`。

**已实现的部分**

最新模型/清理阶段（业务父提交 `b2a5d97`，包含此前尚未提交的发布改动）：模型激活在替换后观察到停止会回滚，回滚失败保留 `.previous` 并在下次恢复；Whisper 激活失败不再先删除旧目录，支持已验证备份恢复。四条模型锁等待路径可停止；管理器不再重复清理，签名兼容不会吞掉内部 TypeError 后默认清理/二次调用。相关组合 **956 passed、0 failed、0 skipped，39.19 秒**，含新增模型/清理 21 项，见[证据及命令](evidence/UAV-008-activation-2026-10-23.json)。下方 935/930 等是此前阶段，不累加。共享接口和回收顺序见[停止协议](stop-lifecycle-contract.zh-CN.md)；最终跨入口审计仍待完成。

发布边界阶段历史（父提交 `b2a5d97`，当时改动尚未提交）：字幕原子写入在刷新/关闭后、替换前再次检查停止；字幕复制按块检查，独立翻译和生成入口传递取消上下文；模型标记完成及激活前检查停止。新增 5 个受控用例在原实现失败、当前实现通过；当时相关组合 **935 passed、0 failed、0 skipped，38.155 秒**，见[发布边界证据](evidence/UAV-008-publication-2026-10-23.json)。该阶段不代替后续模型备份/回滚、重复清理与全入口验收；当时关闭复核只核验既有 XML 并同步文档，没有重复运行测试。

最新翻译回收阶段（父提交 `22428b4`）：本地翻译 multiprocessing 回收失败时继续保留所属字幕工作者、进程句柄和 IPC，直到真实 join/退出；外部 LLM POST 接入共享网络停止和完整响应时限，保留连接/读取超时、代理、大小限制及重试契约。主组合 **929 passed，37.85 秒**，另补真实 spawn 子进程回收 **1 passed**，共 **930 个不重复相关用例，0 failed/0 skipped**，见[翻译回收证据及命令](evidence/UAV-008-translation-retirement-2026-10-23.json)。此前测试数量不累加。仍需模型/字幕最终发布边界与全入口审计，008 继续 IN_PROGRESS。

最新字幕资源阶段（父提交 `85a9fad`）：组件下载接入共享网络控制，原生音频/VAD/Reazon 助手启动前检查停止，取消/超时/失败先回收子进程再释放日志和工作目录。**837 项相关回归通过，0 failed/0 skipped，35.24 秒**，含真实子进程及 HTTP/HTTPS 慢速组件下载，见[字幕资源证据与命令](evidence/UAV-008-subtitle-resources-2026-10-23.json)。本次不代表全部字幕资源生命周期已完成：本地翻译 multiprocessing 子进程回收失败后的所有权、外部 LLM 请求及模型准备/发布边界仍需处理。

最新兼容关闭阶段（父提交 `47adc47`）：Browser/Watcher 的慢取消、真实退出等待及最终写入移至后台，Tk 主线程只读取控件、轮询和提示；停止或保存失败可重试，仍在执行的同一关闭 Future 不重复启动。相关组合 **657 passed，0 failed/0 skipped，30.81 秒**，见[兼容关闭证据及命令](evidence/UAV-008-compat-shutdown-2026-10-23.json)。先前 614/538 等为历史范围，不累加。未构建新 EXE 或合入 main，字幕资源回收及最终全入口审计仍待完成。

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
- [x] CLI Ctrl+C 先传递停止再等待下载线程，取消返回 130、保留数据并恢复旧信号处理器；处理器只写入意图，由通知线程/检查边界转发，避免中断持锁线程后重入死锁。解析、线程池、正常退出码及持锁时收信号已回归；网络控制及其原生调用边界见下文。
- [x] Requests 连接池借用/归还登记请求归属，共用一个观察线程检查完整时限与停止；只 shutdown 当前请求的 socket，由 I/O 所有者关闭响应，闲置后 join 观察线程。保留原会话、适配器、SSLContext、代理管理器及 Cookie，不全局替换网络库。
- [x] HTTP/证书校验的 HTTPS 持续响应头、响应体和零输出 gzip 慢速流，重定向链、普通/压缩内容、连接归还后被新任务借用，均有真实本地服务回归。curl 使用原生总超时与 `CURL_WRITEFUNC_ERROR` 回调退出；cffi→requests 回退共用同一单调时钟预算。
- [x] 直链串行/四路 Range 显式绑定任务停止上下文及同伴失败信号；探测/响应头/闲置超时维持 60 秒，大文件每次响应总预算 3600 秒，沿用当前进程内已写入字节重试。此项不等于 009 的跨重启恢复。
- [x] 缓冲响应关闭后保留字节/文本/JSON；播放列表、密钥、拒绝分片及异常附带响应均关闭。封面使用唯一自有临时文件，读取/写入后检查停止，关闭写句柄后才发布；不删除未知的旧 `.jpg.part`。
- [x] 正式 `ListingPool` 与兼容 Tk 列表生产者把原有停止 Event 绑定到受管理 `StopContext`，请求 scope 贯穿实际抓取，退出后才确认完成；保留原构造参数、epoch、入队结算和取消行为。实际 HTTP/HTTPS 抓取中停止的 4 条失败已闭环；会话准备后仍错误重置预算的 2 条失败也已补测修复。
- [x] 活动下载及字幕只有在 I/O 和所有清理引用结束后才显示已取消/已暂停；重排保留旧进度，直到替换任务真正入队才清零。过渡态保留活动槽位，禁用继续/重试，属于活动筛选。显式取消可以覆盖此前暂停；存储失败保留错误及数据，新实例不被旧失败回调覆盖。
- [x] `recovered_state()` 共用恢复规则：暂停中→已暂停、取消中→已取消、停止中/重新排队中→未完成；TaskService 最终保存复用，清除过期速度，不恢复虚假的运行工作者。
- [x] Qt 五语言状态标签、停止超时原因和等待/退出后果已接通，泰语新增文本不回退英文。关闭失败优先显示仍有工作未退出，重试继续等待真实服务；关闭原因通知与窗口冻结通知分开，避免重试再次触发无关收尾副作用。关闭期间任务模型继续更新；Watcher/导入仍在回收时可见，取消或失败批次不再误报成功。
- [x] 生产 QML 16 种状态在 980/1280 宽度、明暗及长文本、五语言/DPR 1/2 中保持进度条和动作列对齐；11 次连续状态改变保留同一 delegate，真实指针点击重试/关闭重试通过。这里为 offscreen 渲染几何及交互验证，不替代 001 的原机物理视觉验收。
- [x] 兼容 Tk Browser 在发出 shutdown 前捕获可恢复快照，不篡改活动记录；后台等待管理器、列表退出后发布快照并等待写入线程结束。Watcher 读取最终草稿后在后台取消/等待/保存，不再固定等待 1.5 秒便销毁窗口或吞掉保存错误。共享 `ShutdownAttempt` 保留线程与 Future；等待中的观察超时继续观察，失败完成后才重新尝试。Browser 保留已提交写入的 Future，避免关闭写入者后再次提交。显式选择不等待退出不当作真实回收完成。

**网络验证边界**：已连接 Requests socket 可由观察线程中断；系统 DNS/connect/SSL 原生调用尚未暴露可用 socket 时不强制终止线程。受控 DNS 阻塞已证明服务如实报告可重试停止超时、保留活动槽位与所有权，原生调用返回后才确认退出。curl 在无响应体回调的响应头/完全停滞阶段依赖其原生请求总超时；不能宣称所有网络/磁盘操作在 20/50 ms 内结束。当前验证版本为 Python 3.12.10、Requests 2.34.2、urllib3 2.8.0、curl_cffi 0.16.3；连接登记使用 urllib3 私有池接口，升级依赖时须重跑真实连接矩阵。HTTP 代理与 HTTPS 源站分别通过，不冒称已验收 TLS 代理或真实站点。

**历史阶段剩余清单（现已由最终验收闭环，不再派发）**

历史关闭复核：当时工作区接入 `StopContext.activity()`、管理器线程登记及 TaskService 有界等待，新增 4 项受控回归并调整重启交接测试，相关组合 **147 passed，0 failed，0 skipped，3.72 秒**，XML 为 `build/closure-current-20261023-01.xml`，完整命令见[关闭复核](closure-review-2026-10-23.zh-CN.md)。该记录及首阶段证据保留，最新范围以上文 614 项为准。

1. 模型/字幕发布前检查、模型备份恢复/激活回滚、模型锁等待和取消重复清理已补相关回归；按原清单复核各停止阶段与错误收尾的接口，不能重复列为尚未实现。
2. 完成存储错误、失败回退、重复停止下的最终回收审计，确认所有路径复用停止意图与文件所有权，不以某条模型或翻译回归通过代替整个任务验收。
3. 完成兼容入口与正式入口的最终停止时序复核；扩展准备、HTTP、合并/发布、字幕与关闭矩阵，覆盖重复停止、失败收尾及无残留工作者/子进程。保留不可抢占原生调用的真实归属和有界 UI 等待；兼容关闭尚无完整物理 Tk 矩阵。
4. 最终按原验收清单逐项闭环后才能关闭 008；媒体内容有效性、直链跨重启恢复仍分别由 007/017、009 完成。

退出回收阶段命令（416 项历史，只测试改动相关范围；最新 614 项完整参数在界面证据的 `command` 字段）：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_downloader_retirement.py tests/test_console_stop_lifecycle.py tests/test_stop_acknowledgement.py tests/test_stop_lifecycle.py tests/test_speed_limiter.py tests/test_storage_failures.py tests/test_download_storage.py tests/test_supjav.py tests/test_crawler_naming.py tests/test_listing_cancellation.py tests/test_persistence.py tests/test_subtitle_integration.py tests/test_task_service.py tests/test_slow_requeue.py tests/test_listing_pool.py tests/test_nogui_cli.py tests/test_qt_entrypoints.py tests/test_web_queue.py tests/test_smalltool_categories.py tests/test_smalltool_dates.py tests/test_smalltool_monitoring.py tests/test_smalltool_output.py tests/test_smalltool_schedule.py tests/test_watcher_stop_lifecycle.py tests/test_watcher_service.py tests/test_watcher_storage_safety.py tests/test_watcher_scan_limits.py tests/test_qt_watcher_controller.py -q --tb=short --timeout=20 --basetemp=build/uav008-retirement-delivery-final --junitxml=build/uav008-retirement-delivery-final.xml
```

首次 CLI 基线测试因未捕获 KeyboardInterrupt 中止了 pytest，改好测试收尾后得到 2 条真实失败；两个 no-GUI 旧测试依赖先导入 `apps.browse`，改为可选属性补丁，消除测试顺序依赖。新增 FFmpeg/服务组合的前两次失败是裸对象夹具缺字段，修正后集成通过，不记为业务故障。详见续修证据中的 `fixture_notes`。

网络阶段先确认 8 条原始失败，再补正式/兼容列表停止 4 条及会话准备预算 2 条失败，最终扩展到 48 项 HTTP/HTTPS、响应关闭和发布专项。初实现被真实 curl 回调和生成器关闭用例揭示的错误均已修正；连接池失败归还也纠正为只由 urllib3 归还一个占位项。首次 keepalive 夹具的 6 条服务端收尾错误、探索性 TLS 代理警告单独留证，最终使用正确关闭顺序和明确 HTTP 代理范围，不将它们算作已解决的生产缺陷。TLS 证书由现有 OpenSSL CLI 在隔离临时目录生成，工具缺失时相关用例才跳过；本机最终无跳过/警告。详见网络证据中的 `additional_baselines`、`implementation_regressions`、`fixture_notes` 和 `limitations`。

本阶段未访问真实站点、未跑无关全量测试、未构建新 EXE，也未合并到 `main`；`main` 已完成到 006。下文原问题和验收清单保留，尚不勾选整阶段门槛。

**问题与定位**

2026-10-21：E04 在 `dad1a11` 再次离线复现请求已进入后取消，释放响应仍发布正式分片。当前 Qt 保存/关闭屏障、重排旧实例门闩及磁盘错误停机已存在，均应保留；这些局部保护不能替代工作者回收和发布边界。见[证据](evidence/2026-10-21-audit.json)，新增单任务停止入口由 UAV-022 消费本任务协议。

2026-10-14：UAV-012 已接入新版磁盘错误停止、慢速重排旧实例/阶段保护，以及 Qt 重复关闭幂等性；共享下载器仍缺完整的停止、工作线程回收、清理所有权协议，不能将本专项标为完成。

历史基线中，`_scrape()` 的网络返回、限速和文件写入路径缺少停止检查；`cancel_download()` 调用线程池 shutdown 后立即清理目录，管理器还可能再次 cleanup_temp。当前已补上文列出的停止检查和所有权/回收保护；UI 仍可能先显示已取消，需按剩余清单接通真实过渡状态。

- [base.py](../../src/uav_downloader/sites/base.py)：`_scrape`、`_startCrawl`、`cancel_download`、`cleanup_temp`、`_remux_to_mp4`、`_cancellable_move`。
- [core/http.py](../../src/uav_downloader/core/http.py)：`controlled_get` / `controlled_request`、`RequestBudget`、池归属登记及 `response_scope`；各站点复用，不重复创建不受控网络路径。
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

- [x] 准备、信号量等待、HTTP 返回、限速、重试、合并和发布各阶段均有停止用例。
- [x] 停止完成前不清理仍被写入的缓存、不释放槽位、不启动同存储的新实例。
- [x] 停止完成后无新请求、新文件写入、迟到成品发布或旧状态回写。
- [x] cleanup=False 保留有效数据，cleanup=True 只在回收后清理当前任务拥有的数据。
- [x] 取消/移除/重排/全部清除并发操作幂等，原有旧回调保护测试继续通过。
- [x] Browser 与 Watcher 关闭保持响应；CLI 退出无遗留线程/ffmpeg；记录网络阶段的实际停止延迟上限与限制。
- [x] 最终控制接口和资源所有权顺序已记录，供 UAV-002/007/009 使用，见[停止协议](stop-lifecycle-contract.zh-CN.md)。

最终执行记录：962 项相关用例通过，原实施/验收清单已逐项闭环，UAV-008 关闭；模型/清理阶段 956 项及其他历史证据保留且不累加。下一项 UAV-007，外部/实机及发布验收仍按原任务跟踪。
