"""The second character of a reduplicated kinship term is read in the neutral tone: 媽媽 ㄇㄚ ㄇㄚ˙, 爸爸 ㄅㄚˋ ㄅㄚ˙, 姑姑 ㄍㄨ ㄍㄨ˙.

Fixed word list (better to miss than to misjudge). The MOE concise dictionary was checked for 媽媽 爸爸 哥哥 姊姊 弟弟 妹妹 奶奶 爺爺 伯伯 太太;
the other terms are the same kind of kinship term. Not included: 星星 (the dictionary lists both readings), 看看 / 慢慢 / 天天 (not kinship terms),
寶寶 / 娃娃 (not kinship terms and not checked), and the idiom 婆婆媽媽 (an AABB adjective, both characters keep their tones).
Reading format follows pypinyin: the neutral tone is written after the symbols (ㄇㄚ˙).
"""
from typing import List

KIN_TERMS = ("媽媽", "爸爸", "哥哥", "姐姐", "姊姊", "弟弟", "妹妹", "奶奶", "爺爺", "公公", "婆婆",
             "姑姑", "叔叔", "伯伯", "舅舅", "嬸嬸", "嫂嫂", "太太")
NOT_KIN = ("婆婆媽媽",)


def _neutral(zy: str) -> str:
    return zy if zy.endswith("˙") or zy.startswith("˙") else zy.rstrip("ˊˇˋ") + "˙"


def apply_kin_terms(page: str, chars_zy: List[str]) -> None:
    skip = set()
    for idiom in NOT_KIN:
        start = page.find(idiom)
        while start != -1:
            skip.update(range(start, start + len(idiom)))
            start = page.find(idiom, start + 1)
    for term in KIN_TERMS:
        start = page.find(term)
        while start != -1:
            second = start + 1
            if second not in skip and start not in skip and chars_zy[second]:
                chars_zy[second] = _neutral(chars_zy[second])
            start = page.find(term, start + 1)
