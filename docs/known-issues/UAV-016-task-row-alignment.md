# UAV-016：任务进度条对齐与状态动作绑定

- 状态：`DONE`
- 日期：2026-10-14
- 基线：`bd06c66`
- 工作分支：`codex/task-row-alignment`

## 问题及范围

进度区域只有期望宽度，参与剩余空间分配；状态文字及可见操作按钮改变轨道宽度和坐标。基线隔离测量在 1280 窗口为 516/509、980 窗口为 337/330 个逻辑像素。按钮未限定的 `action` 还读到 AbstractButton 自身属性，导致无任务动作时仍显示“重试”，重新排队也误标为重试。

统一标题弹性列、状态列、进度列和两个操作位置。进度宽度由列表统一决定，窄窗口 240、常规窗口 270；同窗所有行使用相同约束。文字换行/省略不挤压固定列；无重试动作保留空操作位置。任务动作显式限定到任务行，保留实际进度、不确定动画、大小字段及已有下载/字幕命令。

## 验收

- [x] 实际 QML 回归先在基线上失败，检测到准备中任务的重新排队按钮误标为重试；原始失败证据保留。
- [x] 完整测试 886 项通过，0 失败/错误/跳过；新增一个子进程中的真实 QML 回归，隔离 offscreen/software 环境，覆盖几何、动作绑定及实际点击。
- [x] 四语言 × 实际 DPR 1/2，十种状态加独立 HLS 行，共 11 行；980/1280/1600 三种窗口宽度、短/长标题/错误/速度、深/浅主题、未知总量与 TiB 字节显示。48 组场景、528 次任务几何测量及动态操作合计 64 项检查通过；同窗宽度、左右坐标及移除按钮位置完全一致，允许的 1 个逻辑像素误差未被用到。
- [x] 准备中动态转为已完成后隐藏重试位中的按钮，保留占位及其余几何。实际 Qt 鼠标事件派发一次对应任务的重试命令。
- [x] 浏览操作/任务大小及新进程目录重读 7 项（实际 MP4、HLS、未知总量共 3 个媒体输出）、公共操作及主题/草稿/提示/新进程恢复 8 项、原 v3.1.4/v3.2.1 Browser/Watcher 四语言 88 项通过。
- [x] Browser、Watcher、portable Watcher 每个构建的 14 个 QML 与 2 个 SVG 均与最终源码逐字节相等；四语言启动/保存/退出共 12 次通过。portable ZIP CRC 和 SHA-256 完成，PE 版本保持 3.2.1.0。

## 实现与证据

`Tasks.qml` 从列表可用宽度计算统一列宽：低于 1100 时进度 240、状态 140；其余进度 270、状态 160。勾选列 40，两个操作各 100，间隔 12。只有标题/网址列填充剩余空间，最小宽度为 0，长文字省略；状态最多两行，可悬停查看全文。任务高度和委托复用保留。

`TaskTransfer.qml` 同时限定最小、期望和最大宽度并关闭横向填充，大小与速度文案在列内换行。进度值和不确定动画逻辑保留。两个操作位置始终占位；动作按钮显式使用 `taskRow.action` 与 `taskRow.url`，避免 AbstractButton 的 `action` 属性遮蔽任务字段。无动作任务不显示按钮，准备/下载中显示重新排队，可重试状态显示重试；本地字幕重试仍使用原命令与提示。

新增 `tools/manual/check_task_row_layout.py` 通过正式入口创建隔离任务样例，实际测量 Qt 委托。状态样例不执行网络下载；队列、模型、偏好保存、Qt 事件及关闭实际执行。单测调用同一工具的 quick 模式，捕获输出并检查退出码，避免只验证源码文本或新增属性。

完整机器证据、最小/最大几何及 4 个源码/测试/工具的 Git blob 指纹见 [UAV-016 验收证据](evidence/UAV-016-task-rows-2026-10-14.json)。可执行检查中的个人临时目录已去除，未记录 Cookie、API 密钥或代理凭据。

```powershell
$taskTestTemp = 'build/pytest-task-rows-' + [guid]::NewGuid().ToString('N')
.venv/Scripts/python.exe -m pytest tests -q --timeout=20 --basetemp $taskTestTemp
$env:QT_SCALE_FACTOR = '0.5'
.venv/Scripts/python.exe tools/manual/check_task_row_layout.py --language zh-Hans --output build/task-alignment-zh-Hans-100.json
$env:QT_SCALE_FACTOR = '1'
.venv/Scripts/python.exe tools/manual/check_task_row_layout.py --language zh-Hans --output build/task-alignment-zh-Hans-200.json
.venv/Scripts/python.exe tools/manual/check_qt_executable.py --exe dist/task-rows-20261014/UAV_Browser.exe --output build/task-rows-exe-browser.json
```

新本地产物位于 `dist/task-rows-20261014`，含 Browser、Watcher、portable ZIP 及 `UAV_SHA256SUMS.txt`。原 `global-actions-20261014`、`workflow-20261014`、`settings-20261014`、`v3.2.1-qt` 保留。修改提交本地主线，工作分支保留，没有推送或发布 GitHub Release。

运行环境为 Python 3.12.10 / PySide6 6.10.2，系统 DPR 2，缩放检查使用环境变量取得实际 DPR 1/2，未修改系统显示设置。截图属于视觉检查，几何验收使用真实属性数值，不据此宣称物理撕裂或跨屏 DPI 已通过。

本任务不代表 UAV-001 的原设备物理视觉验收或 UAV-002～010 已完成。
