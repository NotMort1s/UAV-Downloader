# Pornhub 首页、推荐与 Cookie 接入判断

日期：2026-11-14。按用户最新决定，直连访问属于用户网络环境，视作关闭，不再作为站点兼容性待修缺陷。本轮仅分析及读取公开页面，未修改生产代码、读取用户浏览器 Cookie 或登录用户账号。

## 当前入口的实际含义

源码 `PornhubBrowser.CATEGORIES[0]` 将“热门”映射到 `/video`；`fetch_listing` 默认选第一项。当前列表请求每次新建 curl_cffi Session，不读取账号 Cookie，也没有持久化游客 Cookie。

使用项目当前代理、独立匿名会话读取公开页面：

| 路径 | 本次观察 | 实现判断 |
| --- | --- | --- |
| `/` | 官方首页，主要视频区 `singleFeedSection`；没有 `videoCategory` | 需要独立首页解析，不能直接套现有严格列表检查 |
| `/video` | 主要列表 `videoCategory`，标题为 Recently Featured | 当前“热门”标签不准确，适合改为近期精选 |
| `/video?o=ht` | 标题 Hottest、带当前出口地区 | 可作为公开热门入口，地区相关不等于账号个性化 |
| `/recommended` | 匿名也能访问，有视频卡片及自身分页 | 有内容或 HTTP 200 不能证明登录/个性化已生效；当前白名单未支持此路径 |
| `/subscriptions` | 匿名欢迎页面，亦有部分卡片 | 不能将这些卡片误判成用户订阅内容；需登录后专门验证 |

这些是当前会话下的观察，页面和地区展示会变化。详情保存在 public-compare.json、public-details.json 和 hot-feed.json。没有下载视频、缩略图或保存整页 HTML。

## 官方说明与判断

官方 [Cookie Notice](https://www.pornhub.com/information/cookie-notice)说明 Cookie 用于记忆偏好、个性化内容和推荐。未登录也可能依赖游客 Cookie 进行一定个性化，不能简单断言未登录始终完全没有偏好。

官方 [What is my feed?](https://help.pornhub.com/hc/en-us/articles/4419873200147-What-is-my-feed)说明订阅 feed 需登录且有订阅；推荐依赖官网 Personalized Recommendations 设置及相关 Cookie 同意选择。不能自动修改用户同意设置，也不能把“已登录”当成“已启用个性化推荐”。

Cookie 接入技术可行：[yt-dlp FAQ](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp)支持 Netscape Cookie 文件及浏览器 Cookie；本机已安装的 curl_cffi 支持 CookieJar。项目字幕设置已有 Windows 用户级 DPAPI 加密实现，可抽取通用保护能力，保留旧凭据兼容性；站点 Cookie 使用独立格式、用途标识和长度限制，不能直接借用 API key 的字段和限制。DPAPI 依据见 [Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)。

恢复会话后可沿用官网已有账号偏好，但不保证静态抓取结果与浏览器渲染、实验分组、实时排序一模一样；UAV 内浏览/下载是否影响官网观看偏好，也需另行验证。

## 方案比较

| 方案 | 判断 |
| --- | --- |
| 由用户本地导入仅此站点的 Netscape cookies.txt | 建议一期采用。范围清楚，能复用现有浏览器登录，不接收账号密码；源文件由用户管理，应用导入后加密保存，不自行删除用户源文件 |
| 自动读取浏览器 Profile | 可作为后续便捷方式。Chrome/Edge 在 Windows 存在锁库及加密兼容问题；不承诺所有浏览器均可一键读取，不要求关闭浏览器安全机制 |
| 内嵌 WebEngine 登录 | 可后续研究。支持互动登录，但会引入浏览器运行时、打包及维护成本，站点仍可能拒绝该浏览器环境 |
| UAV 本地推荐或持久游客会话 | 可独立补充；游客会话能保留其站点偏好，本地推荐也能利用应用交互，但两者均不能代替官网账号的订阅与已有偏好 |

## 建议的一期范围

1. 增加首页、我的推荐、我的订阅，保留近期精选、热门、最新和分类。首次默认官网首页，后续记住用户选择。各入口使用官网实际分页；推荐列表仅展示其确实支持的筛选能力。
2. 设置增加 Pornhub 会话区域：导入 cookies.txt、验证、替换/清除；状态至少区分未配置、已登录、登录但推荐未启用、会话失效、验证失败/未知。验证不能只看 Cookie 是否存在或 HTTP 200；推荐设置由用户在官网选择。
3. Cookie 仅接受本站相关域；保留 Domain、Path、Secure、Expires 和 host-only 语义。只在对应请求中按 CookieJar 规则发送；逐跳检查重定向，不把整份登录 Cookie 放进通用头或发送到任意媒体 CDN。列表请求和 yt-dlp 解析统一使用同一会话身份与代理策略。
4. 本地持久化使用 Windows 用户级加密，提供仅本次会话模式；Cookie 不进入普通偏好、队列、下载 manifest、日志或诊断导出。现有 cf_clearance 的明文配置不适合承载账号会话。
5. 账号切换/清除时更新会话版本、取消旧请求并清除对应私有列表缓存；后台旧结果不得覆盖新账号视图。失效时明确提示，避免悄悄退回游客内容却仍标称“我的推荐”。

## 实施与验收顺序

先实现会话存储/导入和登录验证，完成域范围、重定向、加密持久化、退出清除与过期测试；再通过用户本地配置的账号做小试点，对照官网验证身份、推荐开关和订阅内容。确认后接入 Browser 首页/推荐/订阅及分页，回归公共分类、筛选与下载。Watcher 的账号订阅同步可后续独立扩展。

本轮未进行真实账号验证，不能认定“导入某个 Cookie 就已经获得该账号推荐”。

浏览器自动导入的限制参考 [yt-dlp issue #10927](https://github.com/yt-dlp/yt-dlp/issues/10927)；不采用关闭应用绑定加密等方式作为默认解决方案。
