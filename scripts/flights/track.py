"""機票追蹤：抓台灣連假的直飛來回票價，低於這趟自己的歷史 n 個標準差就開 GitHub Issue。

  uv run --with flights==0.11.1 python scripts/flights/track.py [--dry-run] [--limit N]

設定在同資料夾的 config.json；資料寫到 docs/flights/data.json（儀表板讀它）。
--dry-run：照抓、照寫資料，但不開／不留言／不關 issue，也不改通知紀錄。
"""
import argparse
import csv
import io
import json
import math
import statistics
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = Path(__file__).with_name("config.json")
DATA = ROOT / "docs" / "flights" / "data.json"
LABEL, ERR_LABEL = "cheap-flight", "flight-tracker-error"


# ---------- 假期 ----------

def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "trip-website-flight-tracker"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def _official_year(year):
    """data.gov.tw 14718：連結每年、每次修訂都會變，所以先讀 metadata 找最後一筆。"""
    meta = json.loads(_get("https://data.gov.tw/api/v2/rest/dataset/14718"))
    prefix = f"{year - 1911}年中華民國政府行政機關辦公日曆表"
    urls = [d["resourceDownloadUrl"] for d in meta["result"]["distribution"]
            if d.get("resourceDescription", "").startswith(prefix)
            and "Google" not in d["resourceDescription"]]
    if not urls:
        return None
    raw = _get(urls[-1])
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp950")
    return {r["西元日期"]: (r["是否放假"] == "2", r["備註"].strip())
            for r in csv.DictReader(io.StringIO(text))}


def _mirror_year(year):
    try:
        rows = json.loads(_get(f"https://cdn.jsdelivr.net/gh/ruyut/TaiwanCalendar/data/{year}.json"))
    except Exception:
        return None
    return {r["date"]: (r["isHoliday"], r["description"].strip()) for r in rows}


def calendar(years):
    """{'YYYYMMDD': (放假?, 備註)}；官方失敗就用 ruyut/TaiwanCalendar 鏡像。"""
    days = {}
    for y in years:
        try:
            got = _official_year(y)
        except Exception as e:
            print(f"官方行事曆 {y} 失敗：{e}", file=sys.stderr)
            got = None
        days.update(got or _mirror_year(y) or {})
    return days


def holiday_name(notes):
    if any("春節" in n or "除夕" in n for n in notes):
        return "春節"
    real = list(dict.fromkeys(n for n in notes if n and n != "補假"))
    return "・".join(real) if real else "連假"


def long_weekends(days, min_days):
    """連續放假 ≥ min_days 天的區間：[{start, end, name, days}]（日期是 date）。"""
    out, run = [], []
    for k in sorted(days) + [None]:
        if k and days[k][0] and (not run or _d(k) - run[-1][0] == timedelta(days=1)):
            run.append((_d(k), days[k][1]))
            continue
        if len(run) >= min_days:
            out.append({"start": run[0][0], "end": run[-1][0], "days": len(run),
                        "name": holiday_name([n for _, n in run])})
        run = [(_d(k), days[k][1])] if k and days[k][0] else []
    return out


def _d(s):
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def combos(h, today, horizon):
    """去＝前一天／第一天 × 回＝最後一天／隔天，只留出發日在 horizon 天數內的。"""
    lo, hi = today + timedelta(days=horizon[0]), today + timedelta(days=horizon[1])
    return [(dep, ret)
            for dep in (h["start"] - timedelta(days=1), h["start"])
            for ret in (h["end"], h["end"] + timedelta(days=1))
            if lo <= dep <= hi]


# ---------- 統計與通知決策 ----------

def zscore(history, price):
    """ln 價格的 z；歷史不到 2 筆或標準差為 0 回 None。"""
    logs = [math.log(p) for p in history]
    if len(logs) < 2:
        return None
    sd = statistics.stdev(logs)
    return None if sd == 0 else (math.log(price) - statistics.fmean(logs)) / sd


def threshold(cfg, dest, samples):
    """樣本不到 min_samples 不判定（None）；不到 mature_samples 時門檻加嚴。"""
    if samples < cfg["min_samples"]:
        return None
    n = dest.get("n", cfg["n"])
    return n + (cfg["n_young_extra"] if samples < cfg["mature_samples"] else 0)


def decide(cheap, price, notified, drop):
    """回傳 'open' / 'comment' / 'close' / None。notified 是上次通知的紀錄或 None。"""
    if cheap and not notified:
        return "open"
    if cheap and price <= notified["price"] * (1 - drop):
        return "comment"
    if not cheap and notified:
        return "close"
    return None


# ---------- fli ----------

def search(origin, dest_airports, dep, ret):
    """直飛來回最低總價（TWD）與航班摘要；查不到回 (None, None)。一次約 2 個請求。"""
    from fli.models import (Airport, FlightSearchFilters, FlightSegment, MaxStops,
                            PassengerInfo, SeatType, SortBy, TripType)
    from fli.search import SearchFlights
    A = lambda codes: [[Airport[c], 0] for c in codes]
    f = FlightSearchFilters(
        trip_type=TripType.ROUND_TRIP, passenger_info=PassengerInfo(adults=1),
        flight_segments=[
            FlightSegment(departure_airport=A(origin), arrival_airport=A(dest_airports),
                          travel_date=dep.isoformat()),
            FlightSegment(departure_airport=A(dest_airports), arrival_airport=A(origin),
                          travel_date=ret.isoformat())],
        stops=MaxStops.NON_STOP, seat_type=SeatType.ECONOMY, sort_by=SortBy.CHEAPEST)
    # ponytail: top_n=1 只展開最便宜的去程；同價不同去程的回程組合會漏看，要更準再調高（每 +1 多一個請求）
    pairs = [p for p in (SearchFlights().search(f, top_n=1, currency="TWD") or []) if p[1].price]
    if not pairs:
        return None, None
    out, back = min(pairs, key=lambda p: p[1].price)   # 回程那筆的 price 是這組來回的總價
    leg = lambda l: f"{l.airline.name.lstrip('_')}{l.flight_number} {l.departure_datetime:%H:%M}"
    return back.price, " / ".join(leg(l) for l in out.legs + back.legs)


def gf_link(origin, dest, dep, ret):
    q = f"Flights to {dest} from {origin} on {dep} through {ret} nonstop"
    return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q)


# ---------- GitHub Issue ----------

def gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout.strip()


def issue_body(c):
    return "\n".join([
        f"**{c['route']}　{c['holiday']}**（{c['dep']} 去 → {c['ret']} 回，直飛、1 成人經濟艙、**不含托運**）",
        "",
        "| 現價 | 歷史平均 | z | 門檻 | 樣本數 |",
        "|---|---|---|---|---|",
        f"| NT${c['price']:,.0f} | NT${c['mean']:,.0f} | {c['z']:.2f} | −{c['n']:.1f} | {c['samples']} |",
        "",
        f"航班：{c['flights']}",
        f"[Google Flights]({c['link']})",
    ])


def apply_issue(action, key, c, notified, dry):
    title = f"便宜機票：{c['route']} {c['holiday']} NT${c['price']:,.0f}（{key}）"
    if dry:
        print(f"[dry-run] {action}: {title}")
        return
    if action == "open":
        url = gh("issue", "create", "--title", title, "--body", issue_body(c), "--label", LABEL)
        notified[key] = {"price": c["price"], "issue": int(url.rstrip("/").split("/")[-1])}
    elif action == "comment":
        gh("issue", "comment", str(notified[key]["issue"]), "--body", "價格又下降了\n\n" + issue_body(c))
        notified[key]["price"] = c["price"]
    elif action == "close":
        gh("issue", "close", str(notified[key]["issue"]), "--comment", "價格已回到門檻以上（或假期已出追蹤範圍）。")
        del notified[key]


# ---------- 主流程 ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="只查前 N 組（測試用）")
    args = ap.parse_args()

    cfg = json.loads(CONFIG.read_text())
    data = json.loads(DATA.read_text()) if DATA.exists() else {"series": {}, "runs": [], "notified": {}}
    today = date.today()
    t = today.isoformat()

    hols = long_weekends(calendar([today.year, today.year + 1]), cfg["min_holiday_days"])
    for m in cfg["manual_holidays"]:
        s, e = date.fromisoformat(m["start"]), date.fromisoformat(m["end"])
        hols.append({"start": s, "end": e, "days": (e - s).days + 1, "name": m["name"]})
    hols = [h for h in hols if combos(h, today, cfg["horizon_days"])]
    hols.sort(key=lambda h: h["start"])

    jobs = [(d, h, dep, ret) for h in hols for d in cfg["destinations"]
            for dep, ret in combos(h, today, cfg["horizon_days"])]
    if args.limit:
        jobs = jobs[:args.limit]

    ok = failed = 0
    best = {}   # 航線＋假期 → z 最低的那組
    queue = list(jobs)   # 失敗的放回隊尾重試一次（Google 偶爾回空頁）
    for i, (d, h, dep, ret) in enumerate(queue):
        if i == len(jobs):
            time.sleep(30)
        hkey = f"{d['code']}|{h['start']}"
        skey = f"{hkey}|{dep}_{ret}"
        try:
            price, flights = search(cfg["origin"], d["airports"], dep, ret)
            ok += 1
        except Exception as e:
            if i < len(jobs):
                queue.append((d, h, dep, ret))
            else:
                failed += 1
            print(f"失敗{'（稍後重試）' if i < len(jobs) else ''} {skey}：{e}", file=sys.stderr)
            continue
        finally:
            time.sleep(1)
        if price is None:
            continue
        rows = [r for r in data["series"].get(skey, []) if r[0] != t]   # 同一天重跑就覆蓋
        hist = [r[1] for r in rows]
        data["series"][skey] = sorted(rows + [[t, price, flights]])   # 依查詢日排序
        z, n = zscore(hist, price), threshold(cfg, d, len(hist))
        cand = {"route": f"{'/'.join(cfg['origin'])}⇄{d['name']}（{d['code']}）", "holiday": h["name"],
                "dep": dep.isoformat(), "ret": ret.isoformat(), "price": price, "flights": flights,
                "z": z, "n": n, "samples": len(hist),
                "mean": math.exp(statistics.fmean(math.log(p) for p in hist)) if hist else None,
                "link": gf_link(cfg["origin"][0], d["code"], dep, ret)}
        if z is not None and n is not None and (hkey not in best or z < best[hkey]["z"]):
            best[hkey] = cand
        print(f"[{i + 1}/{len(jobs)}] {skey} NT${price:,.0f} z={z if z is None else round(z, 2)}")

    # 通知：只對這次有判定結果的航線＋假期，以及已出範圍的舊通知
    active = {f"{d['code']}|{h['start']}" for d, h, _, _ in jobs}
    for key in sorted(set(best) | set(data["notified"])):
        if key in data["notified"] and key not in active and not args.limit:
            apply_issue("close", key, None, data["notified"], args.dry_run)
            continue
        c = best.get(key)
        if not c:
            continue
        cheap = c["z"] <= -c["n"]
        action = decide(cheap, c["price"], data["notified"].get(key), cfg["renotify_drop"])
        if action:
            apply_issue(action, key, c, data["notified"], args.dry_run)

    total = ok + failed
    if total and failed / total > cfg["fail_ratio"]:
        msg = f"機票追蹤：抓取失敗 {t}（{failed}/{total}）"
        print(msg, file=sys.stderr)
        if not args.dry_run:
            gh("issue", "create", "--title", msg, "--label", ERR_LABEL,
               "--body", "超過一半的查詢失敗，可能是 Google 擋了這台機器的 IP。看 Actions log。")

    # 寫資料：去掉回程日已過的序列
    data["series"] = {k: v for k, v in data["series"].items()
                      if date.fromisoformat(k.split("|")[1]) >= today - timedelta(days=1)}
    data["runs"] = (data["runs"] + [{"date": t, "ok": ok, "failed": failed}])[-60:]
    data["updated"] = t
    data["config"] = {k: cfg[k] for k in ("origin", "n", "n_young_extra", "min_samples", "mature_samples")}
    data["destinations"] = [{"code": d["code"], "name": d["name"], "n": d.get("n", cfg["n"])}
                            for d in cfg["destinations"]]
    data["holidays"] = [{"start": h["start"].isoformat(), "end": h["end"].isoformat(),
                         "days": h["days"], "name": h["name"]} for h in hols]
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"完成：{ok} 成功、{failed} 失敗 → {DATA.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
