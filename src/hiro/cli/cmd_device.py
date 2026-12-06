"""桌面设备选择接口。"""

from hiro.cli import client
from hiro.cli.registry import Arg, Risk, command


@command("device list", Risk.READ, "搜索连接到电脑的 Android 设备并列出可用后端", agent=False)
def _list(a: dict) -> dict:
    return client.data("device/list")


@command(
    "device select",
    Risk.READ,
    "保存育成设备；任务或串流运行中拒绝切换",
    agent=False,
    args=(
        Arg("--backend", "设备后端", required=True),
        Arg("--serial", "ADB 序列号或地址", default=""),
        Arg("--library", "已有账号资料库的制作人 ID；空字符串改为自动识别，省略保持原绑定"),
    ),
)
def _select(a: dict) -> dict:
    return client.data("device/select", a)


@command(
    "device prepare",
    Risk.READ,
    "准备所选 scrcpy 屏；已有游戏须确认退出后重建（桌面内部接口）",
    agent=False,
    args=(Arg("--confirm-restart", "用户已确认退出当前游戏并在虚拟屏重建", type="bool", default=False),),
)
def _prepare(a: dict) -> dict:
    return client.data("device/prepare", a)
