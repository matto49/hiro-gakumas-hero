"""01-01 本战（20270101-164258-9071）：大薯ki 搜索整场少看 3 回合、饮料漏读后整场不搜。

- 「伝われ～～～っ！」被 P 道具连发两次，一拍 +2 回合（9 → 11）：读数被挂起、沿用 9，跟踪把本来算对的引擎往后推 2 回合，之后补不回来；
- 搜索前不核对剩余回合，照着错的回合数搜；
- 跟踪对得上的路径不按画面修饮料，连着 3 步核不上后整场不搜，局面后来对上了也不恢复。"""

import json
from types import SimpleNamespace

from hiro.brain.state import CAMPUS_HIRO, ExamMemory
from hiro.contracts import Action, Decision
from hiro.defaults import exam_state
from hiro.defaults.exam_state import screen_state

import pytest

STAR = "p_card-02-men-3_002"  # 私がスター：ターン追加+1
SMOOTHIE, BOOST = "pdrink_00-2-008", "pdrink_00-2-010"


# ---------------------------------------------------------------- 采信（没有引擎局面时靠胶囊）
def _frame(remaining, extra, **kw):
    return SimpleNamespace(raw={}, img=None, cards=[], drinks=[], remaining=remaining - extra, remaining_total=remaining,
                           extra_turns=extra, hp=18, genki=5, hand=None, **kw)  # fmt: skip


def _mem(remaining, *, extra=0, text="ターン追加+1"):
    from hiro.brain.cards import parse_tags

    m = ExamMemory(exam="r1")
    m.observe_turn(remaining)
    m.observe_extra(extra)
    card = SimpleNamespace(card_id="x", name="x", text=text, category="mental", tags=parse_tags("x", text))
    m.record_play(card, hp_before=None, profile=None)
    return m


def _read(m, remaining, extra):
    return screen_state(m, CAMPUS_HIRO, {"remaining_turns": remaining, "hand": []}, _frame(remaining, extra))


@pytest.mark.parametrize("last, before, now, extra", [(9, 0, 11, 2), (8, 1, 10, 3), (5, 1, 7, 3)])
def test_two_added_turns_are_accepted_at_once(last, before, now, extra):
    """R1 9 → 9+2、R2 7+1 → 7+3、12-31 R1 4+1 → 4+3：刚打的牌写着追加回合，胶囊正好多这么多。"""
    m = _mem(last, extra=before)
    assert _read(m, now, extra).remaining_turns == now
    assert (m.last_remaining, m.pending_remaining, m.extra_turns, m.turn) == (now, None, extra, 1)


@pytest.mark.parametrize(
    "last, now, extra, text",
    [
        (3, 13, 0, "ターン追加+1"),  # 圆盘读错：胶囊没变
        (9, 11, 2, "元気+5"),  # 刚打的牌不加回合
        (9, 12, 2, "ターン追加+1"),  # 胶囊多 2、总数多 3：对不上
        (10, 1, 0, "ターン追加+1"),
        (12, 1, 0, "ターン追加+1"),
    ],
)
def test_misreads_are_still_held(last, now, extra, text):
    m = _mem(last, text=text)
    assert _read(m, now, extra).remaining_turns == last
    assert (m.last_remaining, m.pending_remaining) == (last, now)


def test_turn_evidence_is_for_the_last_action_only():
    m = _mem(9)
    m.record_skip()
    assert _read(m, 11, 2).remaining_turns == 9
    assert "turn_added" not in m.to_dict()
    assert ExamMemory.from_dict(_mem(9).to_dict()).turn_added is True


# ---------------------------------------------------------------- 引擎跟踪（画面 = 模拟器自己打的一局）
def _truth(drinks=(), label="r1"):
    from hiro.brain.battle import BattleBrain
    from hiro.sim import interval as iv
    from hiro.sim import resource as rv
    from hiro.sim.env import SimGame

    deck = list(rv.REFERENCE_DECK)
    setup, _ = rv.setup_for(label, deck=deck, drinks=list(drinks), hp=30, max_hp=33, permil=None)
    game = SimGame(iv._env(setup, seed=7), label, CAMPUS_HIRO)
    game.memory = BattleBrain(CAMPUS_HIRO, None).new_memory(label)
    return deck, game


LESSONS = {"vocal": "Vo", "dance": "Da", "visual": "Vi"}


def _source(deck, truth, label="r1"):
    from hiro.sim.screen_source import SimScreenExamStateSource

    produce = {"deck": [{"card_id": c, "upgrade": u} for c, u in deck]}
    exam = {"turn_types": [LESSONS[t["lesson"]] for t in truth.env.turns]}
    ses = SimpleNamespace(
        state=SimpleNamespace(produce=produce, exam=exam, conflicts=[]), notes=[], note=lambda t: None
    )
    src = SimScreenExamStateSource()
    src.begin({"exam": label, "profile": CAMPUS_HIRO, "session": ses})
    return src


def _left(env):
    return len(env.turns) - env.turn


def _add_turns(env, n):
    from gakumas_exam import native

    st = json.loads(env.rx.export_json())
    st["extra_turn"] += n
    st["remain_turn"] += n
    env.rx = native._rs.Exam(native.master_path(env.master), json.dumps(st))
    env._sync_turns()


def _play_out(monkeypatch, *, prefer=(), before=None, misread=None, steps=40):
    """「画面」照着 truth 走，src 从读帧（采信剩余回合）到跟踪整条跑。返回 [(真实剩余, 采信的, 引擎的, 引擎局面, 当时真值的回合下标)]。"""
    monkeypatch.setattr(exam_state, "screen_fields", lambda raw, session=None, img=None: dict(raw))
    deck, truth = _truth()
    src, mem = _source(deck, truth), ExamMemory(exam="r1", max_hp=33)
    out = []
    for n in range(steps):
        if before is not None:
            before(n, truth)
        if truth.ended:
            break
        real = truth.state()
        if not real.hand:
            truth.step({"kind": "end_turn"})
            src.executed(Action.from_legal("skip"), None)
            continue
        left = _left(truth.env)
        shown = misread.get(n, left) if misread else left
        raw = {"remaining_turns": shown, "hp": real.hp, "genki": real.genki, "motivation": real.motivation, "score": real.score,
               "impression": real.impression, "attr": LESSONS[truth.env.turns[truth.env.turn]["lesson"]],
               "hand": [c.to_dict() for c in real.hand], "drinks": []}  # fmt: skip
        fr = SimpleNamespace(raw=raw, img=None, cards=[SimpleNamespace(card=None, available=c.available) for c in real.hand],
                             drinks=[], remaining=shown, remaining_total=shown, extra_turns=0, hp=real.hp, genki=real.genki, hand=None)  # fmt: skip
        state, _ = src.read(fr, mem)
        env = src.game.env if src.game is not None else None
        out.append((left, state.remaining_turns, env and _left(env), env, truth.env.turn))
        plays = [a for a in real.legal_actions() if a.startswith("play:")]
        want = [a for a in plays if real.hand[int(a.split(":")[1])].card_id in prefer]
        act = (want or plays or ["skip"])[0]
        if act == "skip":
            mem.record_skip()
            truth.step({"kind": "end_turn"})
        else:
            i = int(act.split(":")[1])
            mem.record_play(real.hand[i], hp_before=real.hp, profile=None)
            truth.step({"kind": "play", "id": truth._hand[i]})
        src.executed(Action.from_legal(act), None)
    assert truth.ended
    return out, truth, src


@pytest.mark.sim_master
def test_engine_expectation_accepts_two_turns_at_once(monkeypatch):
    """引擎把这张牌推完正好是画面上的回合数：当拍采信，引擎不被往后推，回合属性照日程（加出来的沿用最后一回合）。"""
    from gakumas_exam.native_battle import NativeBattle

    real = NativeBattle._apply

    def twice(self, action):  # P 道具让「ターン追加」多发动一次
        before = self.rx.extra_turn
        real(self, action)
        if self.rx.extra_turn > before:
            _add_turns(self, 1)

    monkeypatch.setattr(NativeBattle, "_apply", twice)
    out, truth, src = _play_out(monkeypatch, prefer=(STAR,))
    assert truth.env.extra_turns_added >= 2
    assert [(a, b, c) for a, b, c, *_ in out if not a == b == c] == []
    assert all(env.turn == turn for *_, env, turn in out)
    last = out[-1][3]
    assert [t["lesson"] for t in last.turns] == [t["lesson"] for t in truth.env.turns]
    assert src.stats["lost"] == 0


@pytest.mark.sim_master
@pytest.mark.parametrize("at", [2, 6])
def test_engine_catches_up_with_turns_it_missed(monkeypatch, at):
    """引擎没算到的加回合：连着两拍都少，就补到和画面一致（以前只会往后推，越差越多，最后「重建失败：ended」）。"""

    def hidden(n, truth):
        if n == at:
            _add_turns(truth.env, 1)

    out, _, src = _play_out(monkeypatch, before=hidden)
    bad = [n for n, (a, _, c, *_) in enumerate(out) if a != c]
    assert set(bad) <= {at, at + 1}, [(a, c) for a, _, c, *_ in out]
    assert src.stats["lost"] == 0
    assert all(env.turn == turn for *_, env, turn in out[at + 2 :])  # 回合号没错位


@pytest.mark.sim_master
@pytest.mark.parametrize("wrong", [1, 11, 2])
def test_held_reading_never_moves_the_engine(monkeypatch, wrong):
    """一拍错读（挂起、沿用上一次的）：不拿沿用的数推引擎，也不给引擎加回合。"""
    out, _, src = _play_out(monkeypatch, misread={4: wrong})
    assert [(a, c) for a, _, c, *_ in out if a != c] == []
    assert src.stats["lost"] == 0


@pytest.mark.sim_master
def test_one_beat_reading_one_too_many_gives_no_turn(monkeypatch):
    """多读 1 会被当成加回合直接采信（N352 照旧）：只有一拍时不给引擎加回合。"""
    probe, *_ = _play_out(monkeypatch)
    out, truth, src = _play_out(monkeypatch, misread={4: probe[4][0] + 1})
    assert [(a, c) for a, _, c, *_ in out if a != c] == []
    assert src.game is None or src.game.env.extra_turns_added == truth.env.extra_turns_added


@pytest.mark.sim_master
@pytest.mark.parametrize("at", [(0,), (2,), (4,), (6,), (4, 5)])
def test_reading_one_too_few_does_not_shift_the_turn_number(monkeypatch, at):
    """少读 1 会被直接采信（N352 照旧）：手牌还是引擎推出来的那一手 = 没换回合，不推引擎；读回后回合号、审查日程都不错位。"""
    probe, *_ = _play_out(monkeypatch)
    out, _, src = _play_out(monkeypatch, misread={n: probe[n][0] - 1 for n in at})
    later = out[at[-1] + 3 :]
    assert later and [(a, c) for a, _, c, *_ in later if a != c] == []
    assert all(env.turn == turn for *_, env, turn in later)
    assert src._turn_shift == 0 and src.stats["lost"] == 0


@pytest.mark.sim_master
def test_number_refreshed_one_beat_late_after_the_turn_changed(monkeypatch):
    """换了回合、数字还是上一回合的（晚一拍刷新）：下一拍读到新数字后接上，引擎自己的回合数和回合表也一致。"""
    probe, *_ = _play_out(monkeypatch)
    turns = [n for n in range(1, len(probe)) if probe[n][0] == probe[n - 1][0] - 1]
    for k in turns[:-1]:
        out, _, src = _play_out(monkeypatch, misread={k: probe[k][0] + 1})
        later = out[k + 3 :]
        assert [(k, a, c) for a, _, c, *_ in later if a != c] == []
        assert all(env.turn == turn for *_, env, turn in later)
        assert all(env.rx.limit_turn + env.rx.extra_turn == len(env.turns) for *_, env, _ in later)
        assert src._turn_shift == 0 and src.stats["lost"] == 0


@pytest.mark.sim_master
@pytest.mark.parametrize("at", [2, 4])
def test_pushed_turn_is_taken_back(monkeypatch, at):
    """手牌也对不上（只能按画面重建）时少读 1：引擎被推了一回合，读回后退回去，不当成漏算的追加回合。"""
    from hiro.sim.track import SimTracker, SyncResult

    probe, *_ = _play_out(monkeypatch)
    monkeypatch.setattr(SimTracker, "sync", lambda self, screen: SyncResult(None, "hand"))
    out, truth, src = _play_out(monkeypatch, misread={at: probe[at][0] - 1})
    later = out[at + 3 :]
    assert later and [(a, c) for a, _, c, *_ in later if a != c] == []
    assert all(env.turn == turn for *_, env, turn in later)
    assert len(out[-1][3].turns) == len(truth.env.turns) and src._turn_shift == 0


@pytest.mark.sim_master
def test_stale_frame_after_adding_two_turns(monkeypatch):
    """加 2 回合后第一拍还是旧数字：引擎不往后推，下一拍读到新数字当拍采信。"""
    from gakumas_exam.native_battle import NativeBattle

    real = NativeBattle._apply

    def twice(self, action):
        before = self.rx.extra_turn
        real(self, action)
        if self.rx.extra_turn > before:
            _add_turns(self, 1)

    monkeypatch.setattr(NativeBattle, "_apply", twice)
    probe, *_ = _play_out(monkeypatch, prefer=(STAR,))
    k = next(i for i in range(1, len(probe)) if probe[i][0] >= probe[i - 1][0] + 2)
    out, _, src = _play_out(monkeypatch, prefer=(STAR,), misread={k: probe[k - 1][0]})
    assert [(a, b, c) for a, b, c, *_ in out[k + 1 :] if not a == b == c] == []
    assert all(env.turn == turn for *_, env, turn in out)
    assert src._turn_shift == 0 and src.stats["lost"] == 0


@pytest.mark.sim_master
def test_real_added_turn_is_not_taken_back(monkeypatch):
    """引擎漏算的加回合正在等确认，下一拍换了回合、数字晚一拍才刷新：再下一拍读小是真的换了回合，不撤刚补的。"""
    probe, *_ = _play_out(monkeypatch)
    turns = [n for n in range(1, len(probe)) if probe[n][4] != probe[n - 1][4]]
    ks = [k for k in turns[1:-2] if k - 1 not in turns]  # 加回合和换回合在同一拍时剩余回合不变，画面上分不清
    assert len(ks) >= 3
    for k in ks:

        def hidden(n, truth, at=k - 1):
            if n == at:
                _add_turns(truth.env, 1)

        out, _, src = _play_out(monkeypatch, before=hidden, misread={k: probe[k][0] + 2})
        later = out[k + 3 :]
        assert [(k, a, c) for a, _, c, *_ in later if a != c] == []
        assert all(env.turn == turn for *_, env, turn in later), k
        assert src._turn_shift == 0


def _resume(monkeypatch, *, add, crash, misread, label="r1", beats=9, actions=3, known=True, prefer=()):
    """第 1 回合能打 actions 张；打完第 1 张后加 add 回合，第 crash 拍前崩溃（记忆存盘再读回，引擎重建）。misread = {崩溃后第几拍: 差几}。
    known：续跑后重建的引擎也知道能打 actions 张；实机不知道，只有基础 1 张。prefer：先打哪几张。
    返回崩溃后每拍 (真实剩余, 引擎剩余, 真实回合下标, 引擎对应的回合下标, 真实还能打几张, 引擎以为还能打几张)；引擎下标 None = 没有局面或日程对不齐。"""
    from hiro.sim.screen_source import SimScreenExamStateSource

    monkeypatch.setattr(exam_state, "screen_fields", lambda raw, session=None, img=None: dict(raw))
    new_game = SimScreenExamStateSource._new_game

    def more_actions(self, setup, memory):
        game = new_game(self, setup, memory)
        if known or not resumed:
            game.env.actions = actions
        return game

    resumed = False
    monkeypatch.setattr(SimScreenExamStateSource, "_new_game", more_actions)
    deck, truth = _truth(label=label)
    truth.env.actions = actions
    src, mem, out = _source(deck, truth, label), ExamMemory(exam=label, max_hp=33), []
    for n in range(crash + beats):
        if n == 1 and add:
            _add_turns(truth.env, add)
            mem.turn_added = True
        if n == crash:
            resumed = True
            src, mem = _source(deck, truth, label), ExamMemory.from_dict(json.loads(json.dumps(mem.to_dict())))
        real = truth.state()
        assert real.hand and not truth.ended
        left, off = _left(truth.env), misread.get(n - crash, 0)
        pill = max(0, (add if n >= 1 else 0) + off)
        raw = {"remaining_turns": left + off, "hp": real.hp, "genki": real.genki, "motivation": real.motivation, "score": real.score,
               "impression": real.impression, "attr": LESSONS[truth.env.turns[truth.env.turn]["lesson"]],
               "hand": [c.to_dict() for c in real.hand], "drinks": []}  # fmt: skip
        fr = SimpleNamespace(raw=raw, img=None, cards=[SimpleNamespace(card=None, available=c.available) for c in real.hand], drinks=[],
                             remaining=left + off - pill, remaining_total=left + off, extra_turns=pill, hp=real.hp, genki=real.genki, hand=None)  # fmt: skip
        src.read(fr, mem)
        if n >= crash:
            env = src.game.env if src.game is not None else None
            at = None if env is None or src._turn_shift is None else env.turn + src._turn_shift
            out.append((left, env and _left(env), truth.env.turn, at, truth.env.actions, env and env.actions))
        plays = [a for a in real.legal_actions() if a.startswith("play:")]
        act = next((a for a in plays if real.hand[int(a[5:])].card_id in prefer), (plays or ["skip"])[0])
        if act == "skip":
            mem.record_skip()
            truth.step({"kind": "end_turn"})
        else:
            k = int(act.split(":")[1])
            mem.record_play(real.hand[k], hp_before=real.hp, profile=None)
            truth.step({"kind": "play", "id": truth._hand[k]})
        src.executed(Action.from_legal(act), None)
    return out


@pytest.mark.sim_master
@pytest.mark.parametrize("known", [True, False], ids=["known", "one"])
@pytest.mark.parametrize("label", ["r1", "r2"])
@pytest.mark.parametrize("misread", [{}, {0: 1}, {0: -1}, {1: 1}, {1: -1}], ids=str)
@pytest.mark.parametrize("crash", [1, 2, 3, 5])
@pytest.mark.parametrize("add", [0, 1, 2])
def test_resume_keeps_the_turn_number(monkeypatch, add, crash, misread, label, known):
    """打过牌后崩溃续跑（第 1 回合里 / 之后），头两拍各读错 1：之后剩余回合、回合号都对，日程不作废。"""
    out = _resume(monkeypatch, add=add, crash=crash, misread=misread, label=label, known=known)
    later = out[max(misread, default=-1) + 3 :] if misread else out
    assert len(later) >= 4
    assert [(a, b, t, at) for a, b, t, at, *_ in later if a != b or t != at] == [], out


@pytest.mark.sim_master
@pytest.mark.parametrize("label", ["r1", "r2"])
def test_resume_does_not_give_an_extra_play(monkeypatch, label):
    """连着打两张自带追加行动的牌，中间崩溃续跑：引擎以为还能打几张和真值一样，搜索不会按多打一张来算。"""
    extra = ("p_card-00-sup-3_027", "p_card-02-sup-3_178")
    out = _resume(monkeypatch, add=0, crash=1, misread={}, label=label, actions=1, prefer=extra)
    assert [t for _, _, t, *_ in out[:3]] == [0, 0, 1]  # 两张都打在第 1 回合
    assert [(n, *x) for n, x in enumerate(out) if x[4] != x[5] or x[0] != x[1] or x[2] != x[3]] == []


# ---------------------------------------------------------------- 饮料
def _drinks(*ids):
    return [SimpleNamespace(slot=i, drink_id=d, name=d) for i, d in enumerate(ids)]


def _sync_drinks(seen, *, unread=0):
    """开场画面认出 1 瓶，第二拍按 seen 读到饮料；返回引擎里的饮料。"""
    deck, truth = _truth()
    src, mem = _source(deck, truth), ExamMemory(exam="r1", max_hp=33, turn=1)
    state = truth.state()
    state.drinks = _drinks(SMOOTHIE)
    src._sync(state, mem)
    assert list(src.game.env.rx.drinks) == [SMOOTHIE]
    state = truth.state()
    state.drinks = _drinks(*seen)
    src.drinks_unread = unread
    src._sync(state, mem)
    assert src.stats["rebuilt"] == 0  # 跟踪对得上的路径
    return sorted(src.game.env.rx.drinks)


@pytest.mark.sim_master
def test_tracked_step_takes_drinks_from_the_screen():
    assert _sync_drinks([SMOOTHIE, BOOST]) == [SMOOTHIE, BOOST]
    assert _sync_drinks([]) == []


@pytest.mark.sim_master
def test_unrecognized_slot_does_not_remove_a_drink():
    assert _sync_drinks([], unread=1) == [SMOOTHIE]


@pytest.mark.sim_master
def test_unread_slots_are_counted_from_the_raw_reading(monkeypatch):
    from hiro.sim.screen_source import SimScreenExamStateSource

    src = SimScreenExamStateSource()
    monkeypatch.setattr(exam_state, "screen_fields", lambda raw, session=None, img=None: {"hand": []})
    monkeypatch.setattr(src, "_sync", lambda state, memory: None)
    src.begin({"exam": "r2", "profile": CAMPUS_HIRO, "session": None})
    slots = [{"state": s} for s in ("unknown", "empty", "empty", "empty")]
    src.read(SimpleNamespace(raw={"drink_slots": slots}, img=None, cards=[], drinks=[], hp=1, genki=0), _mem(9))
    assert src.drinks_unread == 1


# ---------------------------------------------------------------- 搜索前核对 / 退回后恢复
class _Rx:
    ended, limit_turn, extra_turn = False, 9, 0

    def __init__(self, left=9, drinks=()):
        self.current_turn, self.drinks, self.turn_card_play_count = 10 - left, list(drinks), 0

    def zone(self, z):
        return [0] if z == "hand" else []

    def card_info(self, g):
        return ("c0", 0, None)

    def clone(self):
        return self

    def advance(self):
        pass

    def legal_actions(self):
        return [("play", 0), ("end",)]


@pytest.fixture()
def adv(monkeypatch):
    from hiro.bench_bridge.advisor import BenchAdvisor
    from hiro.search import advisor as sa

    monkeypatch.setenv("HIRO_BENCH_ADVISOR", "0")
    monkeypatch.setattr(BenchAdvisor, "decide", lambda self, *a, **k: Decision(Action.skip(), "退回", "rule", None))
    hit = {"best": ("play", 0), "votes": [(("play", 0), 1, 0.0)], "worlds": [(0, 0, 0)], "seconds": 0}
    monkeypatch.setattr(sa, "_rs", lambda: SimpleNamespace(search=lambda *a, **k: hit))
    a = sa.SearchAdvisor(CAMPUS_HIRO, None)
    a.on_round_start(1, {"exam": "r1", "idol": "i_card-shro-3-007", "deck": []})
    a.tracker = SimpleNamespace(played_card=lambda c: None, drank=lambda d: None)
    return a


def _step(adv, *, engine=9, screen=9, drinks=(), engine_drinks=(), unread=0, lost=False, mem=None):
    """一步决策 → 搜了没有。"""
    game = SimpleNamespace(env=SimpleNamespace(rx=_Rx(engine, engine_drinks), known_turns=frozenset()))
    hand = [SimpleNamespace(slot=0, card_id="c0", name="c0")]
    state = SimpleNamespace(hand=hand, drinks=_drinks(*drinks), sim_game=None if lost else game, sim_exact_exam=True,
                            remaining_turns=screen, sim_drinks_unread=unread)  # fmt: skip
    mem = mem or SimpleNamespace(turn=1, last_remaining=screen, pending_remaining=None)
    return adv.decide(state, mem, None, [Action.play_card(0), Action.skip()]).source == "search"


def test_search_checks_the_remaining_turns(adv):
    assert _step(adv)
    assert not _step(adv, engine=7, screen=10)
    assert _step(adv, screen=None)  # 没读到：不拿来核对


def test_held_reading_is_not_a_mismatch(adv):
    held = SimpleNamespace(turn=1, last_remaining=9, pending_remaining=11)
    assert _step(adv, engine=11, screen=9, mem=held)  # 引擎是挂起的那个数
    assert _step(adv, engine=9, screen=9, mem=held)
    assert not _step(adv, engine=4, screen=9, mem=held)


def test_drinks_are_compared_by_id_and_unread_slots_allowed(adv):
    assert _step(adv, drinks=(SMOOTHIE, BOOST), engine_drinks=(BOOST, SMOOTHIE))
    assert not _step(adv, drinks=(SMOOTHIE,), engine_drinks=(BOOST,))
    assert not _step(adv, drinks=(SMOOTHIE,), engine_drinks=(SMOOTHIE, BOOST))
    assert _step(adv, drinks=(SMOOTHIE,), engine_drinks=(SMOOTHIE, BOOST), unread=1)
    assert _step(adv, drinks=(SMOOTHIE,), engine_drinks=(SMOOTHIE,), unread=1)
    assert not _step(adv, drinks=(SMOOTHIE,), engine_drinks=(BOOST,), unread=1)


def test_search_resumes_after_the_state_matches_again(adv, caplog):
    caplog.set_level("INFO", logger="hiro.search")
    assert [_step(adv, engine=7) for _ in range(3)] == [False] * 3
    assert "先不搜" in caplog.text
    caplog.clear()
    assert not _step(adv, engine=4) and "4" in caplog.text  # 停搜期间写这一步实际差在哪
    caplog.clear()
    assert [_step(adv), _step(adv), _step(adv)] == [False, True, True]  # 连着两步核对上才恢复
    assert "恢复" in caplog.text and "1/2" in caplog.text


def test_resume_needs_consecutive_matches(adv):
    for _ in range(3):
        _step(adv, engine=7)
    assert not any(
        [_step(adv), _step(adv, engine=7), _step(adv), _step(adv, lost=True), _step(adv), _step(adv, engine=7)]
    )
    assert [_step(adv), _step(adv)] == [False, True]
    assert [_step(adv, engine=7), _step(adv)] == [False, True]  # 恢复后错一步只退那一步


def test_players_quick_choice_is_never_resumed(monkeypatch, adv):
    monkeypatch.setenv("HIRO_EXAM_SEARCH_MAIN", "r2")
    adv.on_round_start(1, {"exam": "r1", "idol": "i_card-shro-3-007", "deck": []})
    assert adv.off_why and not any(_step(adv) for _ in range(6))


# ---------------------------------------------------------------- 饮料格识别：第 3 格中心差 1 像素
def test_drink_slot_one_pixel_off_is_recognized(monkeypatch):
    from hiro import master
    from hiro.vision import items

    import numpy as np

    rng = np.random.default_rng(0)
    icons = rng.integers(0, 255, (2, items.DRINK_SIZE, items.DRINK_SIZE, 3)).astype(np.uint8)
    rows = []
    for im in icons:
        t = items._highpass(im).ravel()
        t = t - t.mean()
        rows.append(t / np.linalg.norm(t))
    ones = np.ones((2, rows[0].size), np.float32)
    lib = items.IconLibrary(["a", "b"], np.stack(rows), ones, ones.sum(axis=1), items.DRINK_SIZE, {})
    monkeypatch.setattr(items, "_library", lambda kind, size: lib)
    monkeypatch.setattr(master, "drink_by_asset", lambda a: SimpleNamespace(id=f"id-{a}", name=a))
    img = np.full((1280, 720, 3), 128, np.uint8)
    half = items.DRINK_SIZE // 2
    for slot, dx, icon in ((1, 0, 0), (2, -1, 1)):
        cx, cy = items.DRINK_CENTERS[slot]
        img[cy - half : cy + half, cx + dx - half : cx + dx + half] = icons[icon]
    got = items._read_drink_slots(img)
    assert [(d["state"], d["drink_id"]) for d in got] == [
        ("empty", None),
        ("drink", "id-a"),
        ("drink", "id-b"),
        ("empty", None),
    ]
    assert got[2]["center"] == list(items.DRINK_CENTERS[2])  # 点击位置不变
