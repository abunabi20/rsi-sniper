"""
قناص RSI - جلب بيانات السوق السعودي من TradingView Screener
يشتغل داخل GitHub Actions ويحفظ النتيجة في data/latest.json
لا يحتاج أي مكتبات خارجية (Python 3.9+)
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

RIYADH = timezone(timedelta(hours=3))

COLUMNS = [
    "name",                      # رمز السهم مثل 1140
    "description",               # اسم الشركة بالإنجليزي
    "close",                     # آخر سعر
    "change",                    # نسبة التغير اليومي %
    "RSI",                       # RSI(14) يومي حالي
    "RSI[1]",                    # RSI(14) لإغلاق اليوم السابق
    "volume",
    "relative_volume_10d_calc",  # الحجم النسبي
    "type",
]

BODY = {
    "filter": [
        {"left": "type", "operation": "in_range", "right": ["stock", "dr", "fund"]},
        {"left": "exchange", "operation": "equal", "right": "TADAWUL"},
    ],
    "options": {"lang": "en"},
    "markets": ["ksa"],
    "symbols": {"query": {"types": []}, "tickers": []},
    "columns": COLUMNS,
    "sort": {"sortBy": "name", "sortOrder": "asc"},
    "range": [0, 1000],
}

URLS = [
    "https://scanner.tradingview.com/ksa/scan",
    "https://scanner.tradingview.com/global/scan",
]

HEADERS = {
    "Content-Type": "application/json",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
}


def fetch():
    last_err = None
    for url in URLS:
        try:
            req = urllib.request.Request(
                url, data=json.dumps(BODY).encode(), headers=HEADERS, method="POST"
            )
            with urllib.request.urlopen(req, timeout=40) as r:
                payload = json.loads(r.read().decode())
            rows = payload.get("data") or []
            if rows:
                print(f"OK {url}: {len(rows)} rows")
                return rows
            last_err = f"{url}: 0 rows"
        except Exception as e:  # noqa: BLE001
            last_err = f"{url}: {e}"
        print("fail", last_err, file=sys.stderr)
    raise SystemExit(f"تعذر جلب البيانات: {last_err}")


def num(v, nd=2):
    return round(v, nd) if isinstance(v, (int, float)) else None


def update_signals(doc):
    """سجل إشارات العبور: سعر الإشارة، آخر سعر، أعلى وأدنى سعر بعدها.
    up30: RSI كان تحت 30 بإغلاق أمس وصار 30 أو أكثر
    down70: RSI كان فوق 70 بإغلاق أمس وصار 70 أو أقل
    """
    path = "data/signals.json"
    try:
        with open(path, encoding="utf-8") as f:
            store = json.load(f)
    except (FileNotFoundError, ValueError):
        store = {"signals": []}
    sigs = store.get("signals", [])
    by_sym = {x["s"]: x for x in doc["rows"]}
    day = doc["tradeDate"]
    is_close = doc["session"] == "close"

    # تحديث الإشارات السابقة بآخر سعر
    for sg in sigs:
        row = by_sym.get(sg["s"])
        if not row or row["p"] is None:
            continue
        p = row["p"]
        sg["lastP"] = p
        sg["lastR"] = row["r"]
        sg["lastAt"] = doc["asOf"]
        sg["maxP"] = max(sg.get("maxP", p), p)
        sg["minP"] = min(sg.get("minP", p), p)
        if sg["p0"]:
            sg["chg"] = round((p / sg["p0"] - 1) * 100, 2)

    # إشارات اليوم: نحذف إشارات منتصف اليوم ونعيد حسابها
    sigs = [sg for sg in sigs if not (sg["date"] == day and (is_close or sg["session"] == "midday"))]
    for x in doc["rows"]:
        r, r0, p = x["r"], x["r0"], x["p"]
        if r is None or r0 is None or p is None:
            continue
        typ = None
        if r0 < 30 <= r:
            typ = "up30"
        elif r0 > 70 >= r:
            typ = "down70"
        if not typ:
            continue
        sigs.append({
            "id": f"{day}_{x['s']}_{typ}", "s": x["s"], "n": x["n"], "type": typ,
            "date": day, "session": doc["session"], "at": doc["asOf"],
            "r0": r0, "r1": r, "p0": p, "c": x["c"], "rv": x["rv"], "v": x["v"],
            "lastP": p, "lastR": r, "lastAt": doc["asOf"], "maxP": p, "minP": p, "chg": 0.0,
        })

    # نحتفظ بآخر 120 يوم تقريباً
    cutoff = (datetime.now(RIYADH) - timedelta(days=170)).strftime("%Y-%m-%d")
    sigs = [sg for sg in sigs if sg["date"] >= cutoff]
    sigs.sort(key=lambda sg: (sg["date"], sg["s"]), reverse=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"updated": doc["asOf"], "signals": sigs}, f, ensure_ascii=False, separators=(",", ":"))


def trade_session(now):
    """يحدد يوم التداول والجلسة حسب السوق لا حسب ساعة التشغيل.
    التداول من الأحد إلى الخميس، 10:00 إلى 15:00 بتوقيت الرياض.
    - قبل 10:00 أو في الجمعة والسبت: البيانات هي إغلاق آخر يوم تداول
    - يوم تداول بين 10:00 و 15:05: جلسة midday
    - يوم تداول بعد 15:05: جلسة close
    """
    d = now.date()
    if now.hour < 10:
        d -= timedelta(days=1)
    while d.weekday() in (4, 5):  # 4 الجمعة، 5 السبت
        d -= timedelta(days=1)
    if d == now.date() and (now.hour, now.minute) < (15, 5):
        return d.strftime("%Y-%m-%d"), "midday"
    return d.strftime("%Y-%m-%d"), "close"


def already_final(trade_date):
    """True إذا كان latest.json فيه إغلاق نهائي لنفس اليوم (أُخذ بعد 15:05)."""
    try:
        with open("data/latest.json", encoding="utf-8") as f:
            old = json.load(f)
    except (FileNotFoundError, ValueError):
        return False
    return old.get("tradeDate") == trade_date and old.get("session") == "close"


def main():
    now = datetime.now(RIYADH)
    trade_date, session = trade_session(now)
    if os.environ.get("FORCE") != "1" and session == "close" and already_final(trade_date):
        print(f"إغلاق {trade_date} محفوظ مسبقاً، لا حاجة لتحديث")
        return

    rows = fetch()
    out = []
    for row in rows:
        d = dict(zip(COLUMNS, row.get("d", [])))
        sym = str(d.get("name") or "").strip()
        if not sym.isdigit():
            continue
        out.append({
            "s": sym,
            "n": d.get("description") or "",
            "p": num(d.get("close"), 3),
            "c": num(d.get("change")),
            "r": num(d.get("RSI")),
            "r0": num(d.get("RSI[1]")),
            "v": d.get("volume"),
            "rv": num(d.get("relative_volume_10d_calc")),
        })

    if len(out) < 50:
        raise SystemExit(f"عدد الأسهم قليل بشكل غير طبيعي ({len(out)}) - لن يتم الحفظ")

    doc = {
        "asOf": now.isoformat(timespec="seconds"),
        "tradeDate": trade_date,
        "session": session,
        "source": "tradingview-scanner-gha",
        "count": len(out),
        "rows": sorted(out, key=lambda x: x["s"]),
    }

    os.makedirs("data/history", exist_ok=True)
    with open("data/latest.json", "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    with open(f"data/history/{doc['tradeDate']}_{session}.json", "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))

    update_signals(doc)

    os_n = sum(1 for x in out if x["r"] is not None and x["r"] < 30)
    ob_n = sum(1 for x in out if x["r"] is not None and x["r"] > 70)
    print(f"{doc['asOf']} | {len(out)} أسهم | تشبع بيعي {os_n} | تشبع شرائي {ob_n}")


if __name__ == "__main__":
    main()
