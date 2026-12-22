"""不 and 一: tone sandhi. A不A is not a special case (changed 2026-12-22)."""
import unittest

from zhuyin.nlp_service import get_pinyin


def reading_of(text, target, nth=0):
    idx = [i for i, ch in enumerate(text) if ch == target][nth]
    return get_pinyin([text])[0][idx]["zy"]


class BuTest(unittest.TestCase):
    def test_a_bu_a_follows_the_normal_rule(self):
        expected = {"好不好": "ㄅㄨˋ", "行不行": "ㄅㄨˋ", "能不能": "ㄅㄨˋ", "去不去": "ㄅㄨˊ",
                    "是不是": "ㄅㄨˊ", "對不對": "ㄅㄨˊ", "要不要": "ㄅㄨˊ", "看不看": "ㄅㄨˊ", "吃不吃": "ㄅㄨˋ"}
        for text, zy in expected.items():
            self.assertEqual(reading_of(text, "不"), zy, text)

    def test_other_bu(self):
        self.assertEqual(reading_of("不要", "不"), "ㄅㄨˊ")
        self.assertEqual(reading_of("不好", "不"), "ㄅㄨˋ")
        self.assertEqual(reading_of("不對", "不"), "ㄅㄨˊ")

    def test_cha_bu_duo_is_still_neutral(self):
        self.assertEqual(reading_of("差不多", "不"), "ㄅㄨ˙")


class YiTest(unittest.TestCase):
    def test_yi(self):
        self.assertEqual(reading_of("一個人", "一"), "ㄧˊ")
        self.assertEqual(reading_of("一起", "一"), "ㄧˋ")
        self.assertEqual(reading_of("第一", "一"), "ㄧ")
        self.assertEqual(reading_of("看一看", "一"), "ㄧ˙")


if __name__ == "__main__":
    unittest.main()
