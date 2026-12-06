from types import SimpleNamespace as NS

from hiro.cli import preview
from hiro.runtime import loop

import pytest


def test_manual_input_requires_takeover_and_checkpoint(tmp_path, monkeypatch):
    from hiro.devices.base import DeviceGone

    flag = tmp_path / "pause.flag"
    mgr = NS(current=NS(id="j1", state="running", flag=flag))
    body = {"job": "j1", "kind": "tap", "x": 0.5, "y": 0.25, "width": 720, "height": 1280}
    with pytest.raises(ValueError, match="接管"):
        preview.manual_input(mgr, body)
    mgr.current.state = "takeover"
    with pytest.raises(ValueError, match="检查点"):
        preview.manual_input(mgr, body)
    flag.with_suffix(".flag.ready").touch()
    sent = []
    monkeypatch.setattr(preview, "session_info", lambda: (tmp_path / "session.json", {}))
    monkeypatch.setattr(
        preview, "ScrcpySessionClient", lambda *a: NS(shot=lambda: (1280, 720, b""), close=lambda: None)
    )
    monkeypatch.setattr(preview, "_rpc_once", lambda info, req, **kw: sent.append(req) or {"ok": True})
    assert preview.manual_input(mgr, body) == {"sent": True}
    assert sent == [
        {"op": "control_mode", "manual": True},
        {"op": "manual_tap", "width": 720, "height": 1280, "x": 360, "y": 320},
    ]
    manual = flag.with_suffix(".flag.manual")
    assert manual.exists()
    manual.unlink()
    with pytest.raises(ValueError, match="横竖屏"):
        preview.manual_input(mgr, {**body, "width": 1280, "height": 720})
    with pytest.raises(ValueError, match="超出"):
        preview.manual_input(mgr, {**body, "x": float("nan")})
    swipe = {**body, "kind": "swipe", "x2": 0.6, "y2": 0.6}
    with pytest.raises(ValueError, match="拖动时长"):
        preview.manual_input(mgr, {**swipe, "duration": 10})
    assert not manual.exists()

    def disconnect_after_send(info, req, **kw):
        if req["op"] == "control_mode":
            assert not manual.exists()
            return {"ok": True}
        assert req["op"] == "manual_swipe" and manual.exists()
        raise DeviceGone("拖动中断线")

    monkeypatch.setattr(preview, "_rpc_once", disconnect_after_send)
    with pytest.raises(DeviceGone, match="拖动中断线"):
        preview.manual_input(mgr, swipe)
    assert manual.exists()


def test_checkpoint_ack_exists_only_while_automation_is_waiting(tmp_path, monkeypatch):
    import threading

    flag = tmp_path / "pause.flag"
    flag.touch()
    monkeypatch.setattr(loop.pause_flag, "FLAG", flag)
    monkeypatch.setattr(loop.pause_flag, "ENABLED", True)
    monkeypatch.setattr(loop.pause_flag, "POLL", 0.01)
    monkeypatch.setattr(loop.pause_flag, "_state", {"since": None, "total": 0.0})
    flow = loop._Flow()
    entered = threading.Event()
    original = flow._go.wait

    def wait(timeout=None):
        entered.set()
        return original(timeout)

    monkeypatch.setattr(flow._go, "wait", wait)
    worker = threading.Thread(target=flow.wait)
    worker.start()
    try:
        assert entered.wait(2)
        assert flag.with_suffix(".flag.ready").exists()
    finally:
        flag.unlink(missing_ok=True)
        worker.join(2)
    assert not worker.is_alive()
    assert not flag.with_suffix(".flag.ready").exists()


def test_opening_checkpoint_pauses_without_run_watcher(tmp_path, monkeypatch):
    import threading

    flag = tmp_path / "pause.flag"
    flag.touch()
    monkeypatch.setattr(loop.pause_flag, "FLAG", flag)
    monkeypatch.setattr(loop.pause_flag, "ENABLED", True)
    monkeypatch.setattr(loop.pause_flag, "POLL", 0.01)
    monkeypatch.setattr(loop.pause_flag, "_state", {"since": None, "total": 0.0})
    rt = loop.Runtime(NS(name="test"), lambda img: None)
    ready = flag.with_suffix(".flag.ready")
    entered, passed = threading.Event(), threading.Event()
    touch = type(flag).touch

    def acknowledge(path, *args, **kwargs):
        touch(path, *args, **kwargs)
        if path == ready:
            entered.set()

    monkeypatch.setattr(type(flag), "touch", acknowledge)
    worker = threading.Thread(target=lambda: (rt.checkpoint(), passed.set()))
    worker.start()
    try:
        assert entered.wait(2)
        assert ready.exists() and not passed.is_set()
        assert loop.pause_flag.paused()
    finally:
        flag.unlink(missing_ok=True)
        worker.join(2)
    assert passed.is_set() and not ready.exists()
    assert not loop.pause_flag.paused()


def test_unavailable_stream_reports_chinese_error_as_json(monkeypatch):
    from hiro.devices.base import DeviceUnavailable

    def unavailable():
        raise DeviceUnavailable("scrcpy 游戏会话尚未启动")

    sent = []
    monkeypatch.setattr(preview, "session_info", unavailable)
    preview.stream(NS(_send=lambda status, body: sent.append((status, body))))
    assert sent[0][0] == 503
    assert sent[0][1]["error"]["message"] == "scrcpy 游戏会话尚未启动"


@pytest.mark.parametrize("failure", [None, ConnectionResetError("连接重置"), EOFError("连接关闭")])
def test_resume_clears_the_pause_flag_when_preview_is_unavailable(tmp_path, monkeypatch, failure):
    from hiro.cli.jobs import KINDS, Job
    from hiro.cli.service import Manager

    manager = Manager(tmp_path)
    job = manager.current = Job(tmp_path, KINDS["selftest"], {})
    job.pause("用户接手", "takeover")
    assert job.flag.exists()
    monkeypatch.setenv("HIRO_DEVICE", "scrcpy")
    if failure is None:
        monkeypatch.setattr(preview, "find_active_session", lambda: None)
    else:
        monkeypatch.setattr(preview, "find_active_session", lambda: (tmp_path / "session.json", {}))

        def disconnected(_info, req):
            assert req == {"op": "control_mode", "manual": False} and job.flag.exists()
            raise failure

        monkeypatch.setattr(preview, "_rpc_once", disconnected)

    reply = manager.control("resume", None)

    assert reply["ok"] and reply["data"]["job"]["state"] == "running"
    assert not job.flag.exists()
    assert any(e["type"] == "log" and "无法通知 scrcpy" in e["text"] for e in job.events())


def test_failed_task_keeps_manual_game_control_without_rewriting_result(tmp_path, monkeypatch):
    job = NS(id="failed-job", state="failed")
    mgr = NS(current=job, preview_manual=False)
    mode = []
    monkeypatch.setattr(preview, "set_takeover", mode.append)
    assert preview.control(mgr, {"manual": True}) == {"manual": True}
    monkeypatch.setattr(preview, "session_info", lambda: (tmp_path / "s.json", {}))
    monkeypatch.setattr(
        preview, "ScrcpySessionClient", lambda *a: NS(shot=lambda: (1280, 720, b""), close=lambda: None)
    )
    sent = []
    monkeypatch.setattr(preview, "_rpc_once", lambda info, req, **kw: sent.append(req) or {"ok": True})
    body = {"job": "failed-job", "kind": "tap", "x": 0.5, "y": 0.25, "width": 720, "height": 1280}
    assert preview.manual_input(mgr, body) == {"sent": True}
    assert sent[-1] == {"op": "manual_tap", "width": 720, "height": 1280, "x": 360, "y": 320}
    assert job.state == "failed"
    preview.control(mgr, {"manual": False})
    assert mode == [True, False]
    with pytest.raises(ValueError, match="接管"):
        preview.manual_input(mgr, body)


def test_idle_preview_control_cannot_bypass_a_live_task():
    mgr = NS(current=NS(id="live-job", state="running"), preview_manual=True)
    with pytest.raises(ValueError, match="自动任务仍在运行"):
        preview.control(mgr, {"manual": True})
    with pytest.raises(ValueError, match="接管"):
        preview.manual_input(mgr, {"job": "old-job"})


@pytest.mark.parametrize(
    "kind,existing",
    [
        ("tower", None),
        ("tower", "ephemeral"),
        ("tower", "persistent"),
        ("tower", "unreachable"),
        ("selftest", "ephemeral"),
    ],
)
def test_job_start_releases_manual_mode_and_keeps_session(tmp_path, monkeypatch, kind, existing):
    from hiro.cli import jobs, keep_awake
    from hiro.devices import scrcpy_session

    job = jobs.Job(tmp_path, jobs.KINDS[kind], {})
    env = {"HIRO_DEVICE": "scrcpy"}
    existing_path = tmp_path / "existing.json"
    if existing:
        env[scrcpy_session.SESSION_ENV] = str(existing_path)
    monkeypatch.setattr(job, "child_env", lambda: env)
    owners, calls, pings = [], [], []
    existing_info = (
        {"port": 1234, "persistent": existing == "persistent"} if existing in ("ephemeral", "persistent") else None
    )
    acquired_info = {"port": 2345}

    def acquire(**kw):
        owners.append((kw["pin"], kw["persistent"]))
        return tmp_path / "session.json", acquired_info, True

    monkeypatch.setattr(scrcpy_session, "acquire_session", acquire)
    monkeypatch.setattr(scrcpy_session, "ping_session", lambda path: pings.append(path) or existing_info)
    monkeypatch.setattr(scrcpy_session, "_rpc_once", lambda info, req: calls.append((info, req)))
    monkeypatch.setattr(jobs.subprocess, "Popen", lambda *a, **k: NS(stdout=["finished\n"], wait=lambda *a: 0, pid=999))
    monkeypatch.setattr(jobs.threading, "Thread", lambda *a, **k: NS(start=lambda: None))
    monkeypatch.setattr(keep_awake, "shared", lambda: None)
    monkeypatch.setattr(jobs, "dmm_window_rect", lambda: None)
    monkeypatch.setattr(jobs, "_center_dmm_once", lambda *a: None)
    monkeypatch.setattr(job, "strategy_warnings", lambda: None)
    monkeypatch.setattr(job, "_read_steps", lambda: None)
    monkeypatch.setattr(job, "_read_frames", lambda **kw: None)
    manual = job.flag.with_suffix(".flag.manual")
    manual.touch()
    job.start()
    assert not manual.exists()
    job.pause("test", "takeover")
    manual.touch()
    job.pause("test", "paused")
    job.pause("test", "takeover")
    assert manual.exists()
    job.resume()
    job._pump()
    assert job.state == "done"
    if kind == "selftest":
        assert pings == owners == calls == []
        assert env[scrcpy_session.SESSION_ENV] == str(existing_path)
        return
    assert pings == ([existing_path] if existing else [])
    assert owners == ([] if existing_info else [(True, True)])
    assert env[scrcpy_session.SESSION_ENV] == str(existing_path if existing_info else tmp_path / "session.json")
    expected = [(existing_info, {"op": "pin", "owner_pid": 0, "persistent": True})] if existing == "ephemeral" else []
    assert calls == [*expected, (existing_info or acquired_info, {"op": "control_mode", "manual": False})]
