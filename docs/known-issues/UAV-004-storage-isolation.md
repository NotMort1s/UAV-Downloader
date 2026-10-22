# UAV-004：分片缓存与输出路径冲突

状态：`DONE`。优先级：P1。依赖：无。范围：所有共享下载器及 Browser/Watcher/CLI 同目录运行。执行者：Codex，2026-10-23，分支 `codex/fix-uav-004`，业务基线 `32cca5d`。先用新回归复现三个实例共用缓存目录，完成后 375 项改动相关测试通过；Windows 和 Linux 实际进程锁/清单冒烟各 4 组通过。[机器证据](evidence/UAV-004-storage-isolation-2026-10-23.json)、[清单和所有权接口](download-storage-schema.zh-CN.md)。下文问题描述为修复前基线。

**问题与定位**

2026-10-21，`dad1a11` 的 E02 再次确认合成的 Jable/MissAV 同标识任务共用缓存/分片路径，同名输出也相同，未进行真实媒体损坏实验。见[证据](evidence/2026-10-21-audit.json)。最终成品有效性细分为 UAV-017；本任务提供身份与媒体路径所有权，队列/配置文件所有权归 UAV-018。

2026-10-14：UAV-012 已迁入 v3.2.1 的 Watcher 全版本分目录行为，可避免同一影片不同版本在该模式下覆盖；尚未提供通用任务缓存身份、跨进程锁与输出所有权，本专项保持 `OPEN`。

缓存目录只由 URL 提取的 `_dirName` 决定，分片使用序号文件名；队列却按完整 URL 去重。不同站点相同标识、同站点镜像 URL、不同清晰度及多个进程都可能访问相同存储。最终文件名还有标题/仅番号模式产生的冲突，需要独立防护。

- [base.py](../../src/uav_downloader/sites/base.py)：`M3U8Crawler.__init__`、`_temp_folder`、`_seg_savename`、`_get_video_savename`、`is_target_video_exist`、`_mergeMp4Chunks`、`cleanup_temp`。
- [jabletv.py](../../src/uav_downloader/sites/jabletv.py)、[missav.py](../../src/uav_downloader/sites/missav.py)：`website_dirname_pattern`。
- [browse.py](../../src/uav_downloader/apps/browse.py)：`DownloadManager.enqueue` 和 URL 去重。
- [video_identity.py](../../src/uav_downloader/core/video_identity.py)：现有视频版本识别；[config.py](../../src/uav_downloader/core/config.py)：命名/清晰度偏好。

**离线复现**

1. 用 monkeypatch 将两个站点的 `get_url_infos()` 替换为返回合成标题和 m3u8 地址，避免网络请求。
2. 分别构造 `https://jable.tv/videos/sample-001/` 与 `https://missav.ai/sample-001`，目的地为同一 tmp_path。
3. 比较两实例 `_seg_savename(0)`：基线为同一个路径。把两个 URL 放入并发数为 2 的管理器，替换启动线程方法以记录任务：两个任务都能启动。
4. 这证明冲突条件成立，不表示所有同名下载必然损坏。修复后的测试应断言媒体缓存隔离或同一资源的受控串行复用。

**实施步骤**

1. 建立版本化任务/媒体身份与缓存清单：站点、规范视频标识、版本、实际选中清晰度/轨道、播放列表序列及资源验证信息。解析前使用任务级暂存身份，确定媒体后再决定能否复用。
2. 使用稳定哈希构建内部缓存路径，不直接将标题或未受限 URL 路径当作目录。复用现有路径长度和 Windows 文件名处理。
3. 同一媒体缓存只允许一个写入者。设计可跨进程的锁/所有权机制，覆盖两个应用及 CLI；异常退出后能够可靠识别并回收失效所有权，不把任意现存锁文件直接当作死锁。
4. 最终输出单独持锁。目标已存在时验证其资源归属，不能仅凭文件存在宣布当前任务成功；不同版本/清晰度或同名不同资源使用稳定可辨认的后缀，避免静默覆盖。
5. UAV-007 与 009 在同一清单上分别增加 HLS 分片、HTTP 字节区间数据。签名 URL 改变时校验实际资源身份，既不能一律丢弃缓存，也不能一律信任。
6. 旧缓存缺少清单时，仅在能证明身份与完整性时迁移，否则隔离并重新获取必要内容；不要批量删除旧缓存或用户目录。清理只操作受当前任务所有权保护的路径。

**测试与验收**

扩展 [test_crawler_naming.py](../../tests/test_crawler_naming.py)、[test_filename_mode.py](../../tests/test_filename_mode.py)、[test_pathlen.py](../../tests/test_pathlen.py)、[test_video_identity.py](../../tests/test_video_identity.py)；增加多进程存储互斥测试。UAV-007 后补完整播放列表复用测试。

- [x] 跨站同标识、同名不同版本、不同清晰度不会混用分片或覆盖成品。
- [x] 镜像 URL/同资源重复提交的行为明确且受控，旧签名 URL 刷新不导致不安全复用。
- [x] 同进程及跨进程竞争只有合法持有者能写入/清理；取消一个任务不影响另一个任务文件。
- [x] 输出已存在但资源不匹配时不会误报成功或无提示覆盖。
- [x] 异常退出后的锁恢复、旧缓存兼容、Unicode/长路径和仅番号命名测试通过。
- [x] 记录最终清单 schema、身份构成和锁接口，供 UAV-007/008/009 使用。

## 执行结果

新增 `core/download_storage.py`，正式 HLS/直链接入同一任务身份、媒体描述、缓存清单和独立输出路径锁。输出发布保存大小/SHA256，未知或归属不符的旧文件留存并采用备用名；即便地址不变，实际内容变化也不能把旧成品当当前资源。HLS 使用强 ETag/304 或解密后的内容摘要重新核验；直链有强 ETag 时以 If-Match 和响应校验保护传输，没有可靠标识时比较完整验证文件。缺少来源证明不能跳过验证，代价是额外条件请求或数据传输。

旧目录无清单时不复用、不删除；v1 缓存按当前会话重新核验。每次进入会话生成新 writer，补回归发现并修正了复用同一个 crawler 对象时跳过来源重新验证的缺口。短摘要碰撞也按实际目录互斥并核验完整身份，损坏清单不被收养。

取消期间仅登记清理请求，持有者和工作线程退出会话后才清理其拥有的缓存，旧实例不能删除新实例接管的目录。Watcher 改为调用所有权清理，不直接删除任意 `_temp_folder`。取消排队分片产生的 `CancelledError` 仅在已有停止标志时正常结束，其余错误不吞掉。

回归命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_download_storage.py tests/test_crawler_naming.py tests/test_filename_mode.py tests/test_pathlen.py tests/test_video_identity.py tests/test_speed_limiter.py tests/test_supjav.py tests/test_storage_failures.py tests/test_watcher_storage_safety.py tests/test_smalltool_monitoring.py tests/test_pr56_regressions.py tests/test_browser_workflow_sizes.py tests/test_subtitle_integration.py tests/test_web_queue.py tests/test_worker_limit.py tests/test_task_service.py tests/test_nogui_cli.py -q --tb=short --timeout=20 --basetemp=build/uav004-delivery --junitxml=build/uav004-delivery.xml
.venv/Scripts/python.exe tools/manual/check_storage_ownership.py --output build/uav004-windows-ownership.json
wsl.exe --exec python3 /mnt/d/repository/UAV-Downloader/tools/manual/check_storage_ownership.py --output /mnt/d/repository/UAV-Downloader/build/uav004-linux-ownership.json
```

结果：**375 passed，0 failed，0 skipped，10.18 秒**；其中新所有权/身份测试 34 项。两平台真实进程排他、进程被结束后的锁释放、已有锁文件再用、清单写入/清理各通过 4 组。Windows 为 Python 3.12.10；WSL Python 3.10.12 仅执行独立 OS 锁和元数据检查，不是完整项目或 Docker 运行验收，项目最低 Python 3.12 不变。

按用户要求只运行改动相关测试，未重跑无关全量测试，未访问真实站点、发布或更新 EXE；旧 `dist/v3.3.0-qt` 不包含本次修改。完整分片格式/播放列表验证、全阶段停止/线程回收、直链跨重启续传、媒体可解码性仍分别按 UAV-007/008/009/017 跟踪；不能因为本项使用摘要就关闭这些任务。
