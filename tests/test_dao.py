"""倒: "to fall over" is ㄉㄠˇ, "to pour / upside down / backwards" is ㄉㄠˋ (author's request 2026-12-25, MOE concise dictionary)."""
import pytest

from zhuyin.nlp_service import get_pinyin


def dao_readings(sentence):
    return [d["zy"] for d in get_pinyin([sentence])[0] if d["char"] == "倒"]


@pytest.mark.parametrize("sentence", [
    "花被風吹倒了", "弟弟把積木推倒了", "車子撞倒了路燈", "老人昏倒了", "媽媽累倒了", "他病倒了", "不小心滑倒",
    "颱風把樹颳倒了", "被嚇倒了", "這題難不倒我", "這棵樹推得倒嗎？", "他把花瓶打倒了",
    "他倒在沙發上", "倒在媽媽懷裡", "把他推倒在地", "把樹颳倒在路邊", "他倒地不起", "大樹倒了", "杯子倒了。", "真倒楣", "他跌倒了", "房子倒塌了",
])
def test_fall_over(sentence):
    assert dao_readings(sentence) == ["ㄉㄠˇ"]


@pytest.mark.parametrize("sentence", [
    "請幫我倒一杯水", "媽媽在倒茶", "弟弟去倒垃圾", "車子往後倒退", "倒數三秒", "他會倒立", "把瓶子倒過來", "倒影在水裡",
    "他倒是很聰明", "反倒變好了", "把牛奶倒進杯子", "蝙蝠倒掛在樹上", "把水倒掉", "把水倒在杯子裡", "他把水倒了。",
    "我倒了一杯水", "再倒在碗裡攪拌", "水倒了出來", "把垃圾倒在垃圾桶裡", "把杯子裡的水倒在地上", "將湯倒入碗中",
])
def test_pour_or_reverse(sentence):
    assert dao_readings(sentence) == ["ㄉㄠˋ"]
