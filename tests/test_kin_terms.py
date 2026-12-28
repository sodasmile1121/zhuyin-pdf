"""Reduplicated kinship terms: the second character is neutral."""
import unittest

from zhuyin.nlp_service import get_pinyin


def readings(text):
    return [x["zy"] for x in get_pinyin([text])[0] if x["zy"]]


class KinTermsTest(unittest.TestCase):
    def test_second_character_is_neutral(self):
        expected = {
            "媽媽": ["ㄇㄚ", "ㄇㄚ˙"], "爸爸": ["ㄅㄚˋ", "ㄅㄚ˙"], "哥哥": ["ㄍㄜ", "ㄍㄜ˙"], "姐姐": ["ㄐㄧㄝˇ", "ㄐㄧㄝ˙"],
            "姊姊": ["ㄐㄧㄝˇ", "ㄐㄧㄝ˙"], "弟弟": ["ㄉㄧˋ", "ㄉㄧ˙"], "妹妹": ["ㄇㄟˋ", "ㄇㄟ˙"], "奶奶": ["ㄋㄞˇ", "ㄋㄞ˙"],
            "爺爺": ["ㄧㄝˊ", "ㄧㄝ˙"], "公公": ["ㄍㄨㄥ", "ㄍㄨㄥ˙"], "婆婆": ["ㄆㄛˊ", "ㄆㄛ˙"], "姑姑": ["ㄍㄨ", "ㄍㄨ˙"],
            "叔叔": ["ㄕㄨˊ", "ㄕㄨ˙"], "伯伯": ["ㄅㄛˊ", "ㄅㄛ˙"], "舅舅": ["ㄐㄧㄡˋ", "ㄐㄧㄡ˙"], "嬸嬸": ["ㄕㄣˇ", "ㄕㄣ˙"],
            "嫂嫂": ["ㄙㄠˇ", "ㄙㄠ˙"], "太太": ["ㄊㄞˋ", "ㄊㄞ˙"],
        }
        for word, zy in expected.items():
            self.assertEqual(readings(word), zy, word)

    def test_in_a_sentence_and_in_pairs(self):
        self.assertEqual(readings("爸爸媽媽")[:4], ["ㄅㄚˋ", "ㄅㄚ˙", "ㄇㄚ", "ㄇㄚ˙"])
        self.assertEqual(readings("哥哥姐姐"), ["ㄍㄜ", "ㄍㄜ˙", "ㄐㄧㄝˇ", "ㄐㄧㄝ˙"])
        self.assertEqual(readings("我愛媽媽的書包")[2:4], ["ㄇㄚ", "ㄇㄚ˙"])
        self.assertEqual(readings("老太太")[1:], ["ㄊㄞˋ", "ㄊㄞ˙"])

    def test_other_reduplications_are_untouched(self):
        self.assertEqual(readings("慢慢"), ["ㄇㄢˋ", "ㄇㄢˋ"])
        self.assertEqual(readings("天天"), ["ㄊㄧㄢ", "ㄊㄧㄢ"])
        self.assertEqual(readings("星星"), ["ㄒㄧㄥ", "ㄒㄧㄥ"])
        self.assertEqual(readings("寶寶"), ["ㄅㄠˇ", "ㄅㄠˇ"])

    def test_the_idiom_keeps_its_tones(self):
        self.assertEqual(readings("婆婆媽媽"), ["ㄆㄛˊ", "ㄆㄛˊ", "ㄇㄚ", "ㄇㄚ"])


if __name__ == "__main__":
    unittest.main()
