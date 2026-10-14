# UAV-015：公共目录入口、操作说明与全局主题切换

- 状态：`DONE`
- 开始日期：2026-10-14
- 基线：`b10b637`，UAV-014 已完成
- 工作分支：`codex/global-actions-and-theme`

## 已确认范围

1. 浏览页、任务页共用页签下方的目录栏；移除两页内部目录选择及任务页额外的旧打开按钮。默认目录只影响新任务；旧任务目的地保持。
2. 任务操作补充约 500 ms 延迟的悬停介绍及键盘/无障碍说明。明确加入与开始、取消与选择、清空列表与日志、立即保存与导出之间的作用范围；清空确认保留关键后果。
3. 窗口顶部固定太阳/月亮 SVG 图标，功能名“主题切换”，各页均可用。点击按当前有效外观切换到固定浅色/深色并保存；跟随系统保留在设置页。提示包含当前模式及下一次点击效果。
4. 快捷主题修改只提交主题；成功后同步设置页主题选项，保留语言及其他草稿。保存失败保留原生效主题；沿用设置命令线程、关闭屏障和失败重试。
5. 四语言、窄窗口及两种实际 DPR 验收，更新现有验收工具，确保公共目录路径仍用于剪贴板导入。SVG 进入源码安装和三种 Windows 包，旧产物保留。

## 验收

- [x] 全部单元回归：885 项通过，0 失败/错误/跳过。新增 5 项覆盖系统实际外观、固定明暗、其他偏好保留及写入失败；扩展干净检出资源收集测试覆盖 SVG。
- [x] 四语言 × DPR 1/2：唯一目录入口、真实悬停提示、跨页主题按钮、草稿同步及失败处理。界面/新进程恢复合计 64 项，逐按钮悬停记录 152 次；提示宽度限制为 360 个逻辑像素，保持在 980 × 640 窗口内。键盘 Tab 及深色提示对比色通过。
- [x] 新进程主题/目录恢复，系统模式追随应用调色板变化。仅主题草稿被快捷应用后清除“未保存”标记；语言草稿仍保留。
- [x] 原浏览操作/任务大小 7 项（实际 MP4、HLS、未知总量共 3 个输出）、原 v3.1.4/v3.2.1 四语言 88 项、设置/链接启动及新进程恢复 14 项、两个早期关闭屏障通过。
- [x] Windows Browser、Watcher、portable Watcher：每个构建的 14 个 QML 与 2 个 SVG 均与最终源码逐字节一致，四语言启动/保存/退出共 12 次通过；portable ZIP CRC 及 SHA-256 完成。PE 版本保持 3.2.1.0。

## 实现与复验

窗口顶部使用 `ThemeButton.qml`，任务按钮共用 `ActionButton.qml`。工具提示说明处理范围及后果，使用纯文本、延迟、自动换行与工具提示专用调色板。目录栏在 `Tasks.qml` 只实例化一次，浏览页通过传入的共享路径下载；剪贴板仍读取唯一 `destinationInput`。旧的额外目录按钮与任务页主题按钮已移除。

主题快捷操作通过 `SettingsController.toggleTheme` 的独立 `theme` 保存组，只提交主题；设置页在成功通知中同步主题控件，再根据语言是否仍为草稿决定外观组状态。保留已有三模式配置和原 `cycleTheme` 接口兼容，但新图标不循环系统模式。原有队列、路径、下载及字幕处理逻辑保持原调用边界。

机器证据与 17 个源码、测试、工具及打包配置的 Git blob 指纹见 [UAV-015 验收证据](evidence/UAV-015-global-actions-2026-10-14.json)。记录已去除可执行文件检查中的个人临时目录；不包含 Cookie、API 密钥或代理凭据。

```powershell
$taskTestTemp = 'build/pytest-global-' + [guid]::NewGuid().ToString('N')
.venv/Scripts/python.exe -m pytest tests -q --timeout=20 --basetemp $taskTestTemp
$env:QT_SCALE_FACTOR = '0.5'
.venv/Scripts/python.exe tools/manual/check_global_actions.py --language zh-Hans --output build/global-actions-zh-Hans-100.json
$env:QT_SCALE_FACTOR = '1'
.venv/Scripts/python.exe tools/manual/check_global_actions.py --language zh-Hans --output build/global-actions-zh-Hans-200.json
.venv/Scripts/python.exe tools/manual/check_v314_features.py --workspace browser --include-v321 --language zh-Hans --output build/global-parity-browser-zh-Hans.json
.venv/Scripts/python.exe tools/manual/check_qt_executable.py --exe dist/global-actions-20261014/UAV_Browser.exe --output build/global-exe-browser.json
```

新本地产物位于 `dist/global-actions-20261014`：Browser、Watcher、portable Watcher ZIP 及 `UAV_SHA256SUMS.txt`。旧 `workflow-20261014`、`settings-20261014` 与 `v3.2.1-qt` 保留。修改提交本地主线，工作分支保留，没有推送或发布 GitHub Release。

系统 DPR 为 2，缩放检查使用环境变量取得实际 DPR 1/2；网站、更新、代理检测使用隔离样例。悬停、点击、Tab、Qt 绘制、配置落盘及新进程读取均实际执行；系统主题追随通过应用调色板验证，没有改 Windows 系统主题或显示设置。本轮验收不代表外部站点实时可用或物理撕裂已经验收。

本任务不新增暂停/继续或清除已完成任务。UAV-001 的原设备物理视觉验收及 UAV-002～010 保持原状态。
