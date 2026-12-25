"""種 (verb), 調 (adjust), 得 after change verbs, A一A with measure words, 場, 一會兒."""
import unittest

from zhuyin.nlp_service import get_pinyin


def read(text):
    return [(x["char"], x["zy"]) for x in get_pinyin([text])[0]]


def reading_of(text, target, nth=0):
    idx = [i for i, (c, _) in enumerate(read(text)) if c == target][nth]
    return read(text)[idx][1]


class ZhongTest(unittest.TestCase):
    def test_verb(self):
        for text in ("種樹", "種花", "種菜", "種田", "河邊種著花", "種了一棵樹", "種下種子", "耕種", "栽種", "種植", "播種"):
            self.assertEqual(reading_of(text, "種"), "ㄓㄨㄥˋ", text)

    def test_noun_and_measure_word(self):
        for text in ("這種花", "各種顏色", "種類", "一種", "品種", "同種樹木", "哪種好", "種子", "兩種花", "三種花", "幾種花", "每種花", "某種樹", "好幾種花", "十種花", "各種花"):
            self.assertEqual(reading_of(text, "種"), "ㄓㄨㄥˇ", text)


class ZhongVerbAfterTheFixTest(unittest.TestCase):
    def test_verb_with_a_subject(self):
        for text in ("我們種花", "他在院子裡種菜", "一起種樹"):
            self.assertEqual(reading_of(text, "種"), "ㄓㄨㄥˋ", text)


class TiaoTest(unittest.TestCase):
    def test_adjust(self):
        self.assertEqual(reading_of("音調調得低", "調", 1), "ㄊㄧㄠˊ")
        self.assertEqual(reading_of("音調調得低", "調", 0), "ㄉㄧㄠˋ")
        for text in ("調得低", "調高音量", "調低一點", "調整", "調皮", "調味"):
            self.assertEqual(reading_of(text, "調"), "ㄊㄧㄠˊ", text)

    def test_transfer_and_tune(self):
        for text in ("調動", "調查", "調到三點", "音調", "調職"):
            self.assertEqual(reading_of(text, "調"), "ㄉㄧㄠˋ", text)


class DeAfterChangeTest(unittest.TestCase):
    def test_neutral(self):
        for text in ("變得更好", "變得很高興", "調得低", "換得很快", "轉得快", "改得好", "表現得很好", "彈得很好聽"):
            self.assertEqual(reading_of(text, "得"), "ㄉㄜ˙", text)

    def test_obtain_is_not_touched(self):
        self.assertEqual(reading_of("取得成績", "得"), "ㄉㄜˊ")
        self.assertEqual(reading_of("獲得獎品", "得"), "ㄉㄜˊ")


class MeasureWordRepetitionTest(unittest.TestCase):
    def test_a_yi_a_with_measure_words_follows_the_normal_sandhi(self):
        for text in ("一盞一盞", "一朵一朵", "一根一根", "一棵一棵"):
            self.assertEqual(reading_of(text, "一", 1), "ㄧˋ", text)        # the measure word is third tone
        self.assertEqual(reading_of("一步一步", "一", 1), "ㄧˊ")             # fourth tone

    def test_verbs_keep_the_neutral_yi(self):
        for text in ("看一看", "想一想"):
            self.assertEqual(reading_of(text, "一"), "ㄧ˙", text)


class ChangTest(unittest.TestCase):
    def test_changn3_is_always_third_tone_in_taiwan(self):
        for text in ("一場音樂會", "一場雨", "一場電影", "一場夢", "廣場", "操場", "市場", "這場"):
            self.assertEqual(reading_of(text, "場"), "ㄔㄤˇ", text)


class YiHuierTest(unittest.TestCase):
    def test_yi_hui_er(self):
        for text in ("一會兒", "等一會兒", "過一會兒", "好一會兒就好"):
            self.assertEqual(reading_of(text, "一"), "ㄧˋ", text)
            self.assertEqual(reading_of(text, "會"), "ㄏㄨㄟˇ", text)

    def test_hui_elsewhere_is_unchanged(self):
        self.assertEqual(reading_of("開會", "會"), "ㄏㄨㄟˋ")
        self.assertEqual(reading_of("我會游泳", "會"), "ㄏㄨㄟˋ")


if __name__ == "__main__":
    unittest.main()


class FoundInTestPdfsTest(unittest.TestCase):
    """Approved by the author 2026-12-25 after they showed up in the desktop test PDFs."""

    def test_ji_is_second_tone_and_bu_follows_it(self):
        self.assertEqual(reading_of("再也不寂寞了", "寂"), "ㄐㄧˊ")
        self.assertEqual(reading_of("再也不寂寞了", "不"), "ㄅㄨˋ")          # 寂 is tone 2 in Taiwan, so 不 keeps tone 4
        self.assertEqual(reading_of("夜晚好寂靜", "寂"), "ㄐㄧˊ")
        self.assertEqual(reading_of("一夕之間", "一"), "ㄧˊ")               # 夕 is ㄒㄧˋ (tone 4) in Taiwan

    def test_liu_de(self):
        for text in ("河水流得好快", "眼淚流得滿臉都是"):
            self.assertEqual(reading_of(text, "得"), "ㄉㄜ˙", text)

    def test_zhong_after_modal_is_the_verb(self):
        for text in ("自己種的蔬菜", "可以種更多植物", "我們一起種吧", "我想種一棵樹", "我要去種田"):
            self.assertEqual(reading_of(text, "種"), "ㄓㄨㄥˋ", text)
        for text in ("我要種子", "這種花很香", "各種顏色", "你喜歡哪一種", "可以種類很多"):
            self.assertEqual(reading_of(text, "種"), "ㄓㄨㄥˇ", text)
