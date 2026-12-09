import json

from hiro.brain import formation_plan as fp
from hiro.cli import cmd_run, paths, service
from hiro.cli.store import Store
from hiro.devices import selection


def test_plan_slots_and_history_follow_account_profile(hiro_home, run_cli, monkeypatch):
    for env in (
        "HIRO_DEVICE",
        "HIRO_ADB",
        "HIRO_SCRCPY_DISPLAY",
        "HIRO_SCRCPY_START_APP",
        "HIRO_SCRCPY_SESSION",
        "HIRO_SCRCPY_SESSION_OWNER",
    ):
        monkeypatch.setenv(env, "")
    card = "i_card-hski-3-000"
    plan = {
        "version": fp.PLAN_VERSION,
        "created": "2026-12-05 18:00:46",
        "idol": {"idol_card_id": card, "name": "原账号"},
        "support": {"set": 18},
        "memory": {"set": 18},
        "written": {"hif": {"what": ["support"], "support_set": 18}},
    }
    legacy = fp.save_plan(hiro_home, plan, "hif")
    st = Store(hiro_home / "hiro.db")
    st.switch_account("MAIN")
    st.save_snapshot("account", [{"name": "原账号"}], "fixture")
    st.save_snapshot("supports", [{"id": "legacy"}], "fixture")
    fp.record_slots(hiro_home, "hif", {"memory": 19})
    old = hiro_home / "jobs" / "01-old" / "job.json"
    old.parent.mkdir(parents=True)
    old.write_text(json.dumps({"account": "MAIN", "id": "01-old", "state": "done"}), encoding="utf-8")
    unknown = hiro_home / "jobs" / "00-unknown" / "job.json"
    unknown.parent.mkdir()
    unknown.write_text('{"id":"00-unknown","state":"done"}', encoding="utf-8")
    other = hiro_home / "jobs" / "02-other-device" / "job.json"
    other.parent.mkdir()
    other.write_text(
        json.dumps({"device_key": "serial:OTHER", "id": "02-other-device", "state": "done"}), encoding="utf-8"
    )
    manager = service.Manager(hiro_home)
    assert "profile_home" not in manager.status()

    tablet = {"backend": "scrcpy", "serial": "NEW"}
    selection.save(hiro_home, tablet)
    assert manager.status()["profile_home"] == str(paths.profile(hiro_home).directory)
    code, result = run_cli("plan", "show")
    assert code == 1 and result["error"]["code"] == "no_plan"
    code, result = run_cli("plan", "slots", "--mode", "hif")
    assert code == 0 and not result["data"]["support"] and not result["data"]["memory"]
    assert not cmd_run.slot_written_by_us(hiro_home, "hif", "support", 18)
    assert manager.status()["recent"] == []
    assert legacy.is_file()

    selection.save(hiro_home, {"backend": "scrcpy", "serial": "MAIN-DEVICE"})
    st.switch_account("MAIN")
    main = paths.profile(hiro_home).directory
    assert main == hiro_home / "profiles" / "accounts" / "MAIN"
    scoped_plan = main / legacy.relative_to(hiro_home)
    assert (main / fp.CURRENT).is_file()
    assert fp.recorded_slots(main, "hif", "memory") == [19]
    assert st.latest("supports")[1] == [{"id": "legacy"}]
    assert run_cli("plan", "show", "--idol", card, "--mode", "hif")[1]["data"]["path"] == str(scoped_plan)
    assert cmd_run.slot_written_by_us(hiro_home, "hif", "support", 18)
    assert [j["id"] for j in manager.status()["recent"]] == ["01-old"]

    selection.save(hiro_home, tablet)
    st.switch_account("ALT")
    assert manager.status()["recent"] == [] and run_cli("plan", "show")[1]["error"]["code"] == "no_plan"
    fp.forget_slot(main, "hif", "memory", 19)
    st.bind_library("serial:NEW", "MAIN")
    assert paths.profile(hiro_home).directory == main
    assert fp.recorded_slots(main, "hif", "memory") == []  # 换绑不能把已撤销的登记迁回来
    assert run_cli("plan", "show")[1]["data"]["idol"]["name"] == "原账号"
    st.bind_library("serial:NEW", "")
    assert run_cli("plan", "show")[1]["error"]["code"] == "no_plan"
    st.db.close()


def test_library_memory_count_follows_latest_scan(hiro_home):
    store = Store(hiro_home / "hiro.db")
    try:
        store.switch_account("ACCOUNT1")
        store.save_snapshot("memories", [{"name": "whole"}], "fixture", scanned_at="2026-12-08 12:00:00")
        store.save_slice(
            "test", [{"name": "one"}, {"name": "two"}], mode="full", complete=True, scanned_at="2026-12-08 13:00:00"
        )
        assert store.library_accounts()[0]["counts"]["memories"] == {"count": 2, "scanned_at": "2026-12-08 13:00:00"}
        store.save_snapshot("memories", [{"name": "new whole"}], "fixture", scanned_at="2026-12-08 14:00:00")
        assert store.library_accounts()[0]["counts"]["memories"] == {"count": 1, "scanned_at": "2026-12-08 14:00:00"}
    finally:
        store.db.close()
