# UAV-010 最终验收

2026-10-23，分支 `codex/fix-uav-010`，修复前基线 `43eb376`。
UAV-010 的七项实施步骤与七项剩余验收门槛均已按下表核对。
原 E05 已改善的两个子项保留，不冒充本轮新修复。

| 原要求 | 实现与直接证据 |
| --- | --- |
| 版本化、独立阶段和错误码 | `TaskOutcome`、CSV 末尾六列；阶段往返、未知 schema、非法字段与模式测试 |
| 统一成功判定 | 完成/无语音/源字幕满足/空结果/异常/取消/暂停矩阵；Qt 实际控制器信号六用例 |
| 不可变快照、原子单写入者 | 新增阶段/错误/凭证冻结回归，既有 queue writer 修订覆盖、写失败恢复、关闭冲刷与原子替换测试 |
| 旧格式、安全降级及目的地证据 | 旧 CSV 与来源证据往返，未知状态、未来版本、Inf/NaN、缺列；未知模式不静默关闭字幕 |
| 全部非终态恢复 | 从共享 ACTIVE 状态集合枚举字幕阶段；重载后未完成/可重试、无工作者，视频成功事实保持 |
| 原视频只补字幕 | 真实 OS 所有权锁、发布记录与文件哈希；跨管理器/CSV 重载后零 CreateSite 调用，原模式与证据保留 |
| 裁剪和错误隐私 | 字幕失败不受完成历史 cap 裁掉；认证头/凭据 URL/Cookie/响应正文的 CSV、旧格式载入及 CSV/JSON 导出测试 |

源码改动后最终相关回归 **289 passed，0 failed，0 skipped**，XML suite 耗时 **16.180 秒**。
其中新 `test_task_outcome.py` **48 项**、Qt 完成通知新增 **6 项**；不与历史阶段数量累加。
命令与 XML 摘要见[机器证据](evidence/UAV-010-final-2026-10-23.json)。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_task_outcome.py tests/test_persistence.py tests/test_subtitle_integration.py tests/test_qt_v330_integration.py tests/test_locales.py tests/test_download_storage.py tests/test_task_service.py tests/test_task_queue_core.py tests/test_queue_writer.py tests/test_stop_lifecycle.py tests/test_stop_acknowledgement.py tests/test_stop_cleanup_ownership.py tests/test_subtitle_stop_lifecycle.py tests/test_qt_task_controller.py tests/test_qt_task_model.py tests/test_slow_requeue.py tests/test_listing_cancellation.py tests/test_download_workflow.py tests/test_queue_export_safety.py -q --tb=short --timeout=25 --basetemp=build/uav010-related-20261023-08 --junitxml=build/uav010-related-20261023-08.xml
```

初次 73/1 的失败为旧 CSV 表头断言；后续两项重试测试曾暴露管理器接管清理后的契约缺口，
已修正为“入队验证成功后由管理器清空瞬时字段”，测试使用真实入队、仅替换工作者启动，
验证被拒绝的重试不会提前抹去原错误。以上失败已由最终组合闭环。

本次只运行改动相关范围，没有重新构建 EXE、请求 PR review、访问真实站点或执行模型推理。
合成发布文件用于检验阶段、身份与哈希，不代表媒体有效性已验收；该边界仍属 017。
本地字幕任务仍不写 URL CSV；新字段、默认值、恢复表及后续接口见[阶段结果契约](task-outcome-contract.zh-CN.md)。

本轮仅授权 **010、009、002、022、024、026、003、025**。关闭 010 后继续 009，
全部八项完成后停止，不承接旧顺位中的 017～021 或其他候选优化。
