"""未读剧情分成 S / A / B / C / X 五类，按类选「暂停等待 / 自动跳过」（12-30 用户定）。

| 类 | 内容 | 缺省 |
|---|---|---|
| S 重要 | 偶像卡、支援卡、親愛度 | 等 |
| A 次要 | 考试没过的剧情；初的「試験の結果は…」（过没过标题相同） | 等 |
| B 一般 | おでかけ、结局、育成課題達成、开局和考试前后的谈话、老师讲解（赛制说明、追い込みレッスン、试镜选择）、「気になる様子」、初的授業 | 等 |
| C 凑数 | H.I.F 的授業、N.I.A 営業、只有一两句的过场（考试前日 / 前、「第N回『選抜試験』へ」、「最終評価は……」等结果、「今日は休もう」） | 跳 |
| X 未识别 | 页签读不到、对不上 | 等 |

设置写成一个字符串（环境变量 HIRO_UNREAD_STORY、settings.json 的 unread_story、run start --unread-story 都用它）：
要等的类用逗号连起来（"S,A,B,X"）；"stop" = 都等，"skip" = 都跳（原来就有的两个值，意思不变）；没设 = 缺省。

只管培育剧情：日常等非培育任务、回首页路上遇到的（偶像生日剧情等）一律等，和设置无关（12-30 用户定）。
零台词的过场演出（选拔突破、本战 R1 终了 / 开场 / 优胜，NO_LINE_TITLES）不算剧情，任何设置下都不等人、不通知（12-30 用户定）。

分类只看左上角页签（日文；汉化插件开着时也是日文）。只有认得准的才归类：C 的标题要逐字对上，拿不准一律 X。S 反过来放宽：先看是不是 S，再看别的。
"""

from __future__ import annotations

import functools
import logging
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher

logger = logging.getLogger(__name__)

KINDS = "SABCX"
NAMES = {"S": "重要剧情", "A": "次要剧情", "B": "一般剧情", "C": "凑数剧情", "X": "未识别剧情"}
DEFAULT_WAITS = frozenset("SABX")


def parse(value: str | None) -> frozenset[str] | None:
    """设置字符串 → 要等的类；没设或认不出返回 None（调用方用缺省）。"""
    v = (value or "").strip().lower()
    if v in ("skip", "stop"):
        return frozenset(KINDS if v == "stop" else "")
    got = [x.strip().upper() for x in v.split(",")]
    return frozenset(got) if v and all(len(x) == 1 and x in KINDS for x in got) else None


def dump(waits: Iterable[str]) -> str:
    """要等的类 → 设置字符串。"""
    waits = set(waits)
    return {0: "skip", len(KINDS): "stop"}.get(len(waits), ",".join(k for k in KINDS if k in waits))


@dataclass(frozen=True)
class Story:
    """一段剧情的分类。source：来源（授業 / 営業 / おでかけ），后半段靠它接上；half：左上角已经换成行动页信息（后半段），
    只有页签上的来源、没有剧情标题；tab：页签原文（写日志用）；outside：不是培育剧情（偶像生日剧情等），不按类、一律等；
    scene：零台词的过场演出，也不按类、一律不等。"""

    kind: str = "X"
    source: str = ""
    half: bool = False
    tab: str = ""
    outside: bool = False
    scene: bool = False

    def __str__(self) -> str:
        if self.scene:
            return f"过场演出（页签：{self.tab}）"
        if self.outside:
            return f"非培育剧情（页签：{self.tab or '没读到'}）"
        return f"{self.kind} 类 {NAMES[self.kind]}（页签：{self.tab or '没读到'}）"


UNKNOWN = Story()

LESSON, SALES, OUTING = "授業", "営業", "おでかけ"
COMMU = "プロデュースコミュ"
GOAL = "育成課題達成"
DEARNESS = "親愛度"
BIRTHDAY = "誕生日"  # 过 0 点后游戏自己放的偶像生日剧情，标题「十王星南誕生日」

# 页签的位置（720×1280，字的中心）。两行的：第一行 y≈50、第二行 y≈79；只有一行的 y≈69。换成行动页信息后（後半段）那一行在 y≈61，
# 右边还有体力「31/36」。263 张实机帧里每种都只差 1–2 像素
TAB_X = 330
ROW1, ROW2, ROW_ONE, ROW_HUD = (42, 57), (71, 88), (65, 74), (57, 65)
HUD_AREA = (420, 140)  # 右上角行动页信息（体力、「審査基準」）的中心在这以内 / 以上
HUD_HP = re.compile(r"\d+/\d+")
HUD_WORD = "審査基準"

SALES_TITLES = frozenset(
    (
        "ちびっこ体操教室",
        "イベントカフェPR",
        "インタビュアー",
        "キャンプ場体験",
        "ゲーム体験",
        "サイン会",
        "スパリゾートPR",
        "トークイベント",
        "ヒーローショーの司会",
        "ミニライブ",
        "ヨガ体験",
        "ラジオの公開収録",
        "商店街イベント",
        "天川イベントガール",
        "天川観光大使",
        "握手会",
        "映画上映イベント",
        "森林浴スポット撮影",
        "水族館のナビ収録",
        "清掃ボランティア",
        "温泉PR",
        "脱出ゲームPR",
        "街頭キャンペーン",
        "試飲販売",
    )
)
OPENING_TITLES = frozenset(
    ("H.I.F選抜試験", "H.I.F本戦")
)  # 赛制说明。和过场演出「『H.I.F本戦』優勝！」很像，带标点逐字比
# 一两句的过场。连引号一起逐字比：「『選抜試験』の結果は……」和初的「試験の結果は…」（A，三十多句）很像；只有末尾的省略号不计
SHORT_TITLES = re.compile(
    r"第[1-3]回『選抜試験』[へヘ]?"  # 考前送行：末尾的「へ」OCR 每次都漏，允许没有
    r"|第[1-3]回『選抜試験』前|『本戦』ラウンド[12]前|(中間|最終)試験前日|([12]次|最終)オーディション前日"
    r"|(『選抜試験』の結果は|『H\.I\.F』本戦の結果は|最終評価は)[.・]*"
    r"|今日は休もう"
)

# A、B 的标题去掉标点再比（「試験の結果は…」的点数、「！」有没有读到不影响）
FAILED_TITLES = frozenset(
    ("試験の結果は", "もう一度一緒に", "次こそは絶対に", "まだ終われない", "まだ終わらせたくない")
)
# 过场演出：一句台词都没有，只有约 2 秒的标题动画（公开台词文件 + 12-28 实机）
NO_LINE_TITLES = frozenset(
    (
        "HIF選抜試験第1回突破",
        "HIF選抜試験第2回突破",
        "HIF選抜試験第3回突破",
        "HIF選抜試験突破",
        "HIF本戦ラウンド1終了",
        "いざHIF本戦",
        "HIF本戦優勝",
    )
)
SCENE_TITLES = frozenset(
    (
        "気になる様子",
        "当日",
        "いざ中間試験へ",
        "いざ最終試験へ",
        "もっと夢へ近づくために",
        "まだまだここから",
        "まだまだこれから",
        "もっともっと先へ",
        "もっと先へ",
        "さらなる高みへ",
        "気合は十分",
        "準備は万端",
        "めざせNIA制覇",
        "めざせ選抜試験突破",
        "TrueEnd",
        "NormalEnd",
        "プロデュース開始",
        # 老师讲解
        "追い込みレッスン開始",
        "定期公演初",
        "NEXTIDOLAUDITION",
        "決戦の舞台へ",
        "1次オーディション選択",
        "2次オーディション選択",
        "最終オーディション選択",
    )
)
SCENE_PATTERN = re.compile(r"【[A-Z]End】.*|.{2,8}始動")

JAPANESE = re.compile(r"[ぁ-んァ-ヶ一-龥]")
PUNCT = re.compile(r"[・,、.。…!?~\-「」『』]")
NAME_SAME = 0.75  # 支援卡名、「プロデュースコミュ」相似度达到这个算同一个（OCR 会错读一两个字）


def _text(t: str) -> str:
    """全角英数 / 标点统一成半角，去掉空白；汉化插件开着时「抜」会读成「拔」，换回来。"""
    return re.sub(r"\s", "", unicodedata.normalize("NFKC", t)).replace("拔", "抜")


def _bare(t: str) -> str:
    return PUNCT.sub("", t)


def _like(a: str, b: str) -> bool:
    return SequenceMatcher(None, a, b).ratio() >= NAME_SAME


def same_tab(a: str, b: str) -> bool:
    """两次读到的页签是不是同一段剧情：逐行比，容错一两个字，话数 / 回数的数字要一样；都没读到不算。"""
    rows = [[t for x in s.split(" / ") if len(t := _bare(_text(x))) > 1] for s in (a, b)]  # 单个字是图标读出来的
    if not rows[0] or len(rows[0]) != len(rows[1]):
        return False
    return all(_like(x, y) and re.findall(r"\d+", x) == re.findall(r"\d+", y) for x, y in zip(*rows, strict=True))


@functools.lru_cache(maxsize=1)
def _load_support_names() -> tuple[str, ...]:
    from hiro.state.catalog import catalog

    names = {_bare(_text(str(r.get("name") or ""))) for r in catalog().rows_merged("SupportCard")}
    if not names - {""}:
        raise LookupError("主数据里没有支援卡")
    return tuple(sorted(names - {""}))


def support_names() -> tuple[str, ...]:
    """支援卡名（页签第一行就是它）；主数据读不到时为空：支援卡剧情会归 X。"""
    try:
        return _load_support_names()  # 失败不进缓存，主数据备好后能读到
    except Exception as e:  # noqa: BLE001
        logger.warning("未读剧情：读不到支援卡名，支援卡剧情会归未识别：%r", e)
        return ()


def _commu_kind(title: str) -> tuple[str, str]:
    """「プロデュースコミュ」下面那一行标题 →（类, 来源）。"""
    if title in SALES_TITLES:
        return "C", SALES
    if SHORT_TITLES.fullmatch(title):
        return "C", ""
    bare = _bare(title)
    if bare in FAILED_TITLES:
        return "A", ""
    if title in OPENING_TITLES or bare in SCENE_TITLES or SCENE_PATTERN.fullmatch(bare):
        return "B", ""
    return "X", ""


def _source_kind(source: str, family: str | None) -> str:
    """授業的页签各模式一样：H.I.F 全员共用（C），初每个偶像一份（B）；不知道是哪个模式不猜。"""
    if source == LESSON:
        return {"hif": "C", "hajime": "B"}.get(family or "", "X")
    return {SALES: "C", OUTING: "B"}.get(source, "X")


def classify(boxes, family: str | None = None) -> Story:
    """整帧的 OCR 框（.text、.rect.center.x / .y，720×1280）→ Story。family：hif / hajime / nia，不知道给 None。"""
    items = [(t, *b.rect.center) for b in boxes if (t := _text(b.text))]
    left = sorted(((x, y, t) for t, x, y in items if x < TAB_X and y < ROW2[1]), key=lambda i: (i[1] > ROW1[1], i[0]))
    tab = " / ".join(t for _, _, t in left)

    def row(ys: tuple[int, int]) -> str:
        return "".join(t for _, y, t in left if ys[0] <= y < ys[1])

    first, title, single = row(ROW1), row(ROW2), row(ROW_ONE)
    # S 最先看、放宽认：認成别的类被跳掉是最不能接受的
    if _like(first, DEARNESS) or DEARNESS in "".join(t for _, _, t in left) or re.search(r"\d話$", title):
        return Story("S", tab=tab)
    named = bool(first) and not _like(first, COMMU) and not _like(first, GOAL)
    if named and any(_like(_bare(first), n) for n in support_names()):
        return Story("S", tab=tab)
    if any(t.endswith(BIRTHDAY) for _, _, t in left):
        return Story(tab=tab, outside=True)
    top = [(t, x) for t, x, y in items if y < HUD_AREA[1]]
    if any(HUD_WORD in t or (x < HUD_AREA[0] and HUD_HP.fullmatch(t)) for t, x in top):
        # 还留着剧情标题（淡入淡出叠在一起）：说不准是哪一段。图标会读成「oo」「+10」，有日文字才算标题
        if JAPANESE.search(first + title):
            return Story(tab=tab)
        source = row(ROW_HUD)
        return Story(_source_kind(source, family), source, half=True, tab=tab)
    if first:
        if named or not title:
            return Story(tab=tab)
        if _like(first, GOAL):
            return Story("B", tab=tab)
        if _bare(title) in NO_LINE_TITLES:
            return Story(tab=tab, scene=True)
        return Story(*_commu_kind(title), tab=tab)
    # 只有一行：前面的图标会读成一个乱字（单独一框，或和字连着）；还有别的字就不认
    if sum(len(t) > 1 for _, _, t in left) == 1:
        source = next((s for s in (LESSON, OUTING) if single.endswith(s) and len(single) <= len(s) + 1), "")
        return Story(_source_kind(source, family), source, tab=tab)
    return Story(tab=tab)
