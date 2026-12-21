"""助詞「地」「得」的讀音規則（保守版：寧可漏判，不可誤判）。

讀音格式沿用 pypinyin：輕聲寫在後面（ㄉㄜ˙）。兩條規則都只在 pypinyin 目前給的讀音符合預期時才覆蓋。
詞表依一般中文知識整理，**不是從 06、07 測試句挑的**；要擴充直接加。
"""
from typing import List

# ============ 「地」：˙ㄉㄜ ============
# 規則 A：疊字（AA、AABB、ABAB）＋地；後接 圖、球、區、方、震、理、址、位、板、毯、點、帶 時不套用（地方、地球…）
# 規則 B：常見形容詞／副詞（下表）＋地＋常見動詞 → ˙ㄉㄜ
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


# ============ 「得」 ============
# 規則 1：動詞或形容詞＋得＋程度或結果（畫得很漂亮、跑得比我快）→ ˙ㄉㄜ
# 規則 2：動詞＋得＋下／完／動／起／了（可能補語：吃得完、搬得動、放得下）→ ˙ㄉㄜ
# 規則 3：人稱代名詞或「還、就、總、都、也、非」＋得＋動詞（我們得回家、非得你來）→ ㄉㄟˇ
# 固定詞不動：得到、得了、得意、覺得、記得、值得、曉得、懂得、捨得、顯得、免得（pypinyin 本來就給輕聲或另有讀音）
FIXED_DE_WORDS = ("得到", "得了", "得意", "覺得", "記得", "值得", "曉得", "懂得", "捨得", "顯得", "免得")
DE_VERB_CHARS = set("吃喝玩睡跑走跳飛爬坐站躺看聽說講唱讀寫畫做買賣拿放搬提抱推拉扛背帶用穿戴洗擦掃煮燒切剪拍打敲踢丟扔接找"
                    "等住活賺花存借送寄交問答想念學教練考算數跟追趕游划騎開關進出回去來哭笑叫喊罵吵鬧忙病疼餓渴累蓋裝收修拆"
                    "挖種澆摘撿掉擠擋遮藏躲追逃游")
DE_ADJ_CHARS = set("高矮胖瘦快慢大小長短多少好壞美醜新舊冷熱乾亮暗遠近早晚輕重深淺粗細厚薄寬窄強弱笨穩準")
DE_ADJ_WORDS = {w for w in DE_ADV_ADJ if len(w) == 2}
DE_DEGREE_START = set("很好太真比更最極多夠蠻挺不還直滿特非十相那這")      # 程度、比較、結果的開頭
DE_POSSIBLE_NEXT = set("下完動起了")                                         # 可能補語
DE_PRONOUN = set("我你他她它牠妳咱誰")
DE_ADVERB_BEFORE = set("還就總都也非")
DE_TIME_ADV = set("今明昨天晚上早現在馬先再真還就總都也非才又常最")           # 代名詞與「得」之間可以夾的時間／副詞
DE_AFTER_DEI = DE_VERB_CHARS | set("早快趕先再多少把馬立盡好")                # 「得」後面接的動詞或副詞


def _is_fixed_de(page: str, i: int) -> bool:
    return page[max(0, i - 1):i + 1] in FIXED_DE_WORDS or page[i:i + 2] in FIXED_DE_WORDS


def apply_de_complement(page: str, chars_zy: List[str]) -> None:
    n = len(page)
    for i, c in enumerate(page):
        if c != "得" or chars_zy[i] != "ㄉㄜˊ" or i == 0 or i + 1 >= n:
            continue
        # 例外：「得了」在「動詞＋得＋了」時是可能補語，所以固定詞檢查只擋非動詞開頭的情況
        prev, nxt = page[i - 1], page[i + 1]
        prev2 = page[i - 2:i]
        if _is_fixed_de(page, i) and not (nxt == "了" and prev in DE_VERB_CHARS):
            continue
        # 規則 2：可能補語
        if prev in DE_VERB_CHARS and nxt in DE_POSSIBLE_NEXT:
            chars_zy[i] = "ㄉㄜ˙"
            continue
        # 規則 1：程度或結果補語
        if (prev in DE_VERB_CHARS or prev in DE_ADJ_CHARS or prev2 in DE_ADJ_WORDS) and nxt in DE_DEGREE_START:
            chars_zy[i] = "ㄉㄜ˙"
            continue
        # 規則 3：必須（ㄉㄟˇ）
        if prev == "非" or (prev in DE_ADVERB_BEFORE and nxt in DE_AFTER_DEI):
            chars_zy[i] = "ㄉㄟˇ"
            continue
        if nxt in DE_AFTER_DEI:
            j = i - 1
            while j >= 0 and i - j <= 4 and page[j] in DE_TIME_ADV:
                j -= 1
            if j >= 0 and i - j <= 4 and (page[j] in DE_PRONOUN or page[j] == "們" or page[j - 1:j + 1] == "大家"):
                chars_zy[i] = "ㄉㄟˇ"
