"""Small context rules for 還, 長 and 了 (conservative: better to miss than to misjudge).

Reading format follows pypinyin (ㄏㄨㄢˊ, ㄔㄤˊ, ㄌㄧㄠˇ).
"""
from typing import List

from zhuyin.de_rules import DE_ADJ_CHARS, DE_VERB_CHARS

CLAUSE_END = set("，。、；：？！」』）…—\n ")


def _at_clause_end(page: str, j: int) -> bool:
    return j >= len(page) or page[j] in CLAUSE_END


def apply_huan(page: str, chars_zy: List[str]) -> None:
    """還 meaning "to return" is ㄏㄨㄢˊ. As an adverb (還是, 還有, 他還在) it is ㄏㄞˊ and always has a predicate after it, so a 還 that
    ends a clause (記得還, 要還) or is followed by the particle 了 and then the end of the clause (借的書還了) can only be the verb.
    Followed by 給 書 錢 債 原 ... pypinyin already gets it right."""
    for i, c in enumerate(page):
        if c != "還" or chars_zy[i] != "ㄏㄞˊ":
            continue
        if _at_clause_end(page, i + 1) or (page[i + 1] == "了" and _at_clause_end(page, i + 2)):
            chars_zy[i] = "ㄏㄨㄢˊ"


# after these a "長" is the adjective "long"; excluded when 長 is followed by a growth word (好好長大, 很長大 is not meant)
BEFORE_LONG = set("很好太真最更特較")                 # (較: 比較長, 較長的那條)
GROWTH_NEXT = set("大高出成胖壯得起滿進")


def apply_chang(page: str, chars_zy: List[str]) -> None:
    """長 meaning "long" is ㄔㄤˊ: 很長, 好長, 太長, 太長了, 又長又寬. pypinyin reads these ㄓㄤˇ.
    Growth and rank stay ㄓㄤˇ (長大, 長高, 長出來, 又長了一歲, 校長, 班長)."""
    for i, c in enumerate(page):
        if c != "長" or chars_zy[i] != "ㄓㄤˇ" or i == 0:
            continue
        prev, nxt = page[i - 1], page[i + 1] if i + 1 < len(page) else ""
        if prev in BEFORE_LONG and nxt not in GROWTH_NEXT:
            chars_zy[i] = "ㄔㄤˊ"
        elif prev == "又" and nxt == "又":
            chars_zy[i] = "ㄔㄤˊ"
        elif prev == "多" and (nxt == "" or nxt in "？?，。！的呢"):   # 有多長？ 多長的繩子 (多長了一歲 stays)
            chars_zy[i] = "ㄔㄤˊ"


def apply_le_liao(page: str, chars_zy: List[str]) -> None:
    """了 in a potential complement "V不了" (吃不了, 走不了) is ㄌㄧㄠˇ. ("V得了" is handled together with 得 in de_rules.)"""
    for i, c in enumerate(page):
        if c == "了" and i >= 2 and page[i - 1] == "不" and chars_zy[i] == "ㄌㄜ˙" \
                and (page[i - 2] in DE_VERB_CHARS or page[i - 2] in DE_ADJ_CHARS):
            chars_zy[i] = "ㄌㄧㄠˇ"


# ---- 種 as a verb (to plant) is ㄓㄨㄥˋ; as a noun / measure word (種類, 一種, 這種, 各種, 種子) it is ㄓㄨㄥˇ ----
ZHONG_OBJECTS = ("樹", "花", "菜", "田", "地", "稻", "瓜", "豆", "草", "果", "玉米", "蔬", "麥", "藥", "菇", "芽", "苗", "秧", "蓮", "竹", "蔥", "薑", "蒜", "番茄", "馬鈴薯", "水果", "作物")
ZHONG_AFTER = set("著了過下在出起滿進")
# 種 right after these is the verb "to plant" (可以種, 自己種的, 一起種); not when 子 類 族 樣 follows (要種子 is the noun "seeds")
ZHONG_VERB_BEFORE = ("可以", "會", "要", "想", "能", "自己", "一起", "親手", "去", "來", "再", "愛", "喜歡", "打算", "準備", "開始", "幫忙")
ZHONG_NOT_VERB_NEXT = set("子類族樣")
ZHONG_NOUN_BEFORE = set("這那哪各每某多幾同異別一二兩三四五六七八九十百千萬")      # 這種, 各種, 一種, 多種 ... are the noun / measure word


def apply_zhong_verb(page: str, chars_zy: List[str]) -> None:
    """種 followed by 著 了 過 下 在 出 起 滿 進 or by something planted (樹 花 菜 田 ...) is the verb ㄓㄨㄥˋ; so is 播種,
    and so is 種 right after 可以 會 要 想 能 自己 一起 ... (可以種更多, 自己種的菜) unless 子 類 族 樣 follows.
    Skipped after a determiner or numeral (這種花, 各種顏色, 一種), where 種 is the noun."""
    for i, c in enumerate(page):
        if c != "種" or chars_zy[i] != "ㄓㄨㄥˇ":
            continue
        prev = page[i - 1] if i else ""
        if prev in ZHONG_NOUN_BEFORE:
            continue
        nxt, rest = page[i + 1:i + 2], page[i + 1:]
        after_modal = page[:i].endswith(ZHONG_VERB_BEFORE) and nxt not in ZHONG_NOT_VERB_NEXT
        if nxt in ZHONG_AFTER or rest.startswith(ZHONG_OBJECTS) or (prev == "播" and nxt != "子") or after_modal:
            chars_zy[i] = "ㄓㄨㄥˋ"


def fix_zhong_noun(page: str, chars_zy: List[str]) -> None:
    """The opposite mistake: pypinyin reads 種 as ㄓㄨㄥˋ after a numeral or determiner when a plant word follows (兩種花, 三種花, 幾種花, 每種花),
    but there it is the measure word "kind": ㄓㄨㄥˇ. ("多" is left out: 多種花 can mean either.)"""
    for i, c in enumerate(page):
        if c == "種" and i > 0 and chars_zy[i] == "ㄓㄨㄥˋ" and page[i - 1] in ZHONG_NOUN_BEFORE and page[i - 1] != "多" \
                and page[i + 1:i + 2] not in ZHONG_AFTER:
            chars_zy[i] = "ㄓㄨㄥˇ"


# ---- 調 meaning to adjust is ㄊㄧㄠˊ (調整, 調節, 調味); to transfer / the tune of is ㄉㄧㄠˋ (調動, 調查, 音調) ----
TIAO_ADJUST_NEXT = "高低大小快慢亮暗"
TIAO_ADJUST_AFTER_DE = "高低大小快慢亮暗好準對輕重細"


def apply_tiao_adjust(page: str, chars_zy: List[str]) -> None:
    """調 followed by 高 低 大 小 快 慢 亮 暗, or by 得 + one of these (調得低), is "to adjust": ㄊㄧㄠˊ."""
    for i, c in enumerate(page):
        if c != "調" or chars_zy[i] != "ㄉㄧㄠˋ":
            continue
        rest = page[i + 1:i + 3]
        if rest[:1] in TIAO_ADJUST_NEXT and rest[:1] != "" or (rest[:1] == "得" and rest[1:2] in TIAO_ADJUST_AFTER_DE and rest[1:2] != ""):
            chars_zy[i] = "ㄊㄧㄠˊ"


# ---- 倒: "to fall over" is ㄉㄠˇ (跌倒, 吹倒, 倒在地上, 大樹倒了); "to pour, upside down, backwards" is ㄉㄠˋ (倒水, 倒立, 倒退) ----
# a verb that knocks something over, with 倒 as its result (吹倒, 推倒, 撞倒, 昏倒, 病倒, 難不倒); author's request 2026-12-25
DAO_FALL_VERBS = set("吹推撞絆跌摔昏累病滑颳刮打嚇踢碰撲壓砍拉弄震醉餓凍難擊扳")
DAO_FALL_NEXT = set("地塌")                     # 倒地, 倒塌
DAO_POUR_MARKS = set("把將")                    # 把水倒在杯子裡, 把牛奶倒了: pouring
DAO_CONTAINERS = set("杯碗盆鍋桶瓶壺盤缸槽")      # 倒在碗裡, 倒在鍋中: pouring into something
DAO_POUR_NEXT = set("在進入掉")                 # 把水倒在地上, 倒進, 倒入, 倒掉


def _clause_start(page: str, i: int) -> int:
    j = i
    while j > 0 and page[j - 1] not in CLAUSE_END:
        j -= 1
    return j


def apply_dao_fall(page: str, chars_zy: List[str]) -> None:
    """倒 that pypinyin read ㄉㄠˋ becomes ㄉㄠˇ (to fall over) after a knocking-over verb, directly or with 不/得 between
    (吹倒, 推倒, 難不倒, 推得倒), before 地 or 塌, and in 倒在 / 倒了 at the end of a clause when nothing says something is being
    poured: no 把/將 earlier in the clause, no cup, bowl or pot after 倒在 (他倒在沙發上, 大樹倒了; 把水倒在杯子裡, 倒在碗裡,
    他把水倒了 stay ㄉㄠˋ). 倒水, 倒茶, 倒立, 倒退, 倒數, 倒影, 倒過來, 倒進 stay ㄉㄠˋ. The other way round, a 倒 read ㄉㄠˇ becomes ㄉㄠˋ when 把/將 earlier in the clause and 在 進 入 掉
    after it say something is poured (把杯子裡的水倒在地上), unless a knocking-over verb comes first (把他推倒在地)."""
    for i, c in enumerate(page):
        if c != "倒" or chars_zy[i] not in ("ㄉㄠˋ", "ㄉㄠˇ"):
            continue
        prev = page[i - 1] if i >= 1 else ""
        prev2 = page[i - 2] if i >= 2 else ""
        nxt = page[i + 1] if i + 1 < len(page) else ""
        end = i + 1
        while end < len(page) and page[end] not in CLAUSE_END:
            end += 1
        pouring = any(ch in DAO_POUR_MARKS for ch in page[_clause_start(page, i):i]) or \
            (nxt == "在" and any(ch in DAO_CONTAINERS for ch in page[i + 1:end]))
        knocked = prev in DAO_FALL_VERBS or (prev in "不得" and prev2 in DAO_FALL_VERBS)
        if chars_zy[i] == "ㄉㄠˇ":
            # the other way round: pouring something somewhere (把水倒在地上, 把垃圾倒進去, 將湯倒入碗中) is ㄉㄠˋ
            if pouring and not knocked and nxt in DAO_POUR_NEXT:
                chars_zy[i] = "ㄉㄠˋ"
            continue
        if knocked:
            chars_zy[i] = "ㄉㄠˇ"
        elif nxt in DAO_FALL_NEXT:
            chars_zy[i] = "ㄉㄠˇ"
        elif not pouring and (nxt == "在" or (nxt == "了" and _at_clause_end(page, i + 2))):
            chars_zy[i] = "ㄉㄠˇ"


# ---- 覺 of sleep (睡個好覺, 睡懶覺) is ㄐㄧㄠˋ; 教 "to teach" before the people taught (教我, 教大家) is ㄐㄧㄠ ----
# (review list 2026-12-28, approved by the author; MOE: 覺 ㄐㄧㄠˋ "a sleep", 教 ㄐㄧㄠ "to teach, to make someone")
JUE_SLEEP_BEFORE = set("好懶")
JIAO_PEOPLE = ("我", "你", "妳", "他", "她", "牠", "大家", "小朋友", "學生", "同學", "孩子", "小孩", "書")


def apply_jue_sleep(page: str, chars_zy: List[str]) -> None:
    for i, c in enumerate(page):
        if c == "覺" and i > 0 and page[i - 1] in JUE_SLEEP_BEFORE and chars_zy[i] == "ㄐㄩㄝˊ" \
                and page[i + 1:i + 2] != "得":
            chars_zy[i] = "ㄐㄧㄠˋ"


def apply_jiao_teach(page: str, chars_zy: List[str]) -> None:
    for i, c in enumerate(page):
        if c == "教" and chars_zy[i] == "ㄐㄧㄠˋ" and page[i + 1:].startswith(JIAO_PEOPLE):
            chars_zy[i] = "ㄐㄧㄠ"
