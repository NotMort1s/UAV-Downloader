# UAV-005：切换不限速导致下载等待不结束

状态：`DONE`。优先级：P1。依赖：无。范围：HLS 和直链共享限速器。执行者：Codex，2026-10-23；分支 `codex/fix-uav-005`。原实现先经新增回归确认失败，修复后 193 项改动相关测试通过，详见[证据](evidence/UAV-005-rate-limiter-2026-10-23.json)。下文问题描述和离线复现为修复前基线。

**问题与定位**

2026-10-21，`dad1a11` 的 E01 已重建：进入等待后切不限速仍阻塞，恢复正速率后线程退出。此项是[下次唯一主任务](next-task-plan-2026-10-21.zh-CN.md)，目前仅完成诊断与安排，保持 OPEN。当前 Qt 设置经 `core/preferences.py` 保存参数并调用共享限速器，下文旧 UI 定位只作追溯。

`acquire()` 只在入口检查不限速。线程进入令牌等待后，`set_limit(0)` 将令牌增长率和上限同时设为零，剩余字节无法消耗，等待线程不返回。此循环也没有取消入口。

- [base.py](../../src/uav_downloader/sites/base.py)：`_SpeedLimiter.set_limit`、`acquire`、`M3U8Crawler._scrape`。
- [supjav.py](../../src/uav_downloader/sites/supjav.py)：`_download_direct_ranges`、`_download_direct_serial` 中的 acquire 调用。
- [browse.py](../../src/uav_downloader/apps/browse.py)：`ModernApp._on_speed_change`。

**离线复现**

1. 新建独立 `_SpeedLimiter`，设为 1 字节/秒（接口以 MiB/s 计，即 `1 / 1024 / 1024`）。不要修改模块级全局实例影响其他测试。
2. 在工作线程执行 `acquire(100)`，用同步事件或可控时钟确认已进入等待。
3. 调用 `set_limit(0)`，在有界等待内检查 acquire 是否返回；基线不会返回。
4. 测试 finally 把速率调高并回收线程，避免缺陷使测试进程挂住。修复后应立即被唤醒并返回。

**实施步骤**

1. 每次等待循环重新读取最新速率；速率为零直接放行剩余字节，不再受历史令牌数限制。
2. 使用 `time.monotonic()` 计算时间差，避免系统时钟调整影响限速。
3. 通过 Condition 或等效机制在速率变化时唤醒全部等待者；对取消信号提供唤醒能力或明确的短周期有界检查。
4. 允许传入任务停止信号。停止时返回明确的中断结果/异常，调用者不得继续把该批数据写成有效分片。接口保持旧调用兼容，并写明结果语义供 UAV-008 使用。
5. 多任务仍共享总预算；不要把修复变成每个下载独享全额速率。降速时正确调整令牌上限。

**测试与验收**

建议新增 `tests/test_speed_limiter.py`，使用受控时钟及同步事件验证行为；调用方回归覆盖 HLS 和直链。

- [x] 有限速率→不限速会释放所有既有等待者；新 acquire 也不等待。
- [x] 提高速率、降低速率、反复切换不会永久等待、产生负令牌或异常突发预算。
- [x] 限速等待期间取消/暂停信号能在约定的有界时间内退出；以受控等待条件验证，不使用脆弱的极短 wall-clock 断言。
- [x] 停止后调用方不会继续写入该批数据；多个任务共享总速率的行为保留。
- [x] 系统时钟变化不影响预算计算，测试结束无存活工作线程。
- [x] 记录最终停止参数、返回/异常语义和等待上限，供后续任务复用。

## 执行结果与调用约定

`_SpeedLimiter.acquire(nbytes, cancel_check=None) -> bool`：获准返回 `True`，停止返回 `False`。原单参数且忽略返回值的调用兼容；停止回调必须快速、非阻塞且不得重入限速器。共享同一个令牌桶，首次启用限速/由不限速转限速允许最多一秒初始预算；正限速间调整只保留并夹紧已有预算，不因反复保存设置额外补满。部分已消费预算停止时不退回。

使用 `Condition.notify_all()` 唤醒速率变化等待者，使用 `monotonic()` 累积预算。停止回调等待间隔最多 **50 ms**，不包括操作系统调度及其他网络、锁、磁盘阶段；本项不承诺整个任务在 50 ms 内停止。HLS、直链串行/Range 在限速获准后再查停止状态，`False` 不写入本批数据。Range 同伴失败也能通过已有 `stop_event` 结束其他分段的限速等待。

新增 `tests/test_speed_limiter.py` 的 14 项行为用例（含参数化）覆盖 4 个既有等待线程、动态预算、停止和三类调用路径。既有 SupJav 四个限速替身仅增加接收新可选参数，原数据/重试断言保留。请求刚返回后的取消保护在限速入口也改善，但文件发布与清理的完整竞争协议仍属于 UAV-008，不能随本项关闭。

命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_speed_limiter.py tests/test_supjav.py tests/test_storage_failures.py tests/test_slow_requeue.py tests/test_settings_groups.py tests/test_web_queue.py tests/test_task_service.py tests/test_nogui_cli.py tests/test_watcher_storage_safety.py -q --tb=short --timeout=20 --basetemp=build/uav005-final --junitxml=build/uav005-final.xml
```

结果：**193 passed，0 failed，0 skipped，7.48 秒**。按用户本轮明确要求仅测试改动相关范围，未运行无关全量测试。Browser 配置/服务、Watcher 存储安全、CLI/Web 及 HLS/直链相关行为覆盖；没有访问真实站点或构建新版 EXE。`dist/v3.3.0-qt` 仍是上次升级工件，不包含本次修复。
