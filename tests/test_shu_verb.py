"""Verb 數 (to count) is ㄕㄨˇ; noun 數 (a number) stays ㄕㄨˋ."""
import unittest

from zhuyin.nlp_service import get_pinyin


def shu(text):
    """readings of every 數 in the text"""
    return [x["zy"] for x in get_pinyin([text])[0] if x["char"] == "數"]


class VerbShuTest(unittest.TestCase):
    def test_verb_uses_are_third_tone(self):
        cases = {
            "他數了這個數": ["ㄕㄨˇ", "ㄕㄨˋ"],        # the verb, then the noun
            "數了這個數": ["ㄕㄨˇ", "ㄕㄨˋ"],
            "數一數": ["ㄕㄨˇ", "ㄕㄨˇ"],
            "數了數": ["ㄕㄨˇ", "ㄕㄨˇ"],
            "請數一下": ["ㄕㄨˇ"],
            "我會數到一百": ["ㄕㄨˇ"],
            "從一數到一百": ["ㄕㄨˇ"],
            "他數錢": ["ㄕㄨˇ"],
            "數了三遍": ["ㄕㄨˇ"],
            "數也數不清": ["ㄕㄨˇ", "ㄕㄨˇ"],
            "數不完": ["ㄕㄨˇ"],
            "再數起": ["ㄕㄨˇ"],
            "數過": ["ㄕㄨˇ"],
        }
        for text, expected in cases.items():
            self.assertEqual(shu(text), expected, text)

    def test_noun_uses_stay_fourth_tone(self):
        for text in ("數學很難", "數量很多", "數字", "數據", "這個數很大", "數十年", "人數", "人數不足", "人數到了",
                     "次數了", "總數了", "多數也", "點數", "少數人", "個數"):
            self.assertTrue(all(z == "ㄕㄨˋ" for z in shu(text)), text)

    def test_dev_set_entries_are_unchanged(self):
        self.assertEqual(shu("妹妹在數數"), ["ㄕㄨˇ", "ㄕㄨˋ"])           # key of 06: the second 數 is ㄕㄨˋ
        self.assertEqual(shu("數數看"), ["ㄕㄨˇ", "ㄕㄨˋ"])

    def test_the_idiom_is_third_tone_for_both(self):
        self.assertEqual(shu("數一數二"), ["ㄕㄨˇ", "ㄕㄨˇ"])


if __name__ == "__main__":
    unittest.main()
