"""python3 scripts/flights/test_track.py：track.py 純邏輯的自我檢查（不連網、不需要 fli）。"""
import math
from datetime import date, timedelta

from track import combos, decide, long_weekends, threshold, zscore


def cal(start, offs):
    """從 start 起連續的日子，offs 是每天 (放假?, 備註)。"""
    d = date.fromisoformat(start)
    return {(d + timedelta(days=i)).strftime("%Y%m%d"): o for i, o in enumerate(offs)}


W, OFF = (False, ""), (True, "")

# 2027 春節（官方資料的樣子）：前後是上班日
spring = cal("2027-02-03", [W, (True, "小年夜"), (True, "農曆除夕"), (True, "春節"), (True, "春節"),
                            (True, "春節"), (True, "補假"), (True, "補假"), W])
lw = long_weekends(spring, 3)
assert lw == [{"start": date(2027, 2, 4), "end": date(2027, 2, 10), "days": 7, "name": "春節"}], lw

# 2 天的週末不算；補假＋紀念日取紀念日名稱
mix = cal("2027-02-26", [W, OFF, (True, "和平紀念日"), (True, "補假"), W, W, W, W, OFF, OFF, W])
lw = long_weekends(mix, 3)
assert [(h["start"], h["days"], h["name"]) for h in lw] == [(date(2027, 2, 27), 3, "和平紀念日")], lw

# 跨年：兩年的資料接起來是同一段
xyear = {**cal("2027-12-30", [W, (True, "補假"), OFF]), **cal("2028-01-01", [(True, "開國紀念日"), OFF, W])}
lw = long_weekends(xyear, 3)
assert [(h["start"], h["end"], h["name"]) for h in lw] == [(date(2027, 12, 31), date(2028, 1, 2), "開國紀念日")], lw

# 日期組合：4 組；出發日早於 horizon 下限的被濾掉
h = {"start": date(2027, 2, 4), "end": date(2027, 2, 10)}
assert len(combos(h, date(2026, 12, 5), [14, 300])) == 4
assert combos(h, date(2027, 1, 21), [14, 300]) == [(date(2027, 2, 4), date(2027, 2, 10)),
                                                  (date(2027, 2, 4), date(2027, 2, 11))]

# z：ln 價格；歷史太少或完全沒波動 → None
hist = [10000, 11000, 9000, 10500, 9500]
logs = [math.log(p) for p in hist]
mean = sum(logs) / 5
sd = math.sqrt(sum((x - mean) ** 2 for x in logs) / 4)
assert abs(zscore(hist, 8000) - (math.log(8000) - mean) / sd) < 1e-9
assert zscore([10000], 8000) is None
assert zscore([10000, 10000, 10000], 8000) is None

# 門檻：< 8 不判定、8～19 加嚴、≥ 20 用基本 n；目的地可覆寫
cfg = {"n": 1.5, "n_young_extra": 0.5, "min_samples": 8, "mature_samples": 20}
assert threshold(cfg, {}, 7) is None
assert threshold(cfg, {}, 8) == 2.0
assert threshold(cfg, {}, 20) == 1.5
assert threshold(cfg, {"n": 1.0}, 25) == 1.0

# 通知決策
assert decide(True, 9000, None, 0.05) == "open"
assert decide(True, 9000, {"price": 9400}, 0.05) is None        # 只低 4%，不留言
assert decide(True, 8900, {"price": 9400}, 0.05) == "comment"   # 低 5.3%
assert decide(False, 9500, {"price": 9000}, 0.05) == "close"
assert decide(False, 9500, None, 0.05) is None

print("ok")
