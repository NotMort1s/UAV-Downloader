# UAV-001 验证记录

日期：2026-10-08。对应 [UAV-001](UAV-001-window-rendering.md)。代码已修改，未提交；原生视觉验收尚未完成。

## 自动化回归

Windows、Python 3.12.10，隔离 APPDATA 后执行完整测试：**657 passed in 7.61s**。新增 20 项测试，覆盖卡片对象复用、尺寸事件合并、滚动恢复、过期图片回调、后台到主线程回调队列、隐藏下载页、Watcher 差量刷新、不可变快照、保存顺序、慢磁盘、失败和关闭行为。最初在旧实现上运行的四项布局/刷新行为用例失败，修改后通过。

本次使用按需安装的测试依赖环境；没有安装完整 AI 依赖、下载模型或构建发布 EXE。复现命令（目录名必须为本次运行专用，pytest 会清理 basetemp）：

```powershell
$env:PYTHONIOENCODING = 'utf-8'
$env:APPDATA = Join-Path $env:TEMP 'uav001-test-profile'
uv run --no-project --python 3.12.10 --with pytest --with pytest-timeout --with requests --with beautifulsoup4 --with m3u8 --with pycryptodome --with cloudscraper --with Pillow --with customtkinter python -m pytest tests/ -q --timeout=20 --tb=short --basetemp="$env:TEMP/uav001-pytest-run"
```

已配置开发环境也可直接运行 `python -m pytest tests/ -q --timeout=20`。使用单独终端设置 APPDATA，避免把隔离配置带入日常启动。首次未隔离用户配置的测试曾出现一项识别质量默认值失败；隔离后通过，未修改用户配置来迎合测试。

## 离线 GUI 检查

脚本：[check_window_rendering.py](../../tools/manual/check_window_rendering.py)。仅使用合成标题、占位图片和临时用户目录，关闭网络抓取、真实下载与 Watcher 自动启动；不采集屏幕内容。

```powershell
python tools/manual/check_window_rendering.py browse --rows 200 --output "$env:TEMP/uav001-browse"
python tools/manual/check_window_rendering.py browse --rows 200 --dpi-scales --output "$env:TEMP/uav001-browse-dpi"
python tools/manual/check_window_rendering.py watch --dpi-scales --output "$env:TEMP/uav001-watch-dpi"
```

对照旧版本可增加 `--source <旧版本检出的src目录> --baseline`；`--baseline` 仅收集结果，不断言新行为。脚本显示实际 Tk 窗口，建议单独运行，避免与桌面其他操作竞争。输出 JSON 含环境、尺寸、重建计数和事件延迟。

本次 GUI 环境：Windows，Python 3.14.6，Tk 8.6.14，CustomTkinter 6.0.0；与全量测试的 Python 版本不同，也不等价于发布 EXE。结果：

| 检查 | 结果 | 限制 |
| --- | --- | --- |
| 旧版本 Browser，24 张卡片、6 个尺寸/主题采样 | 最后一次采样相对初始替换 24 张卡片、增加 35 次缩略图请求 | 部分几何更新晚于采样；旧进程退出滞留，已结束测试进程。仅作为重建行为证据 |
| 最终 Browser，24 张卡片、队列含 200 条任务、6 个采样 | 2/3/4 列符合目标尺寸；替换卡片 0、额外缩略图请求 0；图片对象和选中状态保留；卡片未越过视口、标题控件宽度未越过卡片；无回调错误；正常关闭 | 下载页隐藏，不能代表 200 个可见下载行负载；几何断言不能证明文字/按钮像素显示无误 |
| 较早的 Browser 程序化 100/125/150/200% 缩放，9 个采样 | 卡片/图片复用、尺寸断言通过，无回调错误 | 此轮在最后的 UI 队列调整之前；禁用了自动 DPI 感知 |
| Watcher 程序化 100/125/150/200% 缩放，9 个采样 | 完成全部采样，无回调错误 | 只覆盖窗口切换和回调，未逐控件验证几何或像素 |

**延迟结果不能视为性能验收通过。** 早期脚本每个采样都重复调用全局缩放设置，额外触发整窗重绘，Browser/Watcher 分别记录过约 6.9/18.4 秒最大心跳延迟，不能作为纯拖拽性能或严格前后对照。采样后已修正脚本，仅缩放值变化才调用该设置。最终 Browser 六个采样（含主题切换）仍记录最大 **2250.15 ms**、P95 **650.66 ms** 延迟；该心跳覆盖布局和主题操作，没有分离阶段，也未控制桌面竞争条件。因此只能确认对象复用和行为正确，尚不能确认连续拖拽流畅。

## Windows EXE 构建

2026-10-09 已用本轮代码重新生成 `dist/UAV_Browser.exe`，大小 **90,423,236** 字节，SHA256 `db5f24c36ec214eac2f533e726756e0d2bb343537f5330ff5a7500db98f60377`，`--help` 启动冒烟退出码 **0**。版本号仍为 3.1.4.0，属于本地复测产物，未发布；完整冻结 GUI 视觉验收仍未完成。最终源码 GUI 的 6 帧检查另验证了滚动条滑块范围与实际视口一致，正常关闭。

以下为上一轮构建记录，旧哈希不再代表当前 dist 文件：

2026-10-08 已从当前工作区成功生成 Browser EXE：`dist/UAV_Browser.exe`，大小 90,424,377 字节，文件版本 `3.1.4.0`，SHA256 `a030a7c550003717b0387f7becfd6a79e9969b7485dbea9f9b25d4053a0dc262`。通过冻结程序的 `--help` 启动冒烟检查，退出码为 0。尚未启动完整 GUI 或执行视觉验收。

构建环境：64 位 Python 3.12.10、PyInstaller 6.13.0、hooks-contrib 2026.8。项目工作流的 PyInstaller 源包下载 SHA256 与仓库固定值不一致，故本地构建使用固定版本的预编译 PyInstaller wheel；这不是工作流的源构建发布产物，也没有发布签名/attestation。未修改工作流、源码或版本号。

复现命令（在本仓库根目录的 PowerShell 终端）：

```powershell
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
uv pip install --python .\.venv\Scripts\python.exe pyinstaller==6.13.0
$repo = (Get-Location).Path
Push-Location .\packaging\windows
try {
    & "$repo\.venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --distpath "$repo\dist" --workpath "$repo\build" UAV_Browser.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
```

## 继续验收的具体步骤

1. 使用实际发布依赖/EXE，在用户能够复现的机器记录分辨率、DPI、显卡及主题，录制原生同屏拖动、连续缩放、最大化/恢复，区分闪烁、残影、停顿与横向撕裂。
2. 分别测量仅调整尺寸、仅移动位置、仅切主题、仅切 DPI 的事件延迟，避免把全局重绘混入普通缩放；有持续停顿时对照最小 Tk/CustomTkinter 窗口定位。
3. 补 Browser 下载页可见的约 200 个任务、实际下载/字幕负载，以及 Watcher 运行时的检查；补快速切页、语言、主题和关闭的连续操作。
4. 使用物理不同 DPI 显示器跨屏拖拽。当前程序化缩放主动关闭了自动 DPI 感知，不能替代该项。
5. 核实同列数缩放的标题/按钮视觉、滚动位置和图片稳定性，完成 UAV-001 所有未勾选项后再改为 `DONE`。

## 2026-10-09 续修与分场景结果

用户反馈三类症状都有出现。进一步读取本机 CustomTkinter 实现并进行对照实验，定位到滚动条 `_draw()` 会调用画布 `update_idletasks()`，从而在布局尚未完成时处理整个 Tk 窗口的闲置事件。现通过项目内 [ScrollableFrame](../../src/uav_downloader/ui/scrolling.py) 对单个滚动条画布禁用这一显式 flush；保留原绘制算法、滚轮/拖动绑定、缩放及主题处理，由正常主循环统一绘制。此适配依赖 CustomTkinter 私有 `_scrollbar._canvas`，依赖升级时需运行 GUI 检查。

新增 [回归用例](../../tests/test_scrollbar_rendering.py) 调用真实 CTkScrollbar 绘制方法：旧行为触发嵌套 idle 处理，适配后仍更新滑块位置/颜色而不触发嵌套处理。该用例在 CustomTkinter **5.2.2 和 6.0.0** 均通过。Python 3.12.10 / CustomTkinter 6.0.0 下全量 **658 passed in 8.17s**。未指定 basetemp 的首次运行遇到系统临时目录 `pytest-of-zhuxujie` 的 WinError 5，已中止；指定本次专用 basetemp 后全量通过，未更改目录权限或删除旧测试目录。

测量脚本同时修正了两处问题：心跳时钟从准备就绪时开始，避免把启动等待计入首个延迟；采样等待目标窗口和标题几何稳定，避免将暂态尺寸当作最终布局。新增场景与下载页参数：

```powershell
python tools/manual/check_window_rendering.py browse --scenario resize --rows 200 --output "$env:TEMP/uav001-resize"
python tools/manual/check_window_rendering.py browse --scenario resize --rows 200 --download-tab --output "$env:TEMP/uav001-downloads"
python tools/manual/check_window_rendering.py browse --scenario move --output "$env:TEMP/uav001-move"
python tools/manual/check_window_rendering.py browse --scenario theme --output "$env:TEMP/uav001-theme"
python tools/manual/check_window_rendering.py browse --scenario dpi --output "$env:TEMP/uav001-dpi"
# 将 browse 替换为 watch 即可测量 Watcher；下载页参数仅适用于 Browser。
```

本轮真实 GUI 环境：Windows 11、Python 3.12.10、Tk 8.6.12、CustomTkinter 6.0.0，与本机打包 Python/GUI 依赖一致。未采集桌面截图、运行真实下载或字幕任务。完整诊断数据存于 [JSON 记录](evidence/UAV-001-2026-10-09.json)。

| 场景 | 最大心跳延迟 | 结果与含义 |
| --- | ---: | --- |
| Browser，仅缩放，修复前 | 1725.12 ms | 可复现秒级事件阻塞 |
| Browser，仅缩放，修复后 | 437.03 ms | 卡片/图片未替换，未新增缩略图请求；改善但仍非流畅验收 |
| Browser，200 条下载行已全部构建，仅缩放 | 2115.24 ms | 重负载问题仍存在，不能用隐藏下载页结果替代 |
| Browser，仅位置移动 | 39.51 ms | 程序化同屏移动无明显事件阻塞；不能证明显示链路没有横向断层 |
| Browser，仅主题切换 | 702.55 ms | 主题 API 同步调用约 659–727 ms |
| Browser，仅程序化缩放比例切换 | 8501.44 ms | 两次全局缩放设置调用合计约 7.2–8.5 秒 |
| Watcher，仅窗口缩放 | 1175.52 ms | 仍有布局开销 |
| Watcher，仅位置移动 | 11.18 ms | 程序化同屏移动无明显事件阻塞 |
| Watcher，仅主题切换 | 2675.59 ms | 同步主题 API 约 2.5–2.7 秒 |
| Watcher，仅程序化缩放比例切换 | 15843.80 ms | 明显阻塞，期间存在测试/构建活动，数值不能作为受控基准 |

这些是诊断采样，不是帧率测试，也没有控制所有桌面竞争条件。程序化 DPI 场景仍关闭自动 DPI 感知，并分别调用 `set_widget_scaling` 和 `set_window_scaling`，会进行两轮全局通知，不能把其耗时等同于真实跨屏一次 DPI 变化。最大延迟和 P95 也可能被首帧未完全结束的几何处理影响，不应直接比较为优化百分比。

**尚未解决的具体工作：**

1. 下载页约 200 行各自包含多层 CTk 控件，缩放仍需处理大量布局/绘制；下一步评估只为视口及邻近行创建控件，保留滚动位置、重试/删除操作和现有最多 200 条展示规则，并补回归。
2. Watcher 设置区与主题/DPI 全局更新仍同步触发大量绘制；用最小 Tk/CTk 对照窗口区分基础依赖开销与项目布局开销，物理跨屏时单独记录一次 DPI 通知，不套用两次全局 API 的诊断耗时。
3. 用户报告的横向断层与残影尚无对应录屏和实际显示器对照；需要在原始复现机器检验最新版，不能通过 Python 行为测试证明消失。

任务状态继续为 `IN_PROGRESS`；本轮不是完整关闭 UAV-001。
