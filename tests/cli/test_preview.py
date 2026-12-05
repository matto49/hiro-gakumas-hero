from types import SimpleNamespace as NS

from hiro.cli import preview
from hiro.runtime import loop

import pytest


def test_manual_input_requires_takeover_and_checkpoint(tmp_path, monkeypatch):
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
    with pytest.raises(ValueError, match="横竖屏"):
        preview.manual_input(mgr, {**body, "width": 1280, "height": 720})
    with pytest.raises(ValueError, match="超出"):
        preview.manual_input(mgr, {**body, "x": float("nan")})


def test_checkpoint_ack_exists_only_while_automation_is_waiting(tmp_path, monkeypatch):
    import threading

    flag = tmp_path / "pause.flag"
    flag.touch()
    monkeypatch.setattr(loop.pause_flag, "FLAG", flag)
    flow = loop._Flow()
    flow.request_pause()
    entered = threading.Event()
    original = flow._go.wait

    def wait():
        entered.set()
        return original()

    monkeypatch.setattr(flow._go, "wait", wait)
    worker = threading.Thread(target=flow.wait)
    worker.start()
    try:
        assert entered.wait(2)
        assert flag.with_suffix(".flag.ready").exists()
    finally:
        flow.request_resume()
        worker.join(2)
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


@pytest.mark.parametrize("code,state", [(0, "done"), (3, "failed"), (1, "stopped")])
def test_job_exit_does_not_close_service_owned_scrcpy(tmp_path, monkeypatch, code, state):
    from hiro.cli import jobs, keep_awake
    from hiro.devices import scrcpy_session

    job = jobs.Job(tmp_path, jobs.KINDS["selftest"], {})
    monkeypatch.setattr(job, "child_env", lambda: {"HIRO_DEVICE": "scrcpy"})
    owners, calls, closed = [], [], []

    def acquire(**kw):
        owners.append(kw.get("persistent"))
        return tmp_path / "session.json", {"persistent": False}, True

    monkeypatch.setattr(scrcpy_session, "acquire_session", acquire)
    monkeypatch.setattr(scrcpy_session, "_rpc_once", lambda info, req: calls.append(req))
    monkeypatch.setattr(scrcpy_session, "close_session", lambda *a, **k: closed.append(True))
    monkeypatch.setattr(
        jobs.subprocess, "Popen", lambda *a, **k: NS(stdout=["finished\n"], wait=lambda *a: code, pid=999)
    )
    monkeypatch.setattr(jobs.threading, "Thread", lambda *a, **k: NS(start=lambda: None))
    monkeypatch.setattr(keep_awake, "shared", lambda: None)
    monkeypatch.setattr(jobs, "dmm_window_rect", lambda: None)
    monkeypatch.setattr(jobs, "_center_dmm_once", lambda *a: None)
    monkeypatch.setattr(job, "strategy_warnings", lambda: None)
    monkeypatch.setattr(job, "_read_steps", lambda: None)
    monkeypatch.setattr(job, "_read_frames", lambda **kw: None)
    job.start()
    if state == "stopped":
        job.state = "stopping"
    job._pump()
    assert job.state == state
    assert owners == [True]
    assert calls == [{"op": "control_mode", "manual": False}]
    assert closed == []


def test_play_game_close_game_at_exit_skips_nonzero_exit(monkeypatch):
    import sys
    from pathlib import Path

    tools_dir = str(Path(__file__).resolve().parents[2] / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import play_game

    ran = []
    monkeypatch.setenv("HIRO_CLOSE_GAME", "game")
    monkeypatch.setattr(play_game.subprocess, "call", lambda cmd, **_kw: ran.append(cmd) or 0)
    play_game.close_game_at_exit(3)
    assert ran == []
    play_game.close_game_at_exit(0)
    assert len(ran) == 1


def test_scrcpy_status_and_stop_work_when_video_is_disconnected(tmp_path, monkeypatch, capsys):
    from hiro.devices import scrcpy, scrcpy_session

    sf = tmp_path / "session-dead.json"
    info = {"pid": 123, "port": 1, "token": "tok", "serial": "R52DEAD", "display_mode": "virtual", "alive": False}
    monkeypatch.setattr(scrcpy_session, "find_active_session", lambda **_kw: (sf, info))
    assert scrcpy.main(["--session", "status"]) == 1
    out = capsys.readouterr().out
    assert "视频已断开" in out and "现场已保留" in out

    closed = []
    monkeypatch.setattr(scrcpy_session, "close_session", lambda **kw: closed.append(kw) or True)
    assert scrcpy.main(["--session", "stop"]) == 0
    assert closed == [{"close_app": True}]
