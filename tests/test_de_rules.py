"""Unit tests for the 得, 地, 一 and 不 rules."""
import unittest

from zhuyin.nlp_service import get_pinyin


def reading(text, char, nth=0):
    items = [x for x in get_pinyin([text])[0] if x["char"] == char]
    return items[nth]["zy"]


class TestDe(unittest.TestCase):
    def test_complement_de_is_neutral(self):
        for text in ["他畫得很漂亮。", "妹妹笑得好開心。", "他跑得比我快。", "這個箱子你搬得動嗎？", "你吃得完嗎？"]:
            self.assertEqual(reading(text, "得"), "ㄉㄜ˙", text)

    def test_must_de(self):
        for text in ["我們得趕快回家了。", "明天要考試，我今天得早點睡。", "這件事非得你來做不可。"]:
            self.assertEqual(reading(text, "得"), "ㄉㄟˇ", text)

    def test_fixed_words_are_untouched(self):
        self.assertEqual(reading("她得到老師的稱讚。", "得"), "ㄉㄜˊ")
        self.assertEqual(reading("他得了重感冒。", "得"), "ㄉㄜˊ")
        self.assertEqual(reading("這本書值得一看。", "得"), "ㄉㄜ˙")

    def test_adverbial_di(self):
        self.assertEqual(reading("他得意地笑了。", "地"), "ㄉㄜ˙")
        self.assertEqual(reading("她安靜地坐著。", "地"), "ㄉㄜ˙")

    def test_real_di_is_untouched(self):
        for text in ["書掉在地上。", "這塊土地很肥沃。", "地球繞著太陽轉。", "這個地方很漂亮。"]:
            self.assertEqual(reading(text, "地"), "ㄉㄧˋ", text)


class TestTaiwanCha(unittest.TestCase):
    def test_cha_for_difference(self):
        for text in ["差很多。", "差太多了。", "差一點跌倒。", "差不多了。"]:
            self.assertEqual(reading(text, "差"), "ㄔㄚ", text)


class TestTaiwanWords(unittest.TestCase):
    def test_confirmed_taiwan_readings(self):
        self.assertEqual(reading("心裡很著急。", "著"), "ㄓㄠ")
        self.assertEqual(reading("他的頭髮很黑。", "髮"), "ㄈㄚˇ")
        self.assertEqual(reading("這個娃娃的模樣好可愛。", "模"), "ㄇㄛˊ")

    def test_bang_wan_and_xi(self):
        self.assertEqual(reading("傍晚了。", "傍"), "ㄅㄤ")
        self.assertEqual(reading("依傍著山。", "傍"), "ㄅㄤˋ")          # other uses of 傍 are unaffected
        for text in ["夕陽很美。", "除夕到了。", "七夕。"]:
            self.assertEqual(reading(text, "夕"), "ㄒㄧˋ", text)


if __name__ == "__main__":
    unittest.main()
