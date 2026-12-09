import json
from types import SimpleNamespace as NS

from hiro.devices import device_name
from hiro.devices import selection as sel
from hiro.devices.scrcpy_session import is_scrcpy_device

import pytest


@pytest.fixture(autouse=True)
def isolated(hiro_home, monkeypatch):
    for key in (
        "HIRO_DEVICE",
        "HIRO_ADB",
        "HIRO_SCRCPY_SESSION",
        "HIRO_SCRCPY_SESSION_OWNER",
        "HIRO_SCRCPY_DISPLAY",
        "HIRO_SCRCPY_START_APP",
    ):
        monkeypatch.setenv(key, "")
    from hiro.devices import scrcpy_session as ss

    monkeypatch.setattr(ss, "find_active_session", lambda **kw: None)


def inventory():
    return {
        "backends": [{"id": "scrcpy", "available": True}, {"id": "adb", "available": True}],
        "devices": [
            {"serial": "USB-ONE", "name": "Xiaomi", "state": "device"},
            {"serial": "USB-TWO", "name": "Tablet", "state": "unauthorized"},
        ],
    }


def test_discovery_parses_all_states_without_connecting(monkeypatch):
    calls = []
    monkeypatch.setenv("HIRO_ADB_PATH", "owned-adb")
    text = b"List of devices attached\nUSB-ONE device product:x model:Xiaomi_14 device:x\nUSB-TWO unauthorized\n192.168.0.9:5555 offline\n"

    def run(argv, **kw):
        calls.append(argv)
        return NS(returncode=0, stdout=text, stderr=b"")

    monkeypatch.setattr(sel.subprocess, "run", run)
    out = sel.discover()
    assert calls == [["owned-adb", "devices", "-l"]]
    assert not out["configured"]
    assert [d["state"] for d in out["devices"]] == ["device", "unauthorized", "offline"]
    assert out["devices"][0]["name"] == "Xiaomi 14"


def test_save_selection_reaches_device_factory_and_preserves_matching_session(hiro_home, monkeypatch):
    monkeypatch.setattr(sel, "discover", inventory)
    mgr = NS(home=hiro_home, current=None)
    sel.select(mgr, {"backend": "scrcpy", "serial": "USB-ONE"})
    assert json.loads((hiro_home / "device.json").read_text(encoding="utf-8"))["serial"] == "USB-ONE"
    assert device_name() == "scrcpy" and is_scrcpy_device()
    env = {"HIRO_DEVICE": "scrcpy", "HIRO_ADB": "USB-ONE", "HIRO_SCRCPY_SESSION": "owned-session"}
    sel.apply_selected(env=env)
    assert env["HIRO_SCRCPY_SESSION"] == "owned-session"
    env["HIRO_ADB"] = "other"
    sel.apply_selected(env=env)
    assert "HIRO_SCRCPY_SESSION" not in env and env["HIRO_ADB"] == "USB-ONE"
    env.update(HIRO_SCRCPY_DISPLAY="main", HIRO_SCRCPY_SESSION="main-session")
    sel.apply_selected(env=env)
    assert "HIRO_SCRCPY_SESSION" not in env and env["HIRO_SCRCPY_DISPLAY"] == "virtual"
    assert device_name("adb") == "adb"


@pytest.mark.parametrize("state", ["running", "paused", "takeover", "stopping"])
def test_switch_rejects_live_job_without_saving(hiro_home, monkeypatch, state):
    mgr = NS(home=hiro_home, current=NS(state=state))
    with pytest.raises(ValueError, match="有任务"):
        sel.select(mgr, {"backend": "scrcpy", "serial": "USB-ONE"})
    assert not (hiro_home / "device.json").exists()


def test_switch_rejects_active_clients_and_unauthorized_device(hiro_home, monkeypatch):
    from hiro.devices import scrcpy_session as ss

    monkeypatch.setattr(sel, "discover", inventory)
    monkeypatch.setenv("HIRO_DEVICE", "scrcpy")
    mgr = NS(home=hiro_home, current=None)
    monkeypatch.setattr(ss, "find_active_session", lambda **kw: (None, {"clients": 1}))
    with pytest.raises(ValueError, match="停止串流"):
        sel.select(mgr, {"backend": "scrcpy", "serial": "USB-ONE"})
    monkeypatch.setattr(ss, "find_active_session", lambda **kw: (None, {"clients": 0}))
    with pytest.raises(ValueError, match="尚未授权"):
        sel.select(mgr, {"backend": "scrcpy", "serial": "USB-TWO"})
    sel.select(mgr, {"backend": "scrcpy", "serial": "USB-ONE"})


def test_two_devices_can_share_a_library_without_moving_snapshots(hiro_home, monkeypatch):
    from hiro.cli.store import Store

    found = inventory()
    found["devices"][1]["state"] = "device"
    monkeypatch.setattr(sel, "discover", lambda: found)
    mgr = NS(home=hiro_home, current=None)
    st = Store(hiro_home / "hiro.db")
    try:
        for account, name, card in [("AAA1", "主号", "card-a"), ("BBB2", "小号", "card-b")]:
            st.switch_account(account)
            st.save_snapshot("account", [{"name": name}], "scan")
            st.save_snapshot("supports", [{"id": card}], "scan")
        libraries = sel.library_options(hiro_home)["libraries"]
        assert [(item["id"], item["name"]) for item in libraries] == [("AAA1", "主号"), ("BBB2", "小号")]
        assert [item["counts"]["supports"]["count"] for item in libraries] == [1, 1]
        tablet = {"backend": "scrcpy", "serial": "USB-TWO"}
        phone = {"backend": "scrcpy", "serial": "USB-ONE"}
        sel.select(mgr, {**tablet, "library": "AAA1"})
        assert st.current_account() == "AAA1"
        sel.select(mgr, {**phone, "library": "AAA1"})
        st.save_snapshot("supports", [{"id": "new-card"}], "scan")
        sel.select(mgr, tablet)
        assert st.latest("supports")[1] == [{"id": "new-card"}]
        assert sel.library_options(hiro_home)["library_bindings"] == {
            "serial:USB-ONE": "AAA1",
            "serial:USB-TWO": "AAA1",
        }

        sel.select(mgr, {**phone, "library": "BBB2"})
        assert st.latest("supports")[1] == [{"id": "card-b"}]
        with pytest.raises(ValueError, match="找不到该账号资料库"):
            sel.select(mgr, {**tablet, "library": "ABSENT"})
        assert sel.load(hiro_home) == phone
        sel.select(mgr, {**tablet, "library": ""})
        assert st.bound_account() is None and st.current_account() is None
        assert st.latest("supports") == (None, [])
        sel.select(mgr, phone)
        assert st.bound_account() == "BBB2"
    finally:
        st.db.close()


def test_automatic_library_is_empty_on_first_use_and_remembers_each_device(hiro_home, monkeypatch, run_cli):
    from hiro.cli.cmd_info import import_inventory
    from hiro.cli.store import Store

    found = inventory()
    found["devices"][1]["state"] = "device"
    monkeypatch.setattr(sel, "discover", lambda: found)
    mgr = NS(home=hiro_home, current=None)
    st = Store(hiro_home / "hiro.db")
    slice_key = "sense:hif"
    try:
        st.save_snapshot("supports", [{"id": "anonymous-card"}], "legacy")
        st.save_slice(slice_key, [], mode="full", complete=True)
        st.save_unlocks({"modes": {"hif": {"state": "open"}}})
        st.switch_account("LEGACY")
        st.save_snapshot("account", [{"name": "上一个账号"}], "legacy")
        st.save_snapshot("supports", [{"id": "legacy-card"}], "legacy", raw={"who": "legacy"})
        st.save_slice(slice_key, [], mode="full", complete=True)
        st.save_unlocks({"modes": {"hif": {"state": "open"}}})

        _, result = run_cli("info", "summary")
        assert result["data"]["library"] == {"account": "LEGACY", "source": "legacy"}
        phone = {"backend": "scrcpy", "serial": "USB-ONE"}
        tablet = {"backend": "scrcpy", "serial": "USB-TWO"}
        sel.select(mgr, phone)
        code, result = run_cli("info", "summary")
        assert code == 0 and result["data"]["account"] is None
        assert result["data"]["library"] == {"account": None, "source": "device"}
        assert result["data"]["kinds"]["supports"]["count"] == 0
        assert st.history("supports") == [] and st.latest_raw("supports") is None
        assert st.slice_entries(slice_key) == [] and st.slice_coverage() == {}
        assert st.unlocks()["modes"] == {}
        st.save_snapshot("supports", [{"id": "phone-private"}], "scan")
        st.save_slice(slice_key, [], mode="full", complete=True)
        st.save_unlocks({"modes": {"hif": {"state": "open"}}})
        assert st.current_account() is None
        assert st.latest("supports")[1] == [{"id": "phone-private"}]
        assert st.slice_coverage()[slice_key]["complete"]

        import_inventory("account", {"producer_id": "PHONE-A", "name": "手机账号"}, "scan")
        st.save_snapshot("supports", [{"id": "phone-card"}], "scan")
        _, result = run_cli("info", "summary")
        assert result["data"]["library"] == {"account": "PHONE-A", "source": "auto"}
        assert st.db.execute("SELECT value FROM meta WHERE key='account'").fetchone() == ("LEGACY",)
        sel.select(mgr, tablet)
        assert st.current_account() is None and st.latest("supports") == (None, [])
        assert st.slice_coverage() == {} and st.unlocks()["modes"] == {}
        import_inventory("account", {"producer_id": "TABLET-B", "name": "平板账号"}, "scan")
        st.save_snapshot("supports", [{"id": "tablet-card"}], "scan")
        sel.select(mgr, phone)
        assert st.current_account() == "PHONE-A" and st.latest("supports")[1] == [{"id": "phone-card"}]
        sel.select(mgr, tablet)
        assert st.current_account() == "TABLET-B" and st.latest("supports")[1] == [{"id": "tablet-card"}]
        sel.select(mgr, {**tablet, "library": "PHONE-A"})
        assert st.latest("supports")[1] == [{"id": "phone-card"}]
        _, result = run_cli("info", "summary")
        assert result["data"]["library"] == {"account": "PHONE-A", "source": "bound"}
        sel.select(mgr, {**tablet, "library": ""})
        assert st.latest("supports")[1] == [{"id": "tablet-card"}]
        (hiro_home / "device.json").unlink()
        assert st.current_account() == "LEGACY" and st.latest("supports")[1] == [{"id": "legacy-card"}]
    finally:
        st.db.close()


def test_unconfigured_keeps_original_environment_and_bad_config_is_reported(hiro_home, run_cli):
    env = {"HIRO_DEVICE": "mumu", "HIRO_ADB": "127.0.0.1:5555"}
    sel.apply_selected(env=env)
    assert env == {"HIRO_DEVICE": "mumu", "HIRO_ADB": "127.0.0.1:5555"}
    hiro_home.mkdir(exist_ok=True)
    (hiro_home / "device.json").write_text("[]", encoding="utf-8")
    code, out = run_cli("device", "list")
    assert code == 1 and out["error"]["code"] == "device_config"


def test_prepare_pins_session_independently_of_jobs(monkeypatch):
    from hiro.devices import scrcpy_session as ss

    monkeypatch.setenv("HIRO_DEVICE", "scrcpy")
    from hiro.devices.scrcpy import ScrcpyDevice

    monkeypatch.setattr(ScrcpyDevice, "_select_device", lambda _: None)
    monkeypatch.setattr(ScrcpyDevice, "_game_tasks", lambda _: [])
    monkeypatch.setattr(ss, "find_active_session", lambda **_: None)
    calls = []
    monkeypatch.setattr(ss, "acquire_session", lambda **kw: (calls.append(kw), {"serial": "USB-ONE"}, True))
    assert sel.prepare()["serial"] == "USB-ONE"
    assert calls == [{"pin": True, "persistent": True}]


def test_authenticated_service_select_and_prepare(hiro_home, monkeypatch):
    import threading

    from hiro.cli import client, service

    monkeypatch.setattr(sel, "discover", inventory)
    srv, token = service.make_server(hiro_home)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    info = {"port": srv.server_port, "token": token}
    try:
        out = client._post(info, "device/select", {"backend": "scrcpy", "serial": "USB-ONE"})
        assert out["ok"] and out["data"]["current"]["serial"] == "USB-ONE"
        key = "serial:USB-ONE"
        out = client._post(info, "device/alias", {"kind": "device", "id": key, "name": "主力设备"})
        assert out == {"ok": True, "data": {"alias": "主力设备"}}
        out = client._post(info, "device/bind", {"id": key, "library": ""})
        assert out == {"ok": True, "data": {"library": ""}}
        out = client._post(info, "device/list", {})
        assert out["data"]["device_aliases"] == {key: "主力设备"}
        calls = []
        monkeypatch.setattr(sel, "prepare", lambda **kw: calls.append(kw) or {"prepared": True})
        out = client._post(info, "device/prepare", {"confirm_restart": True})
        assert out == {"ok": True, "data": {"prepared": True}}
        assert calls == [{"confirm_restart": True}]
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=3)


def test_same_device_selection_preserves_active_scrcpy_session(hiro_home, monkeypatch):
    from contextlib import closing

    from hiro.cli.store import Store
    from hiro.devices import scrcpy_session as ss

    db = Store(hiro_home / "hiro.db")
    with closing(db.db):
        db.switch_account("SAVED")
        db.save_snapshot("account", [{"name": "制作人"}], "scan")
    target = {"backend": "scrcpy", "serial": "USB-ONE"}
    sel.save(hiro_home, target)
    manager = NS(home=hiro_home, current=None)
    checks = []
    monkeypatch.setattr(ss, "find_active_session", lambda **kw: (checks.append(kw), {"clients": 1}))

    assert sel.select(manager, target) == {"current": target}
    assert sel.select(manager, {**target, "library": "SAVED"}) == {"current": target}
    assert sel.library_options(hiro_home)["library_bindings"] == {"serial:USB-ONE": "SAVED"}
    assert checks == []
    with pytest.raises(ValueError, match="停止串流"):
        sel.select(manager, {"backend": "scrcpy", "serial": "USB-TWO"})
    assert checks == [{}] and sel.load(hiro_home) == target


def test_existing_game_is_untouched_until_confirmed(monkeypatch):
    from hiro.devices import scrcpy_session as ss
    from hiro.devices.scrcpy import ScrcpyDevice

    monkeypatch.setenv("HIRO_DEVICE", "scrcpy")
    monkeypatch.setenv("HIRO_ADB", "USB-ONE")
    monkeypatch.setattr(ScrcpyDevice, "_select_device", lambda _: None)
    monkeypatch.setattr(ScrcpyDevice, "_game_tasks", lambda _: [(11, 0)])
    monkeypatch.setattr(ss, "find_active_session", lambda **_: None)
    monkeypatch.setattr(ss, "acquire_session", lambda **_: pytest.fail("must wait for confirmation"))
    monkeypatch.setattr(ScrcpyDevice, "_adb", lambda *_a, **_k: pytest.fail("must not stop existing game"))
    assert sel.prepare()["confirmation_required"] is True


@pytest.mark.parametrize("exit_delay_reads", [0, 2, None], ids=["immediate", "delayed", "timeout"])
def test_confirmed_rebuild_uses_activity_exit_not_background_pid(monkeypatch, exit_delay_reads):
    from types import SimpleNamespace

    from hiro.devices import scrcpy_session as ss
    from hiro.devices.base import DeviceUnavailable
    from hiro.devices.scrcpy import PACKAGE, ScrcpyDevice

    monkeypatch.setenv("HIRO_DEVICE", "scrcpy")
    monkeypatch.setenv("HIRO_ADB", "USB-ONE")
    monkeypatch.setattr(ScrcpyDevice, "_select_device", lambda _: None)
    monkeypatch.setattr(ss, "find_active_session", lambda **_: None)
    calls = []
    task_reads_after_stop = 0
    now = 0.0

    def sleep(seconds):
        nonlocal now
        now += seconds

    monkeypatch.setattr(sel, "time", SimpleNamespace(monotonic=lambda: now, sleep=sleep))

    def adb(argv, _timeout):
        nonlocal task_reads_after_stop
        assert argv[1:3] == ["-s", "USB-ONE"]
        args = tuple(argv[3:])
        if args == ("shell", "am", "stack", "list"):
            task = f"RootTask id=11 displayId=0\n taskId=11: {PACKAGE}/.MainActivity\n"
            if not calls:
                return 0, task.encode(), b""
            task_reads_after_stop += 1
            visible = exit_delay_reads is None or task_reads_after_stop <= exit_delay_reads
            return 0, task.encode() if visible else b"", b""
        if args == ("shell", "pidof", PACKAGE):
            return 0, b"26603\n", b""  # force-stop 后已重生的 Unity 通知进程
        assert args == ("shell", "am", "force-stop", PACKAGE)
        calls.append("force-stop")
        return 0, b"", b""

    monkeypatch.setattr(ScrcpyDevice, "_subprocess", staticmethod(adb))
    monkeypatch.setattr(ss, "acquire_session", lambda **kw: (calls.append("pin"), {"serial": "USB-ONE"}, True))
    if exit_delay_reads is None:
        with pytest.raises(DeviceUnavailable, match="等待旧游戏退出超时"):
            sel.prepare(confirm_restart=True)
        assert calls == ["force-stop"]
    else:
        assert sel.prepare(confirm_restart=True)["prepared"] is True
        assert calls == ["force-stop", "pin"]
        assert task_reads_after_stop == exit_delay_reads + 1


def test_prepared_game_reuses_hub_without_restart(monkeypatch):
    from hiro.devices import scrcpy_session as ss
    from hiro.devices.scrcpy import ScrcpyDevice

    monkeypatch.setenv("HIRO_DEVICE", "scrcpy")
    monkeypatch.setattr(ScrcpyDevice, "_select_device", lambda _: None)
    monkeypatch.setattr(ScrcpyDevice, "_game_tasks", lambda _: [(11, 42)])
    info = {"serial": "USB-ONE", "display_id": 42}
    monkeypatch.setattr(ss, "find_active_session", lambda **_: (None, info))
    monkeypatch.setattr(ss, "acquire_session", lambda **_: (None, info, False))
    monkeypatch.setattr(ScrcpyDevice, "close_app", lambda _: pytest.fail("ready game must stay open"))
    calls = []
    monkeypatch.setattr(ss, "_rpc_once", lambda _info, req, **kw: calls.append(req) or {"ok": True})
    assert sel.prepare()["created"] is False
    assert calls == [{"op": "prepare_app"}]


def test_dead_hub_waits_for_confirmation_before_rebuild(monkeypatch, tmp_path):
    from hiro.devices import scrcpy_session as ss
    from hiro.devices.scrcpy import ScrcpyDevice

    monkeypatch.setenv("HIRO_DEVICE", "scrcpy")
    monkeypatch.setattr(ScrcpyDevice, "_select_device", lambda _: None)
    session = tmp_path / "session.json"
    tasks = [(11, 42)]
    calls = []

    def find(*, serial, include_dead):
        assert include_dead
        return session, {"alive": False, "clients": 0, "display_id": 42}

    def close(path, *, close_app):
        assert path == session and close_app
        calls.append("close")
        tasks.clear()

    monkeypatch.setattr(ScrcpyDevice, "_game_tasks", lambda _: tasks)
    monkeypatch.setattr(ss, "find_active_session", find)
    monkeypatch.setattr(ss, "close_session", close)
    monkeypatch.setattr(ss, "acquire_session", lambda **_: (calls.append("pin"), {"serial": "USB-ONE"}, True))
    assert sel.prepare()["confirmation_required"] is True
    assert calls == []
    assert sel.prepare(confirm_restart=True)["prepared"] is True
    assert calls == ["close", "pin"]


def test_mumu_requires_an_instance_address(hiro_home):
    from types import SimpleNamespace

    with pytest.raises(ValueError, match="MuMu 实例的 ADB 地址"):
        sel.select(SimpleNamespace(home=hiro_home, current=None), {"backend": "mumu"})
    assert sel.load(hiro_home) is None


def test_device_start_failure_is_failed_not_left_running(hiro_home, monkeypatch):
    from hiro.cli import service
    from hiro.devices.base import DeviceUnavailable

    def fail(_):
        raise DeviceUnavailable(sel.RESTART_MESSAGE)

    monkeypatch.setattr(service.Job, "start", fail)
    manager = service.Manager(hiro_home)
    result = manager.start("selftest", {})
    assert result["error"]["code"] == "start_failed"
    assert manager.current is None
    assert next(iter(manager.jobs.values())).state == "failed"


def test_aliases_and_independent_bind_preserve_device_and_inventory(hiro_home, monkeypatch, run_cli):
    from contextlib import closing

    from hiro.cli import client
    from hiro.cli.store import Store

    target = {"backend": "scrcpy", "serial": "USB-ONE"}
    db = Store(hiro_home / "hiro.db")
    with closing(db.db):
        db.switch_account("MAIN")
        db.save_snapshot("account", [{"name": "原账号", "plv": 58}], "scan")
        db.save_snapshot("supports", [{"id": "one"}], "scan")
        sel.save(hiro_home, target)
        manager = NS(home=hiro_home, current=NS(state="running"))

        def dispatch(path, body):
            if path == "device/alias":
                return sel.rename(hiro_home, body)
            assert path == "device/bind"
            return sel.bind(manager, body)

        monkeypatch.setattr(client, "data", dispatch)
        code, result = run_cli(
            "device", "alias", "--kind", "device", "--id", "serial:USB-ONE", "--name", "  主力平板  "
        )
        assert code == 0 and result["data"] == {"alias": "主力平板"}
        assert run_cli("device", "alias", "--kind", "account", "--id", "MAIN", "--name=大号")[0] == 0
        assert run_cli("device", "bind", "--id", "serial:USB-TWO", "--library", "MAIN")[0] == 0
        assert sel.load(hiro_home) == target
        assert db.library_bindings() == {"serial:USB-TWO": "MAIN"}
        with pytest.raises(ValueError, match="有任务"):
            sel.bind(manager, {"id": "serial:USB-ONE", "library": "MAIN"})
        manager.current = None
        sel.bind(manager, {"id": "serial:USB-ONE", "library": "MAIN"})
        info = run_cli("info", "summary")[1]["data"]
        assert info["library"] == {"account": "MAIN", "source": "bound", "alias": "大号", "device_alias": "主力平板"}
        assert info["account"]["name"] == "原账号"
        assert db.latest("supports")[1] == [{"id": "one"}]
        assert run_cli("device", "current")[1]["data"] == {"device": "主力平板", "account": "大号"}
        assert sel.library_options(hiro_home)["libraries"][0]["plv"] == 58
        assert run_cli("device", "alias", "--kind", "device", "--id", "serial:USB-ONE", "--name=")[0] == 0
        assert run_cli("device", "alias", "--kind", "account", "--id", "MAIN", "--name=")[0] == 0
        assert run_cli("device", "current")[1]["data"] == {"device": "USB-ONE", "account": "MAIN"}
        assert sel.library_options(hiro_home)["device_aliases"] == {}
        assert db.library_bindings()["serial:USB-ONE"] == "MAIN"
