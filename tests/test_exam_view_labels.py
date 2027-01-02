"""复盘页（tools/viewer）：考试名走中文说法、回合条不画「剩 ? · ?」占位（N47，G3 第 3 轮 11-26 Windows rc.6）。"""

import json
import shutil
import subprocess
from pathlib import Path

import tools.viewer.build_exam_view as build_exam_view

import pytest

ROOT = Path(__file__).resolve().parents[1]

HTML = (ROOT / "tools" / "viewer" / "exam_view.html").read_text(encoding="utf-8")
CASES = json.loads((ROOT / "app" / "labels" / "testdata" / "exam_names.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("label,want", sorted(CASES.items()))
def test_exam_name_matches_go_labels(label, want):
    # 和 app/labels/labels.go 的 Exam 共用用例
    assert build_exam_view.exam_name(label) == want


def test_exam_name_none_is_empty():
    assert build_exam_view.exam_name(None) == ""


def _helpers_js() -> str:
    a = HTML.index("/*__helpers__*/")
    b = HTML.index("/*__end_helpers__*/")
    return HTML[a:b]


def _run_node(expr: str):
    out = subprocess.run(
        ["node", "-e", _helpers_js() + f"\nconsole.log(JSON.stringify({expr}))"],
        capture_output=True, text=True, timeout=30, check=True,
    )  # fmt: skip
    return json.loads(out.stdout)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="没有 node")


@needs_node
def test_turn_tag_omits_unknown_parts():
    assert _run_node("turnTag(null, null, null)") == ""
    assert _run_node('turnTag(null, "Vo", null)') == "Vo"
    assert _run_node("turnTag(5, null, 1.5)") == "剩 5 · ×1.5"
    assert _run_node('turnTag(5, "Da", 1.5)') == "剩 5 · Da · ×1.5"


@needs_node
def test_step_head_has_no_question_marks():
    text = _run_node('stepHeadText({turn: 3, rem: null, attr: null, mult: null, seg: "原段", seq: 7})')
    assert text == "第 3 回合 · 段 原段 #7"
    assert "?" not in text
    assert _run_node('stepHeadText({turn: 3, rem: 4, attr: "Vi", mult: 1.2, seg: "-r1", seq: 7})') == (
        "第 3 回合（剩 4，Vi，×1.2） · 段 -r1 #7"
    )


def test_template_has_no_placeholder_question_marks_for_turn_tags():
    assert '剩 " + (t.rem ?? "?")' not in HTML
    assert 'rem ?? "?"' not in HTML
    assert "m[e.label] || e.name || e.label" in HTML  # 考试名用 build 写进去的中文说法（选拔标签照旧优先，#174 review）


def test_build_writes_exam_name(tmp_path):
    seg = tmp_path / "job1"
    seg.mkdir()
    state = {"page": {"name": "HIF_EXAM"}, "exam": {"remaining_turns": 6, "attr": "Vo", "score": 1},
             "exam_session": {"label": "hajime-lesson-da-hard"}}  # fmt: skip
    step = {"seq": 1, "state": state, "decision": {"action": {"kind": "play_card", "args": {}}, "source": "rule"}}
    (seg / "steps.jsonl").write_text(json.dumps(step) + "\n", encoding="utf-8")
    data = build_exam_view.build("job1", tmp_path)
    assert len(data["exams"]) == 1
    assert data["exams"][0]["label"] == "hajime-lesson-da-hard"
    assert data["exams"][0]["name"] == "冲刺 Da 课程"


def test_tower_result_score_is_final_score(tmp_path):
    """偶像之路（N306）：名次页记的 TOWER_EXAM_RESULT 挂到上一场考试，最终分用它，不退回最后一步的画面分；
    同层再挑戦（剩余回合跳回去）另算一场，各自挂各自的结算分。"""

    def step(seq, rem, score, before=None):
        return {"seq": seq, "t": float(seq), "observations_before": before or [],
                "state": {"page": {"name": "HIF_EXAM"}, "exam_session": {"label": "tower-26"},
                          "exam": {"remaining_turns": rem, "score": score}},
                "decision": {"action": {"kind": "Skip"}, "source": "uinet"}}  # fmt: skip

    def result(seq, score):
        return {"seq": seq, "page": {"name": "TOWER_EXAM_RESULT"},
                "fields": {"score": score, "rank": 1, "passed": True, "entries": []}}  # fmt: skip

    seg = tmp_path / "job1"
    seg.mkdir()
    rows = [step(1, 16, 100000), step(2, 1, 141314), step(4, 16, 90000, [result(3, 146792)]), step(5, 1, 142170),
            {"seq": 7, "observations_before": [result(6, 147648)], "state": {"page": {"name": "TOWER_LAYERS"}}}]  # fmt: skip
    (seg / "steps.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    exams = build_exam_view.build("job1", tmp_path)["exams"]
    assert [(e["attempt"], e["final_score"]) for e in exams] == [(1, 146792), (2, 147648)]


def _exams(tmp_path, beats, label="r1"):
    """beats = [(剩余回合, 分数)] 或结算页 {"score": n}。"""
    seg = tmp_path / "job1"
    seg.mkdir()
    rows, before = [], []
    for i, b in enumerate(beats, 1):
        if isinstance(b, dict):
            before = [{"seq": i, "page": {"name": "HIF_EXAM_RESULT"}, "fields": {**b, "entries": []}}]
            continue
        rows.append({"seq": i, "t": float(i), "observations_before": before, "state": {"page": {"name": "HIF_EXAM"},
                     "exam_session": {"label": label}, "exam": {"remaining_turns": b[0], "score": b[1]}},
                     "decision": {"action": {"kind": "Skip"}, "source": "x"}})  # fmt: skip
        before = []
    (seg / "steps.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return [[s["score"] for s in e["steps"]] for e in build_exam_view.build("job1", tmp_path)["exams"]]


@pytest.mark.parametrize(
    "beats",
    [
        [(9, 0), (5, 2852), (7, 3008), (1, 90000)],  # 12-31 本战 R1：圆盘 4 +3
        [(5, 2852), (7, 2852), (6, 3008)],  # 分数没变
        [(12, 0), (14, 0), (13, 251)],  # 第 1 回合 0 分就加回合
        [(5, 2852), (7, None), (6, 3008)],  # 分数一拍没读到
        [(9, 0), (6, 30000), (5, 37811), (7, 3781), (6, 39000)],  # 加 2 回合那一拍分数少读一位
        [(12, 0), (9, 4911), (8, 4911), (10, 1384), (9, 1500)],  # 前两拍都读大了
    ],
)
def test_extra_turns_do_not_split_an_exam(tmp_path, beats):
    assert len(_exams(tmp_path, beats)) == 1


@pytest.mark.parametrize(
    "beats",
    [
        [(9, 0), (3, 50000), (9, 0), (1, 60000)],  # 中途再挑戦：分数从头
        [(9, 0), (1, 50000), {"score": 52000}, (9, 0), (1, 60000)],
        [(9, 0), (1, 0), {"score": 10}, (9, 0), (8, 60)],  # 上一场一直 0 分，靠结算页分开
        [(9, 0), (3, 0), (9, 0), (8, 60)],  # 0 分就重来
        [(9, 0), (4, 800), (9, None), (8, 60)],  # 新一场第一拍没读到分数
        [(9, 0), (4, 800), (9, 0), (8, 60)],  # 前一场只读到过一次分数
        [(9, 0), (5, 800), (4, 900), (7, 0), (6, 60)],  # 新一场开头几步没记到
    ],
)
def test_retry_still_splits(tmp_path, beats):
    assert len(_exams(tmp_path, beats)) == 2


def test_score_misread_high_does_not_split_on_extra_turns(tmp_path):
    """01-01 本战 R2：491 读成 4911，之后的正确读数（660…1384）因为「变低」没写进状态；一拍 +2 回合时分数看着从 4911 掉到 1384，
    一场被拆成 4,911 和 371,989 两条。按每步画面读数比，不拿停在错读上的状态比。"""
    seg = tmp_path / "job1"
    seg.mkdir()
    beats = [(12, 0, 0), (10, 4911, 4911), (11, 4911, 4911), (10, 660, 4911), (9, 1034, 4911), (8, 1384, 4911), (8, None, 4911),
             (10, 1384, 1384), (1, 220012, 220012)]  # fmt: skip
    rows = [{"seq": i, "t": float(i), "state": {"page": {"name": "HIF_EXAM"}, "exam_session": {"label": "r2"},
             "exam": {"remaining_turns": rem, "score": held}},
             "observation": {"seq": i, "page": {"name": "HIF_EXAM"}, "fields": {"remaining_turns": rem, "score": raw}},
             "decision": {"action": {"kind": "Skip"}, "source": "x"}} for i, (rem, raw, held) in enumerate(beats, 1)]  # fmt: skip
    (seg / "steps.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    exams = build_exam_view.build("job1", tmp_path)["exams"]
    assert [(e["label"], e["final_score"]) for e in exams] == [("r2", 220012)]
