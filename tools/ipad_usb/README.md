# iPad USB 直连

这个可选功能在 Windows 本机使用 Apple 设备提供的 USB 服务。iPad 上的 gp.py 在 127.0.0.1:48130 等待电脑，并在 127.0.0.1:8130 提供浏览器入口。它只将请求交给本机 GlassPad，不启用个人热点，不修改系统路由。

## 配置与帧率

USB 默认关闭。在 GlassPad 目录创建或编辑 `config.ini`，将以下选项合并到已有分区，避免重复分区。保存后重启 GlassPad。

```ini
[server]
tablet_usb = true

[display_export]
live_feed_fps = 30
```

帧率可设为 1–60，默认 15。F-16C 支持运行时调整。左右屏与 EHSI 合并传输，静止画面不重复计数。右屏内容不动时可能显示 0 帧。监测页分别显示电脑采集、各屏变化和浏览器解码确认。仅在可信网络使用，USB 模式不会关闭原有局域网服务。

## 第一次使用

1. Windows 安装并打开 Apple 设备。用数据线接入一台已解锁、已信任此电脑的 iPad。在 Apple 设备中确认它已显示。
2. 给 iPad 安装 a-Shell mini。启动 GlassPad，在电脑访问 http://127.0.0.1:8130/static/shared/usb-status.html 查看状态。
3. 将此目录的 gp.py 通过 Apple 设备的文件共享复制到 a-Shell mini 的文稿目录。也可以在启动器点击「USB 设置」下载同一份脚本。已经传入脚本的 iPad 不必重复操作。
4. 在 a-Shell mini 运行 `python3 ~/Documents/gp.py`。保持应用在前台。若显示 USB connected 但内置浏览器未打开，可让 Safari 和 a-Shell mini 同时在前台分屏，在 Safari 中访问 http://127.0.0.1:8130/ 。
5. 可关闭 iPad 无线局域网和蜂窝数据来验证 USB。进入 F-16C 任务并解除暂停，观察监测页中的帧率。画面不变时程序不会重复发送同一帧。监测页的 USB 延迟不包含游戏渲染和显示耗时。

## 故障定位

- 电脑显示“等待 USB 设备”时，检查 Apple 设备是否识别到一台 iPad。不要同时连接多台 Apple 移动设备。
- 电脑显示“等待 iPad 接收端”时，检查 a-Shell mini 中的脚本是否运行。若提示地址被占用，先退出旧脚本。
- gp.py 显示 Waiting for USB 表示本地监听已启动。成功建立电脑连接后显示 USB connected。
- 退出接收脚本可按 Ctrl+C。要停用电脑端 USB 功能，在 config.ini 的 [server] 里将 tablet_usb 改为 false，重启 GlassPad。原局域网服务独立工作。


## 监测方式

启动器显示最近 30 次 USB 握手的往返延迟中位数。点击「USB 监测」查看 P95 和最近 10 秒的图像速率。面板每次完成解码后请求下一帧，电脑只统计 USB 连接中已确认的二进制图像，状态文字、未变化的画面和 Wi-Fi 客户端均不计入帧率。请只打开一个 USB 面板。

## Windows and iPad

USB is opt-in. Merge the settings above into config.ini and restart GlassPad. The F-16C video target defaults to 15 FPS and accepts 1–60. Start with 30. Each decoded strip contains both MFDs and EHSI. The monitor counts changes independently, so a static display can show zero. USB does not disable the LAN server.

Enable tablet_usb = true in the existing [server] section of config.ini. Start GlassPad. Use Apple Devices file sharing to copy gp.py into a-Shell mini Documents once. Keep one trusted iPad connected via USB. Run python3 ~/Documents/gp.py on the iPad and keep a-Shell mini in the foreground. If needed, use Split View and open http://127.0.0.1:8130/ in Safari. The USB stats button opens diagnostics on the PC. Personal Hotspot is not required.
