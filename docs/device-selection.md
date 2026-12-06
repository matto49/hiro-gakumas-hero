# 选择育成设备

在「设置 → 游戏」选择设备并点击「使用此设备」。首次设置、开局页和首页的开始培育窗口也提供入口。

- 点击「搜索设备」读取 `adb devices -l`，可按设备名或序列号筛选。离线或未授权的设备不可选；也可填写已配对的无线 ADB 地址。
- Android 推荐 scrcpy 虚拟屏。MuMu、雷电、Windows DMM 和 macOS PlayCover MaaTools 保留独立入口；只有旧 ADB 主屏采集放在「不推荐」折叠项中。
- 选择保存在 `HIRO_HOME/device.json`，后续连接和任务使用同一设备。尚未在 UI 选择时，沿用原环境变量配置。
- scrcpy 保存后连接游戏；已经保存过的设备可点「连接游戏」。没有游戏时，在虚拟屏启动；游戏已在当前虚拟屏时直接复用。
- 游戏正在其他屏运行时，提示「检测到已有游戏，建议在虚拟屏重建游戏。」。只有点击「重建游戏」才退出所选设备上的游戏并重新启动；点击「取消」不退出、不迁移。
- 任务或画面连接使用中不允许切换设备或重建；请先结束相应操作。「检测连接」仍是只读检查，不负责启动或退出游戏。

桌面内部命令：`device list`、`device select --backend scrcpy --serial <序列号>`、`device prepare`。`device prepare --confirm-restart` 仅由玩家点击确认后调用，不提供给对话助手自行确认。

## 为什么建议重建游戏

2026-12-06 在小米 14（23127PN0CG，Android 16 / API 36）、游戏 3.6.0、scrcpy-server 5.0.1 上观察到：

| 操作 | 结果 |
|---|---|
| 把主屏上已运行的游戏直接移到虚拟屏 | 进程约 258 ms 后退出；系统退出记录为 `SIGNALED`、status 9 |
| 虚拟屏匹配主屏 DPI；改用启动 Intent；再匹配主屏 1200×2670 / 480 DPI | 三次尝试仍退出，退出记录同为 `SIGNALED`、status 9 |
| 出现重建提示后点击「取消」 | 原 PID 21054、任务 2048 仍在主屏 display 0 |
| 点击「重建游戏」 | 确认后的退出记录为 `USER REQUESTED / FORCE STOP`；新 PID 21914、任务 2051 位于 display 60，持续收到 720×1280 画面，助手识别到首页 |

主屏报告 HDR / wide color gamut，虚拟屏没有；该游戏 Activity 的 `configChanges=0x40003fff` 未包含 `colorMode`（0x4000）。这与跨屏配置变化有关，但日志不能确定是谁结束了进程，也不能把这一现象推广到所有 Android 设备。因此使用建议和明确确认，不静默强停或反复尝试迁移。Android 的配置变更说明见 [Activity configChanges](https://developer.android.com/guide/topics/manifest/activity-element#config)。

三星平板 SM-X808U 的独立验收：可选择设备、在虚拟屏唤起游戏并串流，助手识别到登录奖励弹窗。三星与小米均完成连续 30 帧读取；此处验证连接、串流和识别，不代表完整育成验收。
