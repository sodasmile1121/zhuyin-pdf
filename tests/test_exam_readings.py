"""Readings fixed after comparing a set of maths exam papers with their zhuyin editions (2026-12-28): characters the MOE
審訂表 reads one way only, words in -子 and 卷, 長 after 較 / 多, 個 after a blank or a spaced digit, 得 before 到 / a number."""
import unittest

from zhuyin.nlp_service import get_pinyin


def readings(text):
    return [x["zy"] for x in get_pinyin([text])[0] if x["zy"]]


class ExamReadingsTest(unittest.TestCase):
    def test_single_reading_characters_take_the_taiwan_reading(self):
        self.assertEqual(readings("誰"), ["ㄕㄟˊ"])
        self.assertEqual(readings("步驟"), ["ㄅㄨˋ", "ㄗㄡˋ"])
        self.assertEqual(readings("作息"), ["ㄗㄨㄛˋ", "ㄒㄧˊ"])
        self.assertEqual(readings("綜合"), ["ㄗㄨㄥˋ", "ㄏㄜˊ"])
        self.assertEqual(readings("罐頭"), ["ㄍㄨㄢˋ", "ㄊㄡ˙"])        # a neutral tone stays

    def test_words(self):
        self.assertEqual(readings("期末考"), ["ㄑㄧˊ", "ㄇㄛˋ", "ㄎㄠˇ"])
        self.assertEqual(readings("性質")[1], "ㄓˊ")
        self.assertEqual(readings("人質")[1], "ㄓˋ")
        self.assertEqual(readings("辨識")[1], "ㄕˋ")
        self.assertEqual(readings("長針")[0], "ㄔㄤˊ")
        self.assertEqual(readings("考卷")[1], "ㄐㄩㄢˋ")
        self.assertEqual(readings("海苔卷")[2], "ㄐㄩㄢˇ")
        self.assertEqual(readings("電子")[1], "ㄗˇ")
        self.assertEqual(readings("還差幾元")[1], "ㄔㄚ")
        self.assertEqual(readings("似的")[0], "ㄕˋ")
        self.assertEqual(readings("垃圾"), ["ㄌㄜˋ", "ㄙㄜˋ"])

    def test_long(self):
        self.assertEqual(readings("比較長")[2], "ㄔㄤˊ")
        self.assertEqual(readings("有多長？")[2], "ㄔㄤˊ")
        self.assertEqual(readings("又多長了一歲")[2], "ㄓㄤˇ")

    def test_measure_ge_after_a_blank_or_a_spaced_digit(self):
        self.assertEqual(readings("有 (   ) 個")[-1], "ㄍㄜ˙")
        self.assertEqual(readings("有＿＿個")[-1], "ㄍㄜ˙")
        self.assertEqual(readings("有 3 個蘋果")[1], "ㄍㄜ˙")
        self.assertEqual(readings("個性")[0], "ㄍㄜˋ")

    def test_de(self):
        self.assertEqual(readings("才扭得到")[2], "ㄉㄜ˙")
        self.assertEqual(readings("他得到第一名")[1], "ㄉㄜˊ")
        self.assertEqual(readings("我比他多得 3 分")[4], "ㄉㄜˊ")


if __name__ == "__main__":
    unittest.main()


class ReviewListReadingsTest(unittest.TestCase):
    """Two sentences from a review of the site (2026-12-28): kept here so a later dictionary change can't break them."""

    def test_jue_of_sleep(self):
        self.assertEqual(readings("睡了一個好覺")[-1], "ㄐㄧㄠˋ")
        self.assertEqual(readings("睡懶覺")[-1], "ㄐㄧㄠˋ")
        self.assertEqual(readings("覺得")[0], "ㄐㄩㄝˊ")

    def test_jiao_teach(self):
        self.assertEqual(readings("老師教我寫字")[2], "ㄐㄧㄠ")
        self.assertEqual(readings("教書")[0], "ㄐㄧㄠ")
        self.assertEqual(readings("教育")[0], "ㄐㄧㄠˋ")
        self.assertEqual(readings("教室")[0], "ㄐㄧㄠˋ")
