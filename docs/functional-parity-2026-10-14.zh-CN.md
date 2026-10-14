# Qt 迁移功能一致性核验（2026-10-14）

**后续完成记录：FP-001～013 已补齐，详见 [v3.1.4 补齐与验收](v3.1.4-feature-restoration-2026-10-14.zh-CN.md)；随后 UP-001～007 已接入现有 Qt/core，详见 [v3.2.1 接入与验收](v3.2.1-integration-2026-10-14.zh-CN.md)。以下内容是对 `b79593d` 的首次审计历史，其中“未迁移/未同步”不再代表当前整合版本的状态。**

**首次审计结论：被测快照未全部迁移原有功能，也未同步作者的 v3.2.1。**

正式入口和打包迁移已经完成，但不能据此认定全部业务功能已经保留。完整测试通过、EXE 能启动、界面响应正常，同样不能替代功能逐项验收。本轮只保存快照、核验及整理修复任务，没有修改下载、字幕、监控或 GUI 的生产行为。

## 对照范围与快照

| 对象 | 固定版本 / 提交 | 用途 |
| --- | --- | --- |
| 迁移前原始项目 | v3.1.4 源码基线 `f7332e8639e81af4a3e6efa990887abfd21c3a98` | 判断我们是否遗漏原功能；包括 Modern Browser、Watcher、经典 Tk 回退界面及 CLI |
| 当前成果快照 | `b79593dd726ced6a99863da1e4d950fc081deb3f` | 本轮被核验的 Qt 实现和现有构建 |
| 作者新发布版本 | v3.2.1 / `efb94410bed20e2ca947a963e25d803680e087ea` | 区分新版新增能力与迁移遗漏；没有合并到当前代码 |
| 抓取时上游主分支 | `ee7e9b7` | 比 v3.2.1 多一条 star history 文档提交，业务核验固定到发布标签 |

快照分支为 `archive/uav-001-qt-20261014`。原来的 113 个修改/新增文件已一次性提交，快照包含 221 个 Git 跟踪文件。核验文档和脚本在另一个分支 `audit/functional-parity-20261014` 上维护，归档分支保持原样。仓库没有配置提交身份，因此快照使用仅对该次提交生效的 `Codex <codex@localhost>`，没有修改全局身份、推送远程或创建 PR。

另外保存了源码 ZIP、包含完整历史的 Git bundle、Browser/Watcher EXE、Watcher 便携 ZIP、校验和及 `manifest.json`，放在本轮工作区的外部证据目录 `uav-parity-audit/snapshot`。EXE 和私人配置不加入 Git；构建文件已单独备份。三个构建 SHA256 与 [既有构建记录](known-issues/UAV-001-qt-evaluation.md) 相同。

恢复检查实际从 bundle 克隆到独立目录，HEAD 与快照提交一致；源码 ZIP 校验全部 221 个文件及 ZIP CRC。最初浅克隆产生的 bundle 虽通过 `git bundle verify`，却无法独立克隆：本轮补齐上游历史、重建 bundle，再次独立克隆成功。这次失败保留在外部清单，最终备份才作为可恢复快照。

## 证据如何解读

检查了原项目全部 45 个 Python 源文件，其中 36 个与基线内容相同（忽略换行符差异），9 个有改动；新增模块另外列入机器证据。原 GUI 方法清单、源文件 SHA256 和提取后的核心方法对照见 [核验数据](known-issues/evidence/UAV-011-feature-parity-2026-10-14.json)。

- `DownloadManager` 的原有 33 个方法没有缺失：31 个 AST 相同，`enqueue` 和 `save_csv` 调整为带取消校验的串行入队与不可变快照保存，并增加 5 个方法。
- `SmallToolWorker` 的原有 39 个方法没有缺失：34 个 AST 相同，5 个方法改变存储调用/注入方式。**类的方法还在，不代表原 GUI 会自动调用它们**；自动监控遗漏就是反例。
- 四站解析器、字幕引擎、翻译/密钥存储、身份去重、公共 CLI、数据迁移等大量代码保持旧版实现。源码相同支持“没有在迁移中改写该逻辑”，不能保证网站现状、ASR 质量或设备环境没有问题。
- 下表“保留”表示入口、源码契约和已有离线回归支持该能力；“不一致”有明确对照或实际复现；“待验”表示本轮无法确认完整端到端行为。经典 Tk 功能单独注明，避免误称它们原本都在默认 Modern 界面中。

## 原有功能逐项对照

| 范围 | 原始能力 | 当前核验结果 | 定位 / 证据 |
| --- | --- | --- | --- |
| 入口 | Browser 正式 GUI、默认浏览页、初始网址及目录 | 保留；GUI 改为 Qt Quick | `entrypoints/browse.py`、`apps/qt_tasks.py`；入口回归及四语言 EXE 启动 |
| 入口 | Watcher 独立 GUI、独立便携状态目录 | 保留；GUI 改为 Qt Quick | `entrypoints/watch.py`、`core/paths.py`；Watcher 与 Browser 队列分离回归 |
| 入口 | `uav`、`uav-downloader`、`uav-downloader-cli` 公共命令 | 保留 | `pyproject.toml`、`cli/main.py` / `headless.py`；原源码与 CLI 回归 |
| 入口 | `--url`、`--random`、`--nogui`、输出目录及 CLI 分片线程参数 | 保留 | `cli/args.py`、`test_qt_entrypoints.py`；无 GUI 模式不导入 GUI 框架 |
| 入口 | SSL、异常记录、多进程冻结初始化和字幕诊断 | 保留；完整冻结媒体矩阵待验 | `core/bootstrap.py` 等未改；既有冻结 ASR 记录 |
| 入口 | CustomTkinter 不可用时进入经典 Tk 回退界面 | 已改变；正式 Qt 入口与包不再提供 Tk 回退 | 架构差异；经典界面的独有操作需要补齐到 Qt，见 FP-005/012 |
| 浏览 | JableTV、MissAV、SupJav、Hanime1 切站、分类及搜索 | 保留旧版契约；真实站点现状待验 | `core/browse_service.py`、`ui/qt/browse_controller.py`；解析器未改，控制器回归 |
| 浏览 | Jable 标签分组和标签浏览 | 保留为可过滤标签弹窗 | `ChoiceModel` / `ChoiceFilter`、`BrowsePane.qml`；选择映射回归 |
| 浏览 | Hanime1 关键词、9 类型、9 排序、6 日期、8 时长及 240 标签组合 | 保留 | `HanimeFilters.qml`、`hanime_filter_url()`；条件、草稿、分页及标签回归 |
| 浏览 | 上/下一页 | 保留基本翻页；末页限制不同 | Qt 未保留 `_has_next` 判定；见 FP-006 |
| 浏览 | 输入页码直接跳转 | **未迁移** | 原 `_jump_to_page()`；Qt 仅提供 `turnPage(delta)`；FP-006 |
| 浏览 | 卡片缩略图、标题、时长、选中状态 | 保留 | 异步 `ThumbnailProvider` 和虚拟化 `VideoModel`；既有 QML 集成 |
| 浏览 | 卡片“中字/无码”版本标识 | **未迁移到显示模型** | 原 `_video_version_badge()`；Qt roles 和 delegate 未展示；FP-008 |
| 浏览 | 单选、全选、取消选择、加入队列、立即下载所选 | 保留 | `BrowseController` 四个动作及来源字幕证据回归 |
| 浏览 | 外部浏览器打开影片链接 | 保留 | `BrowsePane.qml` 的 `Qt.openUrlExternally(url)` |
| 下载 | 直接网址下载、支持的列表网址批量抓取 | 保留；列表取消边界有所改进 | `TaskService`、`ListingPool`；批次取消及 epoch 回归。Browser 原有 50 页上限仍在 |
| 下载 | 手动输入无效/不支持网址时先拒绝 | **不一致**：Qt 服务先创建任务，再由下载阶段处理错误 | 同输入执行原 AST 与现服务，原 0 条、现 1 条；FP-004 |
| 下载 | 剪贴板识别、去重、加入队列 | 保留；使用 Qt 主线程剪贴板通知 | `apps/qt_tasks.py`、`TaskService.add_video` |
| 下载 | “全部下载”同时处理输入框内尚未入队的网址 | **遗漏**：按钮只下载已有队列 | 实际 QML 点击：原派发 1 个、现 0 个；FP-002 |
| 下载 | 1–32 同时影片、1–16 每片分片线程 | 保留 | `preferences.LIMITS` 与 QML 控件范围一致；设置及 worker limit 回归 |
| 下载 | 最高/最低/1080/720/480/360 画质、完整标题/代码文件名 | 保留 | 设置值与原常量一致；命名、画质和偏好回归 |
| 下载 | 会话限速；不限速选项 | 保留原逻辑及其已有缺陷 | 原 `_SpeedLimiter` 未改；UAV-005 仍需专项修复，不能据此标为完成 |
| 下载 | 单项重试、活动任务重排、单项移除、全部取消 | 保留旧版生命周期 | `TaskController` → `TaskService` → `DownloadManager`；队列、重试、取消回归 |
| 下载 | 清空全部任务及队列保存 | 保留；增加清空确认与后台原子写入 | QML `clearDialog`、`QueueSnapshotWriter`；保存/关闭失败重试回归 |
| 下载 | 打开下载目的地文件夹 | **未迁移操作入口** | 原 `_open_dest_folder()`，Qt 仅有选择目录/打开队列目录；FP-007 |
| 下载 | 旧队列迁移、历史恢复、任务状态/进度/速度/错误展示 | 保留旧版字段；错误持久化不足仍存在 | CSV、模型回归；UAV-010 仍 OPEN |
| 下载 | 暂停/继续、仅清除已完成 | 原基线就没有，当前也未实现 | 属于 UAV-002/003；不是本轮迁移遗漏，也未因上游新版自动解决 |
| 经典 Tk | 从 TXT/CSV 文件提取网址并批量入队 | **Qt 正式界面未提供** | 原 `legacy/gui.py:MainWindow._import_file()`；FP-005。CLI 读取 `URLS_FILE` 不替代该 GUI 操作 |
| 经典 Tk | 手工网址“只加入清单”、批量选中删除、输出消息面板/清除消息 | **Qt 未提供相同操作组合** | `MainWindow` 原动作；Qt 当前提供单项删除和全部清空；FP-011 |
| Watcher | 四站 513 个监控目标及原稳定 ID | 保留：129 / 102 / 10 / 272 | 原注册表未改；实际 Qt 模型总数及按站数量一致 |
| Watcher | 分类过滤、选择、整站选择 | 保留为过滤列表与“选择可见项” | `WatchTargetFilter`；分组折叠及原分组选取按钮未同形保留，见 FP-010 |
| Watcher | 共享目的地/日期、每站覆盖、已见记录及旧状态迁移 | 保留 | `WatcherStore`、`_resolve_site_settings()`；保存、坏状态及跨站覆盖回归 |
| Watcher | 已有配置启动后自动开始监控 | **未迁移** | 加载有效旧配置后启动次数为 0；原构造流程会安排自动启动；FP-001 |
| Watcher | 间隔 1–168 小时、当地每日时间、立即检查、停止 | 保留 | 原调度/worker 方法及 `WatcherService`；调度、并发检查、停止回归 |
| Watcher | 画质独立于 Browser，文件名/识别/代理等共享偏好 | 保留 | 正式 Watcher 特别路径及不覆盖 Browser 画质/队列回归 |
| Watcher | 原有五种版本偏好与跨站去重 | 保留旧版行为 | `video_identity.py` 未改；`WatcherPane.qml` / 服务验证 |
| Watcher | 日期快捷值及日历选择 | **未迁移**，只剩手填日期 | 原 `_date_presets()` / `_open_calendar()`；FP-009 |
| Watcher | 下次运行/时区提示、下载速度和候选数、活动面板折叠 | **显示能力部分丢失** | 原 `_refresh_progress()` / `_schedule_summary_text()`；Qt `_state` 与 QML 缺相应字段；FP-010 |
| Watcher | 活动日志、扫描页、当前影片、进度 | 基本保留；日志现在有保留长度限制 | `WatcherController.poll()` / `WatcherPane.qml`；不等同于所有原指标已展示 |
| 字幕 | 下载/字幕分开排队，none/ja/en/zh/all 五模式 | 保留旧版核心 | 真实队列和字幕集成回归；既有本地 MP4/HLS → 自动字幕证据 |
| 字幕 | auto ReazonSpeech、quality/balanced/fast Whisper、VAD、模型校验 | 保留原实现；完整质量矩阵待验 | `subtitles/engine.py` 未改；已有 auto/fast 推理记录，不能外推 ASR 质量 |
| 字幕 | 时间轴、SRT sidecar、源字幕证据、用户编辑字幕保护 | 保留原实现 | provenance、quality、源字幕门控、翻译时序回归 |
| 字幕 | 本地翻译及 OpenAI/Anthropic/Gemini/兼容端点配置 | 保留核心及五类提供商设置；真实 API 调用待验 | `SettingsPane.qml`、`preferences`；核心设置/LLM 模块未改 |
| 字幕 | 兼容端点的 DeepSeek/OpenRouter/Groq/Ollama/LiteLLM 快捷预设 | **未迁移快捷选择**；手填端点仍可用 | 原 `_COMPATIBLE_PRESETS`；FP-012 |
| 字幕 | DPAPI/环境变量密钥、留空保留及清除 | 保留；展示模型不回填密钥 | 设置、加密/环境优先级回归及 `preferences.read_translation()` |
| 字幕 | 字幕失败提示/重试及重启恢复 | 旧缺陷仍存在；完整恢复不通过 | 快速模型媒体用例失败仍保留；CSV 错误字段问题见 UAV-010 |
| 设置 | direct/system/manual 代理及支持的代理类型 | 保留；操作布局改变 | 共享配置及代理回归，GUI 通过统一保存动作应用 |
| 设置 | Cloudflare 各域名 Cookie/UA 保存、留空更新及清除 | 保留；真实会话有效性待验 | 原子保存/域名隔离回归；本轮不访问真实站点 |
| 设置 | 四语言、字体和任务状态翻译 | 保留 | 语言模型回归和本轮两个 EXE 的四语言检查 |
| 设置 | 设置页保存 light/dark/system 主题 | 保留；运行时 OS 主题变化跟随待验 | 设置事务回归；QML 只在设置变化时计算 system 配色 |
| 设置 | 快捷主题按钮切换并保存 | **不一致**：只改当前窗口，不保存偏好 | 实际 QML 点击后窗口浅色、磁盘仍 dark；原按钮轮换三态并保存；FP-003 |
| 更新 | Browser 后台检查、手动检查、下载、关闭屏障和替换重启 | 核心保留；本轮只离线核验，真实替换待验 | `UpdateController`、`UpdateService`、`core/updater.py` 及更新回归 |
| 更新 | 检测新版本后主动弹出说明及“稍后”提示 | **未迁移原提示流程**，目前在设置页显示状态 | 原 `_show_update_prompt()`；FP-013 |
| 存储 | Browser 队列位置、打开队列目录、清除已存队列 | 保留 | `SettingsPane.qml`、队列迁移/清空回归 |
| 存储 | 关闭前等待任务/偏好/监控保存，失败可重试 | 保留并增强可见错误处理 | `all_completed` 与三个服务；实际写入失败/关闭交错回归 |
| 发布 | Browser EXE、Watcher EXE、Watcher 便携包、FFmpeg/模型运行依赖 | 构建已存在；本轮重验两个 EXE 启动，全部媒体行为待验 | 源码及构建版本仍 3.1.4；本地文件不是作者 v3.2.1 Release |
| 容器 | Docker/NAS CLI、环境变量和文本 URL 输入 | 静态保留；双架构镜像未在本机重建 | Dockerfile 和 `requirements-docker.txt` 未改；容器依赖没有引入 Qt，本机无 Docker 命令 |
| 渲染 | 同屏拖动/缩放、跨物理显示器及 DPI 变化 | **尚未完成实机验收** | 自动心跳、截图、原生系统命令不能证明物理屏幕撕裂消失；UAV-001 不关闭 |

## 作者 v3.2.1 的新增功能与修复

这是与新版的差距，不归咎于当初遗漏 v3.1.4 原功能。依据已经抓取并固定的 [v3.2.1 源码](https://github.com/Alos21750/UAV-Downloader/tree/v3.2.1)、发布说明和新增测试。

| 编号 | v3.2.1 能力 | 当前快照 | 接入位置及注意事项 |
| --- | --- | --- | --- |
| UP-001 | 本地旧影片字幕、多选影片、字幕单独重试、本地路径不进入网址 CSV | 未同步 | 从新版 Browser 提取任务类型及字幕分派，接入 `TaskService` 和 QML 文件选择；复用引擎、保留队列关闭屏障 |
| UP-002 | 可选慢速/停滞重排，连续 60 秒窗口、最多 3 次、限速排除及旧实例保护 | 未同步 | 新版配置、manager watchdog、字节进度及 source/job phase；不能只增加设置框 |
| UP-003 | SupJav 429 等待 10/20 秒重试 | 未同步 | `core/config.py`、`sites/base.py:fetch_with_mirrors()`；403/CAPTCHA 不是同一种恢复机制 |
| UP-004 | SupJav EVS/VAS/LUC/VOE、来源回退、LUC AES 与 URL/重定向限制 | 未同步 | 完整接入新版 `sites/supjav.py` 及配套核心，保持 Browser/Watcher/CLI 共用 |
| UP-005 | Watcher 移除 50/3 页上限、请求间隔及重复页终止；全部版本分目录下载 | 未同步 | `core/watcher.py`、`video_identity.py`、配置校验和 QML；`all` 当前被规范化成默认偏好。不要混淆 Browser 列表的 50 页限制 |
| UP-006 | 目的地 I/O 错误停止下载/字幕/监控，分片完整写入后原子发布 | 未同步 | 新 `core/storage.py`、base/SupJav、字幕引擎、CLI、两类 worker；保持已验证片段和关闭/保存生命周期 |
| UP-007 | Tk Browser 主线程更新队列及启动中关闭竞态修复 | 机制不能直接套用到 Qt；原始异常环境仍待核验 | Qt 已使用不同的主线程模型/关闭屏障；不能据此声称图像撕裂已消失，也不要给正式 Qt 包重新引入 Tk |

## 真实执行的核验

所有全量测试均使用同一个 Python 3.12.10 环境、隔离 APPDATA/LOCALAPPDATA 和本轮独占的临时目录。

| 检查 | 结果 | 解释 |
| --- | --- | --- |
| 原始 3.1.4 完整测试 | **637 passed / 8.41s** | 固定基线的原测试在其自己的代码上通过 |
| 当前 Qt 完整测试 | **727 passed / 12.22s** | 当前自己的测试通过；不能据此认定功能齐全 |
| 上游 3.2.1 完整测试 | **746 passed / 12.19s** | 固定新版的原测试在其自己的代码上通过 |
| 新增离线一致性检查 | **10 项，7 项不匹配、3 项匹配** | 4 个旧流程差异 + 3 个新版能力差距；另外确认总目标数、各站数和 QML 无警告 |
| 新版 7 组测试对当前源码的兼容性检查 | **37 passed、84 failed、2 个收集错误** | 缺少新版 API/模块及行为；不等同于 84 个独立产品缺陷 |
| 当前 Browser EXE / Watcher EXE 各四语言 | **8/8 启动、队列保存、正常退出通过** | 全部 `ready=true`、`errors=[]`；这不是冻结 GUI 的全功能验收 |
| 快照恢复 | **通过** | 独立克隆 HEAD 一致；源码 ZIP 221 文件和 CRC 通过；构建文件摘要一致 |

兼容性分组：本地字幕 7 failed；慢速重排 35 failed；SupJav 28 passed/30 failed；429/Cloudflare 7 passed/5 failed；Watcher 页数/全部版本 2 passed/7 failed；存储和 Watcher 存储两组因为缺少 `core.storage` 无法收集。部分断言依赖上游内部方法/monkeypatch 位置；修复时应适配到提取后的 core，并用用户可观察行为验收，不只追求同名 API。

本轮环境最初未安装 pytest，补齐 `pytest 9.1.1`、`pytest-timeout 2.4.0`；环境中另有 `pytest-mock 3.16.0`。第一次默认 pytest 临时目录被系统权限拒绝，之后改用本轮独占目录，全量检查才通过。最初直接执行外部上游测试还被上游 `conftest.py` 改写导入路径，结果实际上测了上游自己，**该轮全通过结果已排除**。最终检查复制字节完全一致的测试到独立目录、截断外部 conftest 搜索，并预先断言实际加载的是当前 `src/uav_downloader`。参考测试还需要隔离便携状态：仅设置 APPDATA 无法隔离“应用旁边”的文件。最初产生的 10 条合成网址记录已备份并按摘要/全部合成 URL 校验后清理；最终脚本在导入 Watcher 前将便携状态定位到本次临时目录，消除夹具间影响。这些修正写入可重复运行的脚本。

原始输出保留在外部证据目录；仓库只保存移除私人路径的摘要、源码清单、断言结果、测试 SHA256 和快照 manifest。此前的真实回环媒体与字幕验证继续作为历史证据，见 [UAV-001 Qt 记录](known-issues/UAV-001-qt-evaluation.md)；本轮没有重跑真实网站、模型质量矩阵、API 翻译、物理拖动/跨屏或 CI 发布。

## 修复方案与执行顺序

1. **保持归档快照不变，另建基于 v3.2.1 的整合分支。** 以作者的新核心为基础重新接入 Qt；复用不可变模型、串行命令、存储 actor、生产者取消 epoch 及关闭屏障。避免直接把旧版 `task_queue.py` / `watcher.py` 覆盖新版逻辑。
2. **先同步 UP-006、UP-003/004。** 统一三种入口的存储失败语义、媒体处理和站点解析，再迁移队列/监控功能。逐组适配并通过新版测试，保持失败不会标记成功、不会切来源继续向失效磁盘写入。
3. **同步 UP-001/002/005。** 给 Qt 加上新任务类型/设置/版本选项，同时移植完整生命周期。保留不同来源不混接、旧任务回调隔离、本地字幕不写 URL CSV 及 all-version 目录规则。
4. **优先恢复 FP-001/002。** 在配置加载及必要的首次语言选择完成后按原规则自动监控，且不会启动两个 worker；“全部下载”先处理输入框网址，再派发已有队列，列表生产者沿用统一取消机制。
5. **恢复 FP-003/004/005/006/007/008/012。** 主题使用统一偏好事务并轮换三态；网址先做支持校验；补文件导入/只入队/多选删除、页码跳转和末页限制、目的地打开、版本 badge。按钮的 QML 实际点击需要进入验收用例。
6. **恢复 FP-009/010/013/014 的界面能力。** 保持原日期、分组、排程/时区/速度/候选数和日志查看操作，加入翻译预设及更新提示；布局可变，操作能力和结果应一致。
7. **重新整理 UAV-002～010 的新版复现状态。** 先判断上游已经覆盖哪些修复，保留未解决的测试和计划；不能把“作者修了很多问题”直接等同于这些本地任务全完成。
8. **最后验收并打包。** 当前/上游回归、实际 GUI 操作、真实站点与媒体/字幕矩阵、冻结包和原始视觉环境分别检查。所有对应功能通过后再宣称迁移完整；UAV-001 的物理视觉验收另行满足。

逐项执行和完成标准见 [UAV-011 修复任务](known-issues/UAV-011-feature-migration-parity.md)。

## 复现入口

在仓库根目录，使用两个固定版本的独立检出目录，不要切换当前工作区或覆盖个人配置：

```powershell
git worktree add --detach ../UAV-Downloader-original-3.1.4 f7332e8639e81af4a3e6efa990887abfd21c3a98
git worktree add --detach ../UAV-Downloader-upstream-3.2.1 v3.2.1
$env:PYTHONIOENCODING = 'utf-8'
./.venv/Scripts/python.exe tools/manual/check_feature_parity.py --original-root ../UAV-Downloader-original-3.1.4 --upstream-root ../UAV-Downloader-upstream-3.2.1 --reference-tests --output ./build/parity-audit/recheck/report.json
```

脚本加载生产 QML 和真实存储/命令服务，使用临时配置与记录派发的 worker，不访问网站、不下载模型。它退出 0 只代表报告成功生成；验收应读取 `checks[].matches`、`upstream_reference_tests` 和本表的静态/待验项目。修复后去掉“未同步/未迁移”项之前，需要补齐新场景，而不是改掉旧基线或删除失败记录。
