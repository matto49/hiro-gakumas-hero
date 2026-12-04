# 用 Android 真机的虚拟屏连接初星助手

真机用 `HIRO_DEVICE=adb-virtual`。这个后端把游戏启动到 Android 开发者「模拟辅助显示设备」创建的画面，截图、点击、滑动和打字都发给该虚拟屏；无法确认虚拟屏时会停，不会点手机主屏。已有模拟器和普通 ADB 的入口不变。

**兼容性：需要设备支持用 `screencap -d` 从虚拟屏取图。**

- 三星 SM-S9480（Android 16）：虚拟屏成功抓取 720×1280 的设置页；未验证培育。
- 无物理屏的三星 Galaxy Tab S8+（SM-X808U，Android 14）：能在虚拟屏打开游戏，但指定该虚拟屏取图时返回 0 字节。

## 无头设备优先使用主屏模式

没有物理屏的设备，如果 Android 主显示仍能正常出图，建议改用普通 ADB 主屏模式：

```powershell
$env:HIRO_DEVICE = 'adb'
$env:HIRO_ADB = '<adb devices 查到的序列号>'
```

切换前等当前任务结束，退出助手并运行 `hiro service stop` 停止旧后台服务。关闭先前为该设备创建的虚拟屏，把游戏留在 Android 主显示；从同一终端打开助手，再用「检测连接」确认能抓到主屏画面。主屏模式的截图和输入都用主显示，无须运行 `prepare_android`。虚拟屏模式取图失败时不会自行切到主屏。

## 配置虚拟屏

1. 手机上打开开发者选项和 USB 调试。用数据线连接电脑，解锁并允许 USB 调试。电脑需要 Android SDK Platform Tools 的 `adb`。
2. 在初星助手的 Python 环境运行下面的命令。只有一台 USB 设备可省略 `HIRO_ADB`；多台时把序列号填进去，可从 `adb devices -l` 查到。
3. 从同一个终端启动桌面助手或 CLI，确认「检测连接」显示 Android 虚拟屏。曾用其他设备模式启动过助手时，先退出没有任务在跑的旧窗口和服务（`hiro service stop`）。

Windows PowerShell：

```powershell
$env:HIRO_DEVICE = 'adb-virtual'
$env:HIRO_ADB = '<adb devices 查到的序列号>'
python -m hiro.devices.prepare_android
# 在这个终端启动桌面助手或运行现有的 hiro 命令。
```

准备命令只打开游戏，不开始培育。它会使用已有的单个叠加显示，或按助手的竖屏逻辑画布创建一个。屏幕形状由设备层检测，点击坐标从截图的逻辑坐标换算回该显示的像素。Android 的输入显示 ID 和 SurfaceFlinger 截图 ID 分别从系统读取，不要求它们相同。

有些系统在锁屏或息屏时停止给虚拟屏出图，或不允许把游戏投到辅助显示；请保持手机解锁。有浮窗抢焦点时，先把焦点交还给虚拟屏中的游戏。测试时确认同一块虚拟屏可抓图并接收输入，再开启培育。停用时在手机开发者选项把「模拟辅助显示设备」设回关；助手不会自动关闭手机上的游戏。
