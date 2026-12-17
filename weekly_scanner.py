#!/usr/bin/env python3
"""Weekly Bullish Engulfing near weekly Camarilla S3 (NSE 500).

Run every Saturday, after the week's last candle has closed.

Rule (weekly candles, Camarilla levels from the PREVIOUS week's High, Low, Close):
  1. Bullish engulfing: green candle whose body engulfs the previous red candle's body.
  2. "Fully green": the green body is at least MIN_BODY of the candle's range.
  3. Support taken: lowest low of the two candles sits near S3 (between S4 and S3, with
     TOL slack), and the green candle closes ABOVE S3.
Entry = signal candle high, stop = lowest low of the two candles, target = 1:2.

Usage: python weekly_scanner.py [symbols.txt] [docs/index.html]
"""
import json, sys
from pathlib import Path
import pandas as pd
import yfinance as yf

TOL = 0.01              # slack around the S3 / S4 zone (1%)
MIN_BODY = 0.5          # green body must be >= 50% of the candle range ("fully green")
CLOSE_ABOVE_S3 = True   # support taken: signal candle must close above S3
RR = 2                  # target = entry + 2 x risk (1:2)
RISK = 500              # fixed Rs risk per trade for position size
CHUNK = 50              # tickers per download batch
DEFAULT = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "LT", "ITC",
           "BHARTIARTL", "AXISBANK", "MARUTI", "TATASTEEL", "SUNPHARMA", "NTPC", "ONGC"]


def load_symbols(path):
    p = Path(path)
    syms = p.read_text().split() if p.exists() else DEFAULT
    return [s if s.endswith(".NS") else s + ".NS" for s in syms]


def download(tickers):
    """Weekly candles for all tickers, in batches. Returns {ticker: DataFrame}."""
    got = {}
    for i in range(0, len(tickers), CHUNK):
        batch = tickers[i:i + CHUNK]
        try:
            df = yf.download(batch, period="1y", interval="1wk", group_by="ticker",
                             auto_adjust=True, progress=False, threads=True)
        except Exception as e:
            print("batch failed", e)
            continue
        multi = isinstance(df.columns, pd.MultiIndex)
        for t in batch:
            if multi:
                if t not in df.columns.get_level_values(0):
                    continue
                sub = df[t]
            else:
                sub = df if len(batch) == 1 else None
            if sub is None:
                continue
            sub = sub[["Open", "High", "Low", "Close"]].dropna()
            if len(sub) >= 4:
                got[t] = sub
    return got


def scan_one(sym, w, today):
    # drop the running week: a week is complete only once Saturday/Sunday arrives
    if today.weekday() < 5:
        this_monday = (today - pd.Timedelta(days=today.weekday())).normalize()
        w = w[w.index.tz_localize(None).normalize() < this_monday] if w.index.tz is not None \
            else w[w.index.normalize() < this_monday]
    if len(w) < 4:
        return None
    o, h, l, c = w.Open, w.High, w.Low, w.Close
    s3 = c.shift(1) - (h.shift(1) - l.shift(1)) * 1.1 / 4
    s4 = c.shift(1) - (h.shift(1) - l.shift(1)) * 1.1 / 2
    i = len(w) - 1
    o1, c1 = o.iloc[i - 1], c.iloc[i - 1]
    engulf = (c1 < o1) and (c.iloc[i] > o.iloc[i]) and (o.iloc[i] <= c1) and (c.iloc[i] >= o1)
    rng = h.iloc[i] - l.iloc[i]
    strong = rng > 0 and (c.iloc[i] - o.iloc[i]) / rng >= MIN_BODY
    plow = min(l.iloc[i], l.iloc[i - 1])
    S3, S4 = float(s3.iloc[i]), float(s4.iloc[i])
    near = (plow <= S3 * (1 + TOL)) and (plow >= S4 * (1 - TOL))
    above = (not CLOSE_ABOVE_S3) or (c.iloc[i] > S3)
    if not (engulf and strong and near and above):
        return None
    entry, stop = float(h.iloc[i]), float(plow)
    risk = entry - stop
    if risk <= 0:
        return None
    week_end = (w.index[i].tz_localize(None) if w.index[i].tzinfo else w.index[i]) + pd.Timedelta(days=4)
    return {
        "symbol": sym[:-3], "week": week_end.strftime("%d %b %Y"),
        "close": round(float(c.iloc[i]), 2), "S3": round(S3, 2), "S4": round(S4, 2),
        "dist": round((plow / S3 - 1) * 100, 2),
        "entry": round(entry, 2), "stop": round(stop, 2),
        "target": round(entry + RR * risk, 2), "risk_pct": round(risk / entry * 100, 1),
        "qty": int(RISK // risk)}


def main():
    sym_file = sys.argv[1] if len(sys.argv) > 1 else "symbols.txt"
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/index.html")
    today = pd.Timestamp.today()
    tickers = load_symbols(sym_file)
    data = download(tickers)
    # retry anything the batch missed, one by one
    for t in [t for t in tickers if t not in data]:
        try:
            d = yf.download(t, period="1y", interval="1wk", auto_adjust=True, progress=False)
            if isinstance(d.columns, pd.MultiIndex):
                d.columns = d.columns.get_level_values(0)
            d = d[["Open", "High", "Low", "Close"]].dropna()
            if len(d) >= 4:
                data[t] = d
        except Exception:
            pass
    signals = []
    for t, w in data.items():
        try:
            r = scan_one(t, w, today)
        except Exception as e:
            print("skip", t, e)
            continue
        if r:
            signals.append(r)
    signals.sort(key=lambda x: abs(x["dist"]))
    week = signals[0]["week"] if signals else None
    payload = {"generated": today.strftime("%a %d %b %Y"), "scanned": len(data), "total": len(tickers),
               "risk": RISK, "rr": RR, "tol": TOL * 100, "signals": signals, "week": week}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(HTML.replace("__DATA__", json.dumps(payload)), encoding="utf-8")
    print(f"{len(data)}/{len(tickers)} scanned, {len(signals)} signals -> {out}")


HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Weekly Engulfing at Camarilla S3</title>
<style>
:root{--bg:#0f1419;--card:#1a2129;--tx:#e6edf3;--mu:#8b98a5;--ac:#3fb950;--rd:#f85149;--bd:#2b3640}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.4 system-ui,sans-serif;padding:12px;max-width:760px;margin:auto}
h1{font-size:19px;margin:4px 0}.mu{color:var(--mu);font-size:13px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:12px;margin:10px 0}
.row{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:center}
.g{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:8px}
.g div{background:#121820;border-radius:6px;padding:6px;text-align:center}.g b{display:block;font-size:14px}.g span{font-size:11px;color:var(--mu)}
.t{color:var(--ac)}.s{color:var(--rd)}.badge{background:#1f3a2a;color:var(--ac);border-radius:6px;padding:2px 8px;font-size:12px}
a{color:#58a6ff}
</style></head><body>
<h1>Weekly Bullish Engulfing at Camarilla S3</h1>
<div class="mu" id="meta"></div>
<div class="mu" id="rule"></div>
<div id="sig"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent);
const f=n=>Number(n).toLocaleString('en-IN',{maximumFractionDigits:2});
document.getElementById('meta').textContent=`Updated ${D.generated} | ${D.scanned} of ${D.total} stocks scanned | ${D.signals.length} signal${D.signals.length==1?'':'s'}`;
document.getElementById('rule').textContent=`Green weekly candle engulfs the previous red one, low within the weekly S3-S4 zone (\u00b1${D.tol}%), close above S3. Risk \u20b9${D.risk} per trade, target 1:${D.rr}. Sorted by closeness to S3.`;
const box=document.getElementById('sig');
if(!D.signals.length)box.innerHTML='<div class="card mu">No stocks matched this week.</div>';
D.signals.forEach(x=>{
 const c=document.createElement('div');c.className='card';
 c.innerHTML=`<div class="row"><b>${x.symbol}</b><span class="badge">Week ending ${x.week}</span></div>
 <div class="mu">Close \u20b9${f(x.close)} | S3 \u20b9${f(x.S3)} | S4 \u20b9${f(x.S4)} | low ${x.dist>=0?'+':''}${x.dist}% from S3</div>
 <div class="g"><div><b>\u20b9${f(x.entry)}</b><span>Entry (high)</span></div><div><b class="s">\u20b9${f(x.stop)}</b><span>Stop (${x.risk_pct}%)</span></div><div><b class="t">\u20b9${f(x.target)}</b><span>Target 1:${D.rr}</span></div></div>
 <div style="margin-top:8px">Qty for \u20b9${D.risk} risk: <b>${x.qty}</b></div>`;
 box.appendChild(c);
});
</script></body></html>
"""

if __name__ == "__main__":
    main()
