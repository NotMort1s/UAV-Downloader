# 私有仓库迭代与上游迁移

2026-10-14 建立自己的 `main` 主线，基于已验证的 v3.1.4 Qt 补齐成果 `f0e5ace`，保留源仓库历史、既有发布标签及各阶段的归档分支。上游 v3.2.1 仍按 UAV-012 后续接入；上游标签存在不表示其业务改动已合入主线。

2026-10-14 后续迁移：固定作者 v3.2.1 已通过整合分支接入共享 core 与 Qt；合并提交 `e48561d` 保留双方历史，迁移前快照为 `archive/pre-v3.2.1-qt-20261014` / `42d2b03`。具体范围、验证及新版构建见 [v3.2.1 接入记录](v3.2.1-integration-2026-10-14.zh-CN.md)。以下流程继续适用于后续版本；既有作者标签没有移动。

| 名称 | 地址 / 用途 |
| --- | --- |
| `origin` | `https://github.com/1of3ibuprofen/UAV-Downloader.git`，自己的私有仓库 |
| `source` | `https://github.com/Alos21750/UAV-Downloader.git`，获取作者更新 |
| `main` | 自己的迭代主线，跟踪 `origin/main` |
| `archive/uav-001-qt-20261014` | `b79593d`，功能审计前固定快照 |
| `audit/functional-parity-20261014` | `60bb1a9`，首次功能核验及修复方案 |
| `fix/v3.1.4-feature-parity` | `f0e5ace`，13 项迁移遗漏补齐及验收记录 |

本地 `master` 保留原基线，仍跟踪 `source/master`，用于对照；自己的开发在 `main` 或从它创建的工作分支进行。仓库本地配置 `remote.pushDefault=origin`、`push.default=simple`，常规推送发往自己的仓库。

## 日常迭代

```powershell
git switch main
git pull --ff-only origin main
git switch -c fix/具体问题
# 实现、测试、提交，再将工作分支合入自己的 main
git push -u origin fix/具体问题
```

归档分支保持固定，需要新快照时另建分支或标签。既有作者标签保留原始指向；自己的构建或发布使用独立名称，例如 `private/v3.1.4-qt-日期`，避免与作者未来的标签重名。

## 接入作者版本

```powershell
git fetch source --tags
git switch main
git pull --ff-only origin main
git switch -c integrate/source-v3.2.1
```

然后按 [UAV-012](known-issues/UAV-012-upstream-v3.2.1-integration.md) 在整合分支迁移固定版本的改动。通常使用合并保留上游历史，也可以按任务挑选提交；本项目已经提取下载核心并改为 Qt，不能用作者的 Tk 文件直接覆盖现有 core/Qt 实现。整合、冲突处理和回归完成后再合入自己的 `main`，推送 `origin`。获取更新和合入主线是两个独立步骤。

首次迁移向空的私有仓库推送主线、三个归档/审计/修复分支及全部已有标签；使用普通原子推送，保留各提交指向。之后按实际变更推送相应分支和自己的标签，常规迭代不使用 `push --mirror`。

## 私有仓库工作流

- Windows 构建触发分支改为 `main`；固定依赖、完整回归、三个构建与启动检查保持原流程。产物在本仓库 Actions 工件中获取；本次仓库初始化不是一次 Release 发布。
- 私有仓库的常规构建跳过 artifact attestation，仍生成校验和及构建工件；公开仓库保留原 attestation 步骤。[GitHub attestation 说明](https://docs.github.com/en/actions/concepts/security/artifact-attestations)
- Docker 镜像发布及星标图更新在私有仓库只允许手动触发；普通推送和定时事件不会执行相应任务。镜像自动发布不作为保存源码历史的一部分。
- 历史标签按一次推送保存。GitHub 不为一次推送超过三个标签创建标签 push 事件，因此初始化不会逐个运行历史标签的镜像发布工作流。[GitHub push 事件说明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#push)

Git 分支历史与标签不包含旧 GitHub 仓库的 Issues、PR、Actions 工件或 Release 二进制附件；这些不属于本次源码历史迁移。已有本机快照和可运行构建另见 [v3.1.4 补齐与验收](v3.1.4-feature-restoration-2026-10-14.zh-CN.md)。
