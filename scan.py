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


def main():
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

    now = datetime.now(RIYADH)
    session = "midday" if (now.hour, now.minute) < (15, 5) else "close"
    doc = {
        "asOf": now.isoformat(timespec="seconds"),
        "tradeDate": now.strftime("%Y-%m-%d"),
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

    os_n = sum(1 for x in out if x["r"] is not None and x["r"] < 30)
    ob_n = sum(1 for x in out if x["r"] is not None and x["r"] > 70)
    print(f"{doc['asOf']} | {len(out)} أسهم | تشبع بيعي {os_n} | تشبع شرائي {ob_n}")


if __name__ == "__main__":
    main()
