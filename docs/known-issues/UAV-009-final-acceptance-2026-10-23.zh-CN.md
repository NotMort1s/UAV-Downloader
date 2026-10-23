# UAV-009 最终验收

日期：2026-10-23，分支 `codex/fix-uav-009`。首阶段基线 `ed63f99`，区间引擎阶段 `3ccb2ec`。
本项按原七项实施与七项验收逐项核对；以下证据均为合成媒体字节或本地 HTTP，不依赖真实站点。

| 原实施要求 | 当前实现与验收证据 |
| --- | --- |
| 1. 资源身份、所有权与版本化区间清单 | 复用 DownloadStorage schema 1、task/output 锁；direct 子清单记录总长、块偏移/长度/哈希和可选的 ETag/Last-Modified 哈希；不保存认证 URL 或原始头文本 |
| 2. 暂停/退出/可恢复失败保留，显式放弃才清理 | PAUSE/SHUTDOWN、新实例恢复、真正的子进程强杀；取消期间旧工作者未退出则锁/缓存仍保留，cleanup=True 在回收后删除；Watcher 异常/False 结果保留直链缓存 |
| 3. 恢复前探测及 200/206/416、签名与版本 | 强 ETag、长度和原始/最终目标指纹共同约束；If-Match + If-Range；签名刷新复用，目标/版本/长度变化隔离；不正确探测不授权旧成品；416 拒绝而不误完成 |
| 4. 并行只调度缺失块，落盘顺序可恢复 | 数据 fsync→块哈希→原子清单，失败不推进内存；预分配及未提交块不算完成；不同工作者数量恢复同一清单；不遍历巨大总长的每个缺失块 |
| 5. 串行恢复与无 Range 的明确行为 | 单工作者同样按已验证块请求；Range 被 200 忽略时先回收同伴，再接收全响应并核对/保留已有块；无强版本、仅日期/弱 ETag 走全响应，不拼接不同响应 |
| 6. 全部区间验证后精确发布 | 排除 99/100、101/100、空输出及报告/文件长度不符；响应末块须干净 EOF，最终重新复核块；未知总长在非空单响应正常 EOF 后确定，媒体播放有效性仍属 017 |
| 7. 共享暂停/恢复与来源降级提示 | 使用既有 StopContext；TaskService 真正关闭→保存→加载→重试仅请求缺失内容；SupJav/Hanime1 的 HLS→直链不领用 HLS 字节，保留原清晰度请求并明确“实际清晰度未确认” |

原七项验收清单分别由上述第 2/4、4、3/5、3、2/4/6、6/7、7 行闭环。
仅日期没有充分内容身份保证时保留其哈希供诊断，按需求中的“无法证明一致时不拼接、明确重下”处理，
没有把 Last-Modified 单独当作强版本证明，也没有宣称所有来源都能断点续传。

最终相关回归 **441 passed / 0 failed / 0 skipped**，XML suite 耗时 **26.118 秒**。
其中 `test_direct_resume.py` 51 项、`test_direct_manifest.py` 32 项、`test_transfer_info.py` 11 项，
共 94 项专项；它们包含在 441 项内，不与此前 124/300 或其他历史数量累加。
命令、文件校验值和原生界面摘要见[最终机器证据](evidence/UAV-009-final-2026-10-23.json)。

```powershell
.venv/Scripts/python.exe -m pytest tests/test_transfer_info.py tests/test_direct_resume.py tests/test_direct_manifest.py tests/test_supjav.py tests/test_hanime1.py tests/test_download_storage.py tests/test_persistence.py tests/test_queue_writer.py tests/test_task_service.py tests/test_task_queue_core.py tests/test_task_outcome.py tests/test_watcher_stop_lifecycle.py tests/test_watcher_storage_safety.py tests/test_watcher_service.py tests/test_subtitle_integration.py tests/test_storage_publication_stop.py tests/test_stop_cleanup_ownership.py tests/test_stop_lifecycle.py tests/test_stop_acknowledgement.py tests/test_http_stop_lifecycle.py tests/test_qt_task_model.py tests/test_qt_task_controller.py tests/test_qt_v330_integration.py tests/test_locales.py tests/test_browser_workflow_sizes.py -q --tb=short --timeout=30 --basetemp=build/uav009-final-20261023-32 --junitxml=build/uav009-final-20261023-32.xml
```

## 实际界面与迁移

英文、繁中、简中、日文、泰文均在 Windows 原生平台完成 980/1280 逻辑像素、明暗主题的
20 个场景、50 条汇总检查、20 次真实鼠标悬停、55 次状态转换及 5 次重试点击。
每场景测量 16 行，共 320 组基础行测量；进度/操作列不移动，来源提示不侵占进度列，
悬停可查看完整清晰度/来源/恢复说明。原生 DPR=2、字体库 143 个家族。
简中和泰文原生截图已实际查看，字形和提示可读；其他语言校验文本、几何及悬停。

此前 offscreen 平台没有字体（实测字体库为 0），其截图显示方框。
这些旧结果只保留为文本绑定/几何诊断，不计入字形可读性验收；没有修改产品字体来掩盖诊断环境。
检查脚本增加 `--require-fonts`，原生五语言均启用，防止以后把无字体的环境当作可读性通过。

CSV 可选追加来源类型/降级/续传提示，旧队列缺列默认未知；检查中提示重载后变为“继续前会重新验证”，
不会留下无工作者的“正在检查”。稳定枚举与冻结快照供 Qt、兼容 Tk、Watcher/CLI 共用；
Qt 支持动态语言切换，错误与来源提示分别保留。恢复接口见[直链契约](direct-transfer-contract.zh-CN.md)。

## 边界

仅源码与本地验证；未构建新 EXE、推送、发布、访问真实站点或下载模型。
UAV-001 物理撕裂、017 播放/容器有效性、018/019 队列所有权/容量和 020 解析失败分类均不在本项关闭范围。
002 的全局暂停门禁、生产者恢复与全部继续仍需专项修复；不能据底层续传通过就关闭暂停整项。
