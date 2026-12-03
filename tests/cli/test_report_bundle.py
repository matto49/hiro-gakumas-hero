"""hiro report bundle：把出错任务的材料打包成 zip，给出固定格式的 issue 正文和群消息（设计 2026-12-04「整理错误信息」）。"""

import json
import urllib.parse
import zipfile

import cv2
import numpy as np
import pytest

pytestmark = pytest.mark.synthetic  # 画面是测试里现画的


def _job(home):
    d = home / "jobs" / "J9"
    (d / "frames").mkdir(parents=True)
    (d / "job.json").write_text(
        json.dumps(
            {
                "id": "J9",
                "kind": "nia",
                "state": "failed",
                "summary": "N.I.A PRO · 藤田琴音",
                "reason": "SELECT_DRINK：饮料候选都没认出",
                "params": {"idol": "i_card-x"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    with open(d / "events.jsonl", "w", encoding="utf-8") as f:
        for i, t in enumerate(
            [
                "开始",
                "OPENAI_API_KEY=sk-live-abcdef123456 不该出现",
                "Authorization: Bearer tok-secret-999",
                "出错停下",
            ],
            1,
        ):
            f.write(json.dumps({"seq": i, "type": "log", "text": t}, ensure_ascii=False) + "\n")
    for i in range(15):
        cv2.imwrite(str(d / "frames" / f"{i:05d}-x.jpg"), np.full((64, 36, 3), i, np.uint8))
    home.joinpath("settings.json").write_text(
        json.dumps({"provider": "custom", "api_key": "sk-in-settings-777"}), encoding="utf-8"
    )


def test_bundle_zip_contents_and_redaction(run_cli, hiro_home):
    _job(hiro_home)
    code, env = run_cli("report", "bundle", "J9")
    assert code == 0
    d = env["data"]
    with zipfile.ZipFile(d["zip"]) as z:
        names = z.namelist()
        assert "job.json" in names and "events.jsonl" in names and "doctor.json" in names and "about.json" in names
        frames = [n for n in names if n.startswith("frames/")]
        assert 0 < len(frames) <= 10 and "frames/00014-x.jpg" in frames  # 只带最后几张
        everything = b"".join(z.read(n) for n in names if not n.startswith("frames/")).decode("utf-8")
    for secret in ("sk-live-abcdef123456", "tok-secret-999", "sk-in-settings-777"):
        assert secret not in everything
    assert "settings.json" not in names  # 设置原文不放，只放打码后的摘要（about.json 里）


def test_bundle_issue_text_and_url(run_cli, hiro_home):
    _job(hiro_home)
    _, env = run_cli("report", "bundle", "J9")
    d = env["data"]
    for part in ("【现象】", "【复现】", "【环境】", "【附件】", "饮料候选都没认出", "N.I.A PRO"):
        assert part in d["issue_body"]
    assert d["issue_title"] and "J9" in d["group_message"]
    q = urllib.parse.parse_qs(urllib.parse.urlparse(d["issue_url"]).query)
    assert d["issue_url"].startswith("https://github.com/matto49/hiro-gakumas-hero/issues/new?")
    assert q["title"][0] == d["issue_title"] and q["body"][0] == d["issue_body"]
    assert "昵称" in d["privacy_note"]


def test_bundle_unknown_job(run_cli):
    code, env = run_cli("report", "bundle", "nope")
    assert code != 0 and env["ok"] is False
