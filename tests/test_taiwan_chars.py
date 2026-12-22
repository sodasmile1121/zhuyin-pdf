"""Characters that OpenCC turns into a simplified character with a different reading.
Expected readings are from the MOE concise dictionary (checked 2026-12-22)."""
import unittest

from zhuyin.nlp_service import get_pinyin


def reading_of(text, target, nth=0):
    idx = [i for i, ch in enumerate(text) if ch == target][nth]
    return get_pinyin([text])[0][idx]["zy"]


class SingleReadingCharsTest(unittest.TestCase):
    def check(self, char, zy, *words):
        for w in words:
            self.assertEqual(reading_of(w, char), zy, f"{char} in {w}")

    def test_ji_first_tone(self):
        self.check("績", "ㄐㄧ", "成績", "成績單", "績優", "功績", "業績")
        self.check("跡", "ㄐㄧ", "痕跡", "足跡", "跡象", "遺跡")
        self.check("蹟", "ㄐㄧ", "古蹟", "奇蹟", "蹟")

    def test_other_single_reading_chars(self):
        self.check("馴", "ㄒㄩㄣˊ", "馴", "馴服", "馴鹿", "馴養")
        self.check("槓", "ㄍㄤˋ", "槓", "槓桿", "抬槓", "單槓")
        self.check("桿", "ㄍㄢˇ", "旗桿", "竹桿", "桿子", "釣魚桿", "筆桿", "電線桿")
        self.check("髒", "ㄗㄤ", "髒", "好髒", "髒亂", "骯髒", "弄髒了")
        self.check("籲", "ㄩˋ", "籲", "呼籲", "籲請")
        self.check("餾", "ㄌㄧㄡˋ", "蒸餾")
        self.check("紮", "ㄓㄚˊ", "紮營")
        self.check("僕", "ㄆㄨˊ", "僕", "僕人")


class QianGanTest(unittest.TestCase):
    def test_gan_for_dry(self):
        for w in ("衣服乾了", "曬乾", "擦乾", "乾媽", "乾淨", "乾燥", "乾脆", "乾杯", "餅乾", "乾貨"):
            self.assertEqual(reading_of(w, "乾"), "ㄍㄢ", w)

    def test_qian_is_kept(self):
        for w in ("乾坤", "乾隆皇帝"):
            self.assertEqual(reading_of(w, "乾"), "ㄑㄧㄢˊ", w)


class OnlyWhenRuleTest(unittest.TestCase):
    def test_rule_with_only_when_leaves_other_readings_alone(self):
        from zhuyin.nlp_service import apply_taiwan_readings
        zy = ["ㄑㄧㄢˊ", "ㄎㄨㄣ"]
        apply_taiwan_readings("乾坤", zy)
        self.assertEqual(zy, ["ㄑㄧㄢˊ", "ㄎㄨㄣ"])
        zy = ["ㄍㄢˋ"]
        apply_taiwan_readings("乾", zy)
        self.assertEqual(zy, ["ㄍㄢ"])


if __name__ == "__main__":
    unittest.main()
