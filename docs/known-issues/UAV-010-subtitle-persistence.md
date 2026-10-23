# UAV-010：字幕错误和阶段状态持久化

状态：`DONE`。优先级：P1（2026-10-21 从 P2 提升）。依赖：无。范围：Browser 队列 CSV、字幕结果、重试入口及统一完成判定。下列日期段落中的未完成说明保留为历史基线。

2026-10-23 最终：**289 项相关测试通过，0 failed/0 skipped**，其中新增阶段用例 48 项、Qt 完成通知 6 项。
七项实施步骤与七项剩余验收门槛已逐项对账，见[最终验收](UAV-010-final-acceptance-2026-10-23.zh-CN.md)、
[阶段 schema/恢复表及产品边界](task-outcome-contract.zh-CN.md)。新旧基线探针确认字幕失败记录不再被完成历史裁剪、原始异常正文不再写入队列。
本地字幕仍为会话任务，不写 URL CSV；无可信发布凭证的旧记录不能仅凭路径免验视频。

2026-10-23 接续：007 分片/恢复保护与 008 停止协议均已完成，599/962 项相关测试分别留证；当前按本卡剩余范围继续，复用 [存储接口](download-storage-schema.zh-CN.md)及[停止接口](stop-lifecycle-contract.zh-CN.md)，不改变既有来源身份和回收顺序。

2026-10-23：随 [UAV-028](UAV-028-upstream-v3.3.0-integration.md) 扩展 CSV/不可变快照，保存 error/error_code、任务元数据、重试/调度等字段；重载字幕模型准备等活动态归为未完成。E05 复测保留错误及 retry，模型阶段恢复为可重试，相关新旧回归通过。视频/字幕独立结果、统一成功判定、持久化错误脱敏和历史裁剪策略仍未完成，不能据 E05 改善关闭全部任务；下文清单仍需逐项验收。

2026-10-21 复核：`dad1a11` 的 E05 再现错误/retry 丢失，还确认“字幕模型准备中”保存/重载后仍为该状态、没有重试动作。源码另确认批量开始将该阶段当活动任务跳过，E05 并未实际执行批量下载。正常关闭已将该阶段转换为未完成，不能据此推断强退/自动快照恢复也正确。该缺口可能导致假运行且无恢复入口，因此提升为 P1。见[本轮证据](evidence/2026-10-21-audit.json)及[总表](current-backlog-2026-10-21.zh-CN.md)。

当前实现以 [core/task_queue.py](../../src/uav_downloader/core/task_queue.py)、[task_service.py](../../src/uav_downloader/core/task_service.py) 和 [queue_store.py](../../src/uav_downloader/core/queue_store.py) 为准，下文旧 browse.py 定位保留作历史追溯。019 负责容量/截断，018 负责跨进程状态所有权，不在本任务重复实现。是否持久保留本地字幕任务需明确产品决策；现有 URL CSV 排除本地任务是有意设计，不能直接当作新复现故障。

**问题与定位**

2026-10-14：UAV-012 已补本地影片字幕与仅字幕重试，且本地路径不进入 URL CSV；原 URL 队列的字幕错误、阶段字段仍未持久化，重启后错误丢失问题尚在，本专项保持 `OPEN`。

视频成功、字幕异常时，任务可处于 state=已下載 且 error 非空；UI 依赖 error 显示重试。CSV 不保存 error，重启后该任务被呈现为无警告成功。增加清除已完成会放大误删历史的问题，因此 UAV-003 必须依赖此项。

- [browse.py](../../src/uav_downloader/apps/browse.py)：`DownloadItem`、`_run_subtitle`、`_complete_subtitle`、`_set_state`、`_download_row_action`、`_select_persist`、`save_csv`、`load_csv`、`_on_close`。
- [domain.py](../../src/uav_downloader/subtitles/domain.py)、[engine.py](../../src/uav_downloader/subtitles/engine.py)：字幕结果语义；[locales.py](../../src/uav_downloader/i18n/locales.py)：错误与状态显示。

**离线复现**

1. 新建 `DownloadManager`，加入 state=已下載 的任务，设置 error 为合成字幕失败信息。
2. 确认 `_download_row_action(item)` 返回 retry；save_csv 到 tmp_path。
3. 新建管理器 load_csv，检查 error 和 row action。基线分别变为空字符串，字幕失败提示与重试入口消失。
4. 同时覆盖字幕空结果、未检测到语音、由源字幕满足需求和显式取消等不同终态。
5. 加入 state=字幕模型準備中 的任务，模拟自动快照/强退后加载；正确行为应转为具有恢复动作的状态，不残留无工作者的假运行。回归必须覆盖所有非终态，而不是继续复制多份状态字符串列表。

**实施步骤**

1. 为队列增加版本化持久化字段：视频结果、字幕结果、当前阶段、稳定错误码和必要的可显示错误信息。沿用旧 CSV 可读性；此任务不要求立即迁移数据库。
2. 定义并复用 `is_completed_successfully` 或等价纯判定：所有请求阶段已终结且无错误；视频成功但字幕失败不满足。无语音作为现有非错误终态保留，源字幕满足需求仍视为成功。
3. 保存时在锁内构造不可变快照，序列化不读取仍在变更的 item 对象；避免状态与错误来自不同时刻。保持临时文件+原子替换；若与 UAV-001 的后台写入同时实现，增加单写入者和修订号防止旧快照覆盖。
4. 旧 CSV 缺字段时按旧状态推导安全默认，不能凭空恢复已丢失的错误；未知阶段、坏字段、缺失列应可控降级并保留可恢复任务。
5. 统一恢复映射覆盖所有非终态，包括“字幕模型准备中”等当前映射容易遗漏的状态。活动任务重启后可恢复，不能伪装仍有后台实例；暂停字段随后由 UAV-002 扩展。
6. 恢复后保留字幕失败提示与重试入口；重试已成功的视频只补必要字幕阶段，不无故重新下载视频。保持目的地及可信字幕来源证据。
7. 清理/持久化历史上限使用同一成功判定，失败但可恢复的字幕记录不因伪成功被优先裁剪。错误文本不得持久化认证信息或敏感请求内容。

**测试与验收**

扩展 [test_persistence.py](../../tests/test_persistence.py)、[test_subtitle_integration.py](../../tests/test_subtitle_integration.py)、[test_locales.py](../../tests/test_locales.py)。

- [x] 字幕失败保存/重载后保留原视频状态、错误提示及 retry 动作（v3.3.0 E05 与共享快照回归）。
- [x] “字幕模型準備中”重载为可恢复的未完成，提供 retry（v3.3.0 E05）。
- [x] 视频/字幕阶段结果分别持久化，并满足下列统一成功判定与裁剪约束。
- [x] 空字幕结果、无日语语音、源字幕已满足和取消各自语义保持正确。
- [x] 旧 CSV、缺失/新增列、未知状态和错误字段正常迁移或安全降级，不破坏目的地/来源证据。
- [x] 每种字幕非终态重启后归入可恢复状态，不残留虚假的运行中实例。
- [x] 错误任务不会被统一成功判定或历史裁剪误清除；后续 UAV-003 可直接复用判定。
- [x] 保存快照内部一致、原子替换有效；已保存错误不包含认证秘密。
- [x] 记录最终 schema、默认值和阶段恢复表，供 UAV-001/002/003 使用。

执行记录：v3.3.0 已扩展持久化并改善 E05；完整阶段 schema、成功判定、脱敏与裁剪待专项完成。

2026-10-14 新增实际失败样本：UAV-001 的 Qt 源码媒体/字幕检查中，快速 Whisper 对合成英文 MP4/HLS 返回无效时间轴。DownloadManager 保留视频，以“已下载”状态携带字幕失败错误；当前 CSV 仍不持久化这个错误，恢复后会丢失失败提示。详见 [正式 Qt 证据](evidence/UAV-001-qt-formal-2026-10-14.json) 中两个失败的 `actual_subtitle_pipeline.final_rows`。不得将其计为字幕成功；本任务应覆盖错误保存/恢复和只补字幕的 retry。这是本机合成样本，不证明真实日文素材必然出现同类识别失败；UAV-010 仍为 `OPEN`。

2026-10-08 接口更新：UAV-001 已引入 `DownloadManager.snapshot_csv()` 和 `core.queue_store.QueueSnapshotWriter`，GUI 保存已移至串行后台写入；CSV schema 尚未改变。本任务应扩展现有快照/加载接口并复用写入器，具体发布顺序和边界见 [UAV-001 执行记录](UAV-001-window-rendering.md)。
