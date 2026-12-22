"""Measure word 個 (neutral tone) and the 隻 reading."""
import unittest

from zhuyin.nlp_service import get_pinyin


def readings(text):
    return [x["zy"] for x in get_pinyin([text])[0]]


def reading_of(text, target, nth=0):
    idx = [i for i, ch in enumerate(text) if ch == target][nth]
    return readings(text)[idx]


class MeasureGeTest(unittest.TestCase):
    def test_neutral_after_numerals_and_determiners(self):
        for text in ("一個人", "兩個蘋果", "三個朋友", "十個學生", "幾個朋友", "半個月", "每個孩子", "整個下午",
                     "這個很好", "那個人", "哪個比較好", "3個蘋果", "好幾個"):
            self.assertEqual(reading_of(text, "個"), "ㄍㄜ˙", text)

    def test_other_uses_keep_the_falling_tone(self):
        for text, target in (("個別差異", "個"), ("個性很好", "個"), ("高個子", "個"), ("各個學校", "個"),
                             ("個個都好", "個"), ("他是個好學生", "個")):
            self.assertEqual(reading_of(text, target), "ㄍㄜˋ", text)

    def test_other_measure_words_keep_their_tones(self):
        self.assertEqual(reading_of("一張紙", "張"), "ㄓㄤ")
        self.assertEqual(reading_of("一本書", "本"), "ㄅㄣˇ")
        self.assertEqual(reading_of("五位老師", "位"), "ㄨㄟˋ")

    def test_yi_still_changes_tone_before_neutral_ge(self):
        self.assertEqual(reading_of("一個人", "一"), "ㄧˊ")
        self.assertEqual(reading_of("一個一個", "一", 1), "ㄧˊ")
        self.assertEqual(reading_of("第一個", "一"), "ㄧ")


class ZhiTest(unittest.TestCase):
    def test_measure_word_zhi_is_first_tone(self):
        for text in ("三隻小豬", "一隻小熊", "兩隻鳥", "這隻狗"):
            self.assertEqual(reading_of(text, "隻"), "ㄓ", text)

    def test_the_other_zhi_is_not_touched(self):
        self.assertEqual(reading_of("只有你", "只"), "ㄓˇ")
        self.assertEqual(reading_of("只好回家", "只"), "ㄓˇ")


if __name__ == "__main__":
    unittest.main()
