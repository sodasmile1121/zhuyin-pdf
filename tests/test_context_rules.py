"""得 after an action or adjective, 了 in V得了 / V不了, 還 (to return), 長 (long), 種子 and 數 + object."""
import unittest

from zhuyin.nlp_service import get_pinyin


def read(text):
    return [(x["char"], x["zy"]) for x in get_pinyin([text])[0]]


def reading_of(text, target, nth=0):
    idx = [i for i, (c, _) in enumerate(read(text)) if c == target][nth]
    return read(text)[idx][1]


class DeAfterActionTest(unittest.TestCase):
    def test_complement_marker_is_neutral(self):
        for text in ("他難過得差點哭出來", "高興得跳起來", "開心得笑了", "生氣得大叫", "緊張得說不出話", "餓得發慌", "他跑得很快",
                     "興奮得睡不著", "累得走不動", "重得讓空氣", "愈乾得愈快"):
            self.assertEqual(reading_of(text, "得"), "ㄉㄜ˙", text)

    def test_other_de_words_are_not_touched(self):
        for text, expected in (("取得成績", "ㄉㄜˊ"), ("獲得獎品", "ㄉㄜˊ"), ("難得一見", "ㄉㄜˊ"), ("不得不走", "ㄉㄜˊ"),
                               ("怪不得", "ㄉㄜˊ"), ("我們得回家", "ㄉㄟˇ"), ("非得你來", "ㄉㄟˇ"), ("覺得很好", "ㄉㄜ˙")):
            self.assertEqual(reading_of(text, "得"), expected, text)


class LeLiaoTest(unittest.TestCase):
    def test_potential_complement(self):
        for text in ("吃得了", "不得了", "吃不了", "走不了", "受不了", "了解", "了不起"):
            self.assertIn("ㄌㄧㄠˇ", [z for c, z in read(text) if c == "了"], text)

    def test_particle_le_stays_neutral(self):
        for text in ("我記得了", "他來了", "吃完了", "取得了成績"):
            self.assertEqual(reading_of(text, "了"), "ㄌㄜ˙", text)


class HuanTest(unittest.TestCase):
    def test_return_at_the_end_of_a_clause(self):
        for text in ("記得還。", "你要還", "借的書還了。", "還給他", "還書", "還錢", "歸還"):
            self.assertEqual(reading_of(text, "還"), "ㄏㄨㄢˊ", text)

    def test_adverb_stays_hai(self):
        for text in ("還是", "還有", "他還在", "他還沒來", "還好嗎"):
            self.assertEqual(reading_of(text, "還"), "ㄏㄞˊ", text)


class ChangTest(unittest.TestCase):
    def test_long(self):
        for text in ("很長", "好長", "太長", "太長了", "好長一段時間", "又長又寬", "長長的", "長處", "長短"):
            self.assertEqual(reading_of(text, "長"), "ㄔㄤˊ", text)

    def test_grow_and_rank(self):
        for text in ("長大", "好好長大", "長高", "又長了一歲", "愈長愈高", "長得很高", "校長", "班長", "長出來"):
            self.assertEqual(reading_of(text, "長"), "ㄓㄤˇ", text)


class SeedAndCountTest(unittest.TestCase):
    def test_seed(self):
        self.assertEqual(reading_of("種子", "子"), "ㄗˇ")
        self.assertEqual(reading_of("撒種子", "子"), "ㄗˇ")
        self.assertEqual(reading_of("桌子", "子"), "ㄗ˙")

    def test_count_objects(self):
        for text in ("數日子", "不用數日子", "數星星", "數羊"):
            self.assertEqual(reading_of(text, "數"), "ㄕㄨˇ", text)

    def test_several_is_not_counting(self):
        for text in ("數日後", "數十年", "數百人"):
            self.assertEqual(reading_of(text, "數"), "ㄕㄨˋ", text)


if __name__ == "__main__":
    unittest.main()
