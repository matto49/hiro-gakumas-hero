# Android 虚拟屏后端（`adb-virtual`）

使用 `HIRO_DEVICE=adb-virtual` 可将游戏运行在 Android 开发者选项的「模拟辅助显示设备（overlay display）」上，使截图、点击、滑动和输入都定向到该虚拟屏，不占用主屏。

## 前提条件

- 设备已开启开发者选项与 ADB 调试（USB 或无线调试均可），电脑端 `adb` 可用（可通过 `HIRO_ADB_PATH` 指定路径）。
- 设备系统支持通过 `settings put global overlay_display_devices` 创建辅助显示，且 `adb exec-out screencap -d <display-id>` 能返回非空画面。若某设备的系统限制导致虚拟屏 `screencap -d` 返回空数据，请改用普通主屏模式 `HIRO_DEVICE=adb`。

## 使用方法

1. 连接并授权设备。若仅连接一台在线 ADB 设备，可省略 `HIRO_ADB`；连接多台时需通过 `HIRO_ADB` 指定 `adb devices` 中的序列号或 `ip:port`。
2. 可选：通过 `HIRO_ANDROID_OVERLAY` 自定义叠加显示参数（缺省为 `720x1280/320`）。
3. 运行准备命令创建虚拟屏（若尚未开启）并在该虚拟屏启动游戏，随后启动初星助手或 CLI：

macOS / Linux（bash / zsh）：

```bash
export HIRO_DEVICE=adb-virtual
# 多台设备时指定序列号或 ip:port
# export HIRO_ADB='<serial>'
hiro-android-display
# 或：python -m hiro.devices.prepare_android
```

Windows PowerShell：

```powershell
$env:HIRO_DEVICE = 'adb-virtual'
# 多台设备时指定序列号或 ip:port
# $env:HIRO_ADB = '<serial>'
hiro-android-display
# 或：python -m hiro.devices.prepare_android
```

从同一终端启动初星助手或现有 CLI 命令即可；若先前用其他设备模式运行过后台服务，先执行 `hiro service stop` 再切换。

## 停用与注意事项

- 保持设备解锁，避免锁屏或息屏导致虚拟屏停止出图。
- 若浮窗抢占虚拟屏焦点，先将焦点切回游戏。
- 准备命令会允许该虚拟屏跟随游戏切换横竖屏；此设置随虚拟屏复用，不改手机主屏。LIVE 后的选照片、回忆生成与结果页仍可能是横屏，由结算流程处理。如果结果已保存、到了首页或本战开始确认页后游戏仍请求横屏，会重开游戏并回到竖屏首页，再交回后续流程；育成和照片生成过程中不重启。
- 停用虚拟屏时，在开发者选项将「模拟辅助显示设备」设回「无」，或执行：

```bash
adb shell settings delete global overlay_display_devices
```
