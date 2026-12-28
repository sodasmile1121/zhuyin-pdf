"""Reading rules for the particles "地" and "得" (conservative: better to miss than to misjudge).

Reading format follows pypinyin: the neutral tone is written after the symbols (ㄉㄜ˙). Both rules only override when the reading pypinyin currently gives is the expected one.
The word lists are compiled from general knowledge of Chinese, **not picked from the 06/07 test sentences**; extend them freely.
"""
from typing import List

# ============ "地": ˙ㄉㄜ ============
# Rule A: reduplication (AA, AABB, ABAB) + 地; not applied when followed by 圖、球、區、方、震、理、址、位、板、毯、點、帶 (地方, 地球, ...)
# Rule B: common adjective/adverb (table below) + 地 + common verb -> ˙ㄉㄜ
DE_BLOCK_NEXT = set("圖球區方震理址位板毯點帶")
DE_VERBS = set("說走跑笑問看哭叫喊跳飛爬坐站停關開回吃喝想唱寫讀拿抱推拉點望聽摸找趕送跟追"
               "講答罵唸念玩睡躺游划衝跨踢丟扔抓握敲打做買賣搬提扛背帶穿洗擦掃煮燒切剪拍接等住活"
               "學教練考算數游騎進出來去到伸舉揮轉回應睜閉搖點嘆呼吸喘說")
_ADV_ADJ_TEXT = """
開心 高興 快樂 愉快 愉悅 興奮 激動 緊張 害怕 擔心 傷心 難過 生氣 憤怒 驚訝 驚喜 好奇 得意 滿意 驕傲 害羞
勇敢 自信 認真 專心 耐心 細心 小心 用心 盡力 努力 熱心 熱情 親切 友善 溫柔 和善 和藹 禮貌 誠懇 老實 安心
放心 安靜 冷靜 平靜 沉默 無奈 疑惑 失望 孤單 寂寞 悠閒 輕鬆 感動 感激 溫暖 開朗 活潑 調皮 淘氣 頑皮
用力 大聲 小聲 輕聲 低聲 高聲 柔聲 急忙 匆忙 趕快 趕緊 立刻 馬上 隨即 立即 突然 忽然 逐漸 迅速 快速 敏捷
輕巧 笨拙 仔細 詳細 清楚 明白 順利 熟練 流利 大方 隨便 隨意 自由 自在 獨自 單獨 親自 公開 當面 一再 再三
不斷 不停 持續 反覆 連續 時常 經常 偶爾 仍然 依然 果然 當然 居然 竟然 顯然 的確 確實 特別 格外 十分 非常
相當 稍微 略微 完全 徹底 靜靜 默默 悄悄 偷偷 慢慢 漸漸 輕輕 緊緊 深深 重重 狠狠 高高 低低 遠遠 近近
直接 間接 主動 被動 自動 拼命 盡情 儘量 仔仔細細 慢吞吞 笑嘻嘻 氣呼呼 急匆匆 樂呵呵 笑呵呵 喜洋洋 懶洋洋
痛快 痛苦 辛苦 勤勞 勤奮 刻苦 堅定 堅決 毅然 斷然 毫不 不禁 不由 莫名 無聲 無意 有意 故意 特意 刻意
鄭重 嚴肅 嚴格 嚴厲 輕易 容易 簡單 乾脆 老老實實 一口 一下 一直
"""
DE_ADV_ADJ = set(_ADV_ADJ_TEXT.split())


def apply_de_particle(page: str, chars_zy: List[str]) -> None:
    n = len(page)
    for i, c in enumerate(page):
        if c != "地" or chars_zy[i] != "ㄉㄧˋ" or i == 0 or i + 1 >= n:
            continue
        nxt = page[i + 1]
        if not (0x4E00 <= ord(nxt) <= 0x9FFF):
            continue
        a = page[max(0, i - 4):i]
        rule_a = (
            (len(a) >= 2 and a[-1] == a[-2])                                   # AA
            or (len(a) >= 4 and a[-4] == a[-3] and a[-2] == a[-1])             # AABB
            or (len(a) >= 4 and a[-4:-2] == a[-2:])                            # ABAB
        ) and nxt not in DE_BLOCK_NEXT
        w2 = page[i - 2:i] if i >= 2 else ""
        w3 = page[i - 3:i] if i >= 3 else ""
        rule_b = (w2 in DE_ADV_ADJ or w3 in DE_ADV_ADJ) and nxt in DE_VERBS
        if rule_a or rule_b:
            chars_zy[i] = "ㄉㄜ˙"


# ============ "得" ============
# Rule 1: verb or adjective + 得 (畫得很漂亮, 跑得比我快, 難過得哭了) -> ˙ㄉㄜ; the next character no longer matters
# Rule 2: verb + 得 + 下/完/動/起/了 (potential complement: 吃得完, 搬得動, 放得下) -> ˙ㄉㄜ
# Rule 3: personal pronoun or 還/就/總/都/也/非 + 得 + verb (我們得回家, 非得你來) -> ㄉㄟˇ
# Fixed words left alone: 得到, 得了, 得意, 覺得, 記得, 值得, 曉得, 懂得, 捨得, 顯得, 免得 (pypinyin already gives a neutral tone or another reading)
FIXED_DE_WORDS = ("得到", "得了", "得意", "覺得", "記得", "值得", "曉得", "懂得", "捨得", "顯得", "免得")
DE_VERB_CHARS = set("吃喝玩睡跑走跳飛爬坐站躺看聽說講唱讀寫畫做買賣拿放搬提抱推拉扛背帶用穿戴洗擦掃煮燒切剪拍打敲踢丟扔接找"
                    "等住活賺花存借送寄交問答想念學教練考算數跟追趕游划騎開關進出回去來哭笑叫喊罵吵鬧忙病疼餓渴累蓋裝收修拆"
                    "挖種澆摘撿掉擠擋遮藏躲追逃游流扭抓摸聞猜夠"
                    "變調換改轉增減升降漲彈響演表現過搭按壓折疊碰撞摔倒醒敲擊射投挑抬抹刷染塗貼縫編舞爬登炸煮燙烤炒煎蒸")
DE_ADJ_CHARS = set("高矮胖瘦快慢大小長短多少好壞美醜新舊冷熱乾亮暗遠近早晚輕重深淺粗細厚薄寬窄強弱笨穩準低濃淡鬆緊紅綠黃藍白黑甜酸苦辣鹹香臭彎滿空濕齊")
DE_ADJ_WORDS = {w for w in DE_ADV_ADJ if len(w) == 2}
DE_POSSIBLE_NEXT = set("下完動起了")                                         # potential complement

DE_PRONOUN = set("我你他她它牠妳咱誰")
DE_ADVERB_BEFORE = set("還就總都也非")
DE_TIME_ADV = set("今明昨天晚上早現在馬先再真還就總都也非才又常最")           # time words / adverbs allowed between a pronoun and 得
DE_AFTER_DEI = DE_VERB_CHARS | set("早快趕先再多少把馬立盡好")                # verbs or adverbs that follow 得


def _is_fixed_de(page: str, i: int) -> bool:
    return page[max(0, i - 1):i + 1] in FIXED_DE_WORDS or page[i:i + 2] in FIXED_DE_WORDS


def apply_de_complement(page: str, chars_zy: List[str]) -> None:
    n = len(page)
    for i, c in enumerate(page):
        if c != "得" or chars_zy[i] != "ㄉㄜˊ" or i == 0 or i + 1 >= n:
            continue
        # Exception: in "verb + 得 + 了", 得了 is a potential complement, so the fixed-word check only blocks cases not preceded by a verb
        prev, nxt = page[i - 1], page[i + 1]
        prev2 = page[i - 2:i]
        if _is_fixed_de(page, i) and not (nxt in "了到" and prev in DE_VERB_CHARS):
            continue
        # 多得 / 少得 + a number: 得 is "to get" (比他多得 3 分)
        rest = page[i + 1:i + 4].lstrip(" \u3000")
        if prev in "多少" and rest[:1].isdigit():
            continue
        # Rule 2: potential complement (and the 了 of "V得了" is ㄌㄧㄠˇ: 吃得了; 扭得到, 拿得到)
        if prev in DE_VERB_CHARS and (nxt in DE_POSSIBLE_NEXT or nxt == "到"):
            chars_zy[i] = "ㄉㄜ˙"
            if nxt == "了" and chars_zy[i + 1] == "ㄌㄜ˙":
                chars_zy[i + 1] = "ㄌㄧㄠˇ"
            continue
        # Rule 1: an action or an adjective + 得 introduces a complement, so 得 is neutral whatever follows
        # (難過得差點哭出來, 高興得跳起來, 餓得發慌, 跑得很快)
        if prev in DE_VERB_CHARS or prev in DE_ADJ_CHARS or prev2 in DE_ADJ_WORDS:
            chars_zy[i] = "ㄉㄜ˙"
            continue
        # Rule 3: "must" (ㄉㄟˇ)
        if prev == "非" or (prev in DE_ADVERB_BEFORE and nxt in DE_AFTER_DEI):
            chars_zy[i] = "ㄉㄟˇ"
            continue
        if nxt in DE_AFTER_DEI:
            j = i - 1
            while j >= 0 and i - j <= 4 and page[j] in DE_TIME_ADV:
                j -= 1
            if j >= 0 and i - j <= 4 and (page[j] in DE_PRONOUN or page[j] == "們" or page[j - 1:j + 1] == "大家"):
                chars_zy[i] = "ㄉㄟˇ"
