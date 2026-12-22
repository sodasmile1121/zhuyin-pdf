"""背 meaning to carry on the back is ㄅㄟ; the other uses stay ㄅㄟˋ."""
import unittest

from zhuyin.nlp_service import get_pinyin


def bei(text):
    return [x["zy"] for x in get_pinyin([text])[0] if x["char"] == "背"]


class BeiCarryTest(unittest.TestCase):
    def test_carrying_is_first_tone(self):
        for text in ("小熊背著書包", "他背起書包", "背書包去上學", "背著背包", "背著行李", "背著水壺", "背背包", "背包", "背負責任"):
            self.assertEqual(bei(text)[0], "ㄅㄟ", text)

    def test_other_uses_keep_the_falling_tone(self):
        for text in ("背著手走路", "背後說話", "背誦課文", "背景很美", "背叛朋友", "背書給老師聽", "背不出來", "背影", "後背"):
            self.assertTrue(all(z == "ㄅㄟˋ" for z in bei(text)), text)

    def test_people_are_not_guessed(self):
        # "背著媽媽偷偷出門" means behind her back; the rule must not turn it into the carrying sense
        self.assertEqual(bei("背著媽媽偷偷出門"), ["ㄅㄟˋ"])


if __name__ == "__main__":
    unittest.main()
