# UAV-009：直链下载保留进度与恢复

状态：`OPEN`。优先级：P2。完成前依赖：UAV-004、005、008。范围：SupJav 直链、Hanime1 继承的直链实现及关闭/重试行为。证据：已离线确认 cleanup=False 仍删除部分文件。

**问题与定位**

直链入口先删除 `.part`，异常和取消路径再次删除。串行 Range 在一次运行内能恢复连接中断，不代表跨任务/跨重启续传。并行实现预分配全长文件，文件大小不能代表已完成量。

- [supjav.py](../../src/uav_downloader/sites/supjav.py)：`SiteSupJav._download_direct`、`_download_direct_ranges`、`_download_direct_serial`、`_safe_remove`、`start_download`。
- [hanime1.py](../../src/uav_downloader/sites/hanime1.py)：`SiteHanime1` 继承关系；[base.py](../../src/uav_downloader/sites/base.py)：停止与输出路径。

**离线复现**

1. 构造无网络的 `SiteSupJav` 实例，目的地指向 tmp_path。
2. 替换 `_download_direct_ranges()`：写入少量 `.part` 字节，调用 `cancel_download(cleanup=False)`，返回部分完成字节数。
3. 执行 `_download_direct()`；基线返回取消结果并删除 `.part`。
4. 另预建 `.part` 再进入该方法，观察入口删除；新增测试不能只覆盖一次运行内的 Range 重试。

**实施步骤**

1. 沿用 UAV-004 的缓存归属和输出锁；将部分媒体文件纳入任务拥有的缓存。持久化总长度、ETag/Last-Modified（如有）、资源身份、已完成区间及校验信息。
2. 暂停、正常退出和可恢复失败保留已验证数据；明确放弃时才在 UAV-008 回收完成后删除。不要为串行回退无条件丢弃全部可信区间。
3. 恢复前探测资源，校验 Range、Content-Range 和长度/版本标识。适用时采用 If-Range；处理 200/206/416、重定向、URL 签名刷新和资源变更。无法证明资源一致时不拼接旧字节，明确说明需要重下。
4. 并行下载保存区间完成状态和必要的区间校验；只调度缺失区间，不能把预分配文件的全长视为进度。数据与区间清单按可恢复顺序落盘。
5. 串行续传也验证源文件版本及准确偏移；不支持 Range 时给出明确行为，保留“此源需要重新下载”的提示。
6. 只有全部预期区间验证通过后原子发布；已知总长必须精确匹配，不接受缺少尾部的近似完成。无可靠总长时定义可验证的完成条件并记录限制。
7. UAV-002 通过统一暂停/继续协议使用此能力；不在本任务复制 UI 状态机。

**测试与验收**

扩展 [test_supjav.py](../../tests/test_supjav.py)、[test_hanime1.py](../../tests/test_hanime1.py)；使用合成字节流和伪 HTTP 响应。

- [ ] 串行/并行暂停或关闭后 `.part` 与清单保留，新实例只请求缺失内容。
- [ ] 进度按有效区间计算；预分配、稀疏洞和未提交区间不会被当作完成。
- [ ] ETag/长度变化、错误 Content-Range、200 回退、416、无 Range 支持均有明确且安全的结果。
- [ ] 签名 URL 刷新且资源可验证一致时能恢复；无法证明一致时不会混合文件。
- [ ] 清单/数据落盘边界失败可以安全恢复；取消后清理遵守所有权和线程回收顺序。
- [ ] 成品与受控源字节完全一致，SupJav 和 Hanime1 继承路径均通过。
- [ ] HLS→直链降级不会错误复用 HLS 缓存或误报请求清晰度已满足；实际降级信息可见。

执行记录：未开始；HTTP 区间清单及恢复协议待实现。
