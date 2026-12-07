# UAV Downloader · NotMort1s fork

这是面向 Windows 的 UAV Downloader 定制版。Browser 和 Watcher 采用 Qt 工作区。本版集中改进了 Hanime1 创作者追踪、批量浏览下载、任务管理和连接排查，并从 **`1.0.0`** 开始独立编号。

**[Windows 下载与发布记录](https://github.com/NotMort1s/UAV-Downloader/releases)** · [原始项目](https://github.com/Alos21750/UAV-Downloader)

## 本 fork 已实现的功能

### Hanime1 创作者追踪

- **按作品创作者识别。** 从作品卡片右键菜单、作品链接或现有下载文件识别创作者。能确认归属的作品可纳入追踪，归属不明的文件单独列为待确认。已扫描且已归入名单的本地文件可跳过重复处理。
- **批量管理名单。** 在「追踪」管理白名单和黑名单，可批量加入已识别的作者、移动或移除作者，也可清空名单。发现页会显示可识别的作者及其名单状态。
- **查看检查进度和结果。** 白名单先建立已有作品基线，之后可单独检查一个作者或检查全部作者。界面会显示逐项进度和结果，并区分未处理的作品与已有下载任务的作品。
- **自行选择下载方式。** 可以控制启动时是否检查，以及发现新作品后静默下载、确认后下载或停用订阅下载。订阅任务沿用 Browser 的默认下载设置、重复处理和下载记录，并标明订阅来源。黑名单的下载拦截和全选过滤也可以配置。

### 浏览、下载与排查

- **发现页展示下载状态。** 「下载中」表示作品已进入下载队列，「下载过」表示曾成功完成下载任务。删除本地文件后，下载记录仍可用于识别。批量选择可以按设置跳过已有任务或黑名单作者的作品。
- **批量选择与提交。** 可选择本页或扫描后续搜索结果。提交时可核对重复项和保存位置，将作品存入待下载，或立即下载。长操作会显示进度，下载记录可按任务状态查找。
- **Hanime1 连接诊断。** 加载失败后可重试并复制连接详情。详情区分 Cloudflare 验证、限流、超时、代理、DNS 和 TLS 等情况。Hanime1 可以使用软件中已配置的站点会话。
- **分类计划与后台运行。** Browser 可将适用的网站分类交给 Watcher。Watcher 支持间隔或每日定时检查、手动检查和进度查看。定时检查需要 Watcher 保持运行。

Browser 的可用站点与操作因网站而异，包含 JableTV、MissAV、SupJav、Hanime1、Huangguo 和 Pornhub。Pornhub 的来源与可用范围见 [站点说明](docs/pornhub.md)。桌面程序也保留了[本机日语识别和字幕翻译](docs/ai-subtitles.md)，Docker / CLI 支持批量网址和可选的 Web 队列。

建议搭配 [VideoCull（官网）](https://videocull.app/) 使用，在下载后快速预览和整理本地视频，找出重复或画面相似的文件。

## 安装与升级

| 文件 | 用途 |
| --- | --- |
| `UAV_Browser.exe` | 浏览、搜索、批量下载、查找下载记录及追踪 Hanime1 创作者。 |
| `UAV_Watcher.exe` | 定时检查选定分类并下载符合条件的新作品。 |
| `UAV_Watcher_portable.zip` | Watcher 便携版。完整解压后运行。 |
| `UAV_SHA256SUMS.txt` | 校验同一 Release 中的 Windows 文件。 |

Windows 发布文件内含 FFmpeg。下载后可参照 [Windows 下载与校验说明](WINDOWS_SECURITY.md)。如果备用包也被检测，请停止运行并报告。

第一次迁移到独立版本时，先关闭程序并备份原 EXE，再手动替换。继续使用原来的下载目录、队列路径和启动参数。版本号和 Git 标签分别采用 `1.0.0` 与 `v1.0.0` 格式。更新器读取本仓库最新的正式 Release，并兼容旧的 `fork-vX.Y.Z` 标签。可在设置中检查更新或关闭启动时的更新检查。

## 从源码运行

```powershell
python -m pip install -e ".[dev]"
uav-browser
# 在另一个终端运行 Watcher
uav-watcher
```

使用 Python 3.12。从源码运行下载和字幕功能需要 FFmpeg。Windows 发布构建使用 [windows-build 工作流](.github/workflows/windows-build.yml)。需要 NAS、Docker 或命令行用法时，参阅 [Docker / CLI 文档](docs/docker-cli.md)。

## 来源与许可

本项目衍生自 [Alos21750/UAV-Downloader](https://github.com/Alos21750/UAV-Downloader)，采用 [Apache License 2.0](LICENSE)。第三方组件见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。[English](README.en.md) 和 [日本語](README.ja.md) 保留上游说明，本 fork 的功能与发布信息以本页为准。
