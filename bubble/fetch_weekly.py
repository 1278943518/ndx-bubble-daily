# -*- coding: utf-8 -*-
"""
周频数据抓取: 腾讯 NDX/INX 周K + 东财(curl) ARKK 周K
其余(VIX/利率日度, CAPE/margin 月度)在 analyze_weekly.py 内重采样
"""
import json, urllib.request, subprocess, os, time
import pandas as pd

B = "bubble_data"
os.makedirs(B, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126"}

def http_get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            print(f"  重试{i+1}: {str(e)[:60]}")
            time.sleep(2)
    raise RuntimeError(f"下载失败: {url[:80]}")

def parse_tx(text, code):
    d = json.loads(text)
    rows = d["data"][code].get("qfqweek") or d["data"][code]["week"]
    out = []
    for r in rows:
        # [date, open, close, high, low, volume, ...]
        out.append({"date": r[0], "open": float(r[1]), "close": float(r[2]),
                    "high": float(r[3]), "low": float(r[4]), "vol": float(r[5])})
    return out

def save(df, name):
    path = os.path.join(B, name)
    if len(df) < (320 if "arkk" in name else 1000) or not df.index.is_unique or not (df.close > 0).all():
        raise ValueError(f"{name} 周行情不完整")
    if os.path.exists(path):
        prev = pd.read_csv(path,index_col=0,parse_dates=True)
        if df.index.max() < prev.index.max():
            raise ValueError(f"{name} 日期回退")
        # 只拼接更早的完整周，避免腾讯 1200 根上限持续改变分位起点。
        df = pd.concat([prev.loc[prev.index.to_period("W-FRI") < df.index[0].to_period("W-FRI")],df])
    df.to_csv(path+".tmp")
    os.replace(path+".tmp",path)
    print(f"  {name}: {len(df)} 行, {df.index[0].date()} → {df.index[-1].date()}")

# 1. 腾讯 NDX / INX 周K
for code, name in [("usNDX", "ndx_week.csv"), ("usINX", "inx_week.csv")]:
    print(f"拉取 {code} 周K...")
    txt = http_get(f"https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get?param={code},week,,,1200,qfq")
    rows = parse_tx(txt, code)
    df = pd.DataFrame(rows).set_index(pd.to_datetime([r["date"] for r in rows]))
    df = df[["open", "close", "high", "low", "vol"]].sort_index()
    save(df, name)

# 2. 东财(curl) ARKK 周K (klt=102) —— urllib 被断连, 用 curl
print("拉取 ARKK 周K (curl)...")
url = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=107.ARKK"
       "&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57"
       f"&klt=102&fqt=1&beg=20100101&end={pd.Timestamp.now(tz='Asia/Shanghai'):%Y%m%d}&ut=fa5fd1943c7b386f172d6893dbfba10b")
def get_arkk():
    try:
        response = subprocess.run(["curl","-fsSL","--max-time","25","-A",UA["User-Agent"],url],
                                  capture_output=True,timeout=32,check=True)
        rows = [line.split(",")[:6] for line in json.loads(response.stdout)["data"]["klines"]]
        df = pd.DataFrame(rows, columns=["date","open","close","high","low","vol"])
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date").astype(float).sort_index()
        if len(df)<320:
            raise ValueError("ARKK 历史太短")
        return df
    except Exception as error:
        print("ARKK 主源暂不可用，核对备用日行情",type(error).__name__)
        src = "https://query1.finance.yahoo.com/v8/finance/chart/ARKK?interval=1d&range=2y"
        result = json.loads(http_get(src))["chart"]["result"][0]
        if result["meta"]["symbol"]!="ARKK" or result["meta"]["currency"]!="USD":
            raise ValueError("行情代码或币种错误")
        idx = pd.to_datetime(result["timestamp"],unit="s",utc=True).tz_convert("America/New_York")
        daily = pd.DataFrame(result["indicators"]["quote"][0],index=idx.tz_localize(None).normalize())
        daily["close"] = result["indicators"]["adjclose"][0]["adjclose"]
        daily = daily.dropna().sort_index()
        days = daily.index.to_series().groupby(daily.index.to_period("W-FRI")).last()
        df = daily.groupby(daily.index.to_period("W-FRI")).agg(
            {"open":"first","close":"last","high":"max","low":"min","volume":"sum"})
        df.index = pd.DatetimeIndex(days.values)
        return df.rename(columns={"volume":"vol"}).round(4)


arkk = get_arkk()
oldpath = os.path.join(B,"arkk_week.csv")
if os.path.exists(oldpath):
    old = pd.read_csv(oldpath,index_col=0,parse_dates=True)
    same = old.index.intersection(arkk.index)[-53:]
    err = (arkk.loc[same,"close"]/old.loc[same,"close"]-1).abs()
    if len(same)<30 or err.median()>.01 or err.max()>.05:
        raise ValueError("ARKK 两源历史差异过大，保留旧行情")
    print(f"ARKK 对齐 {len(same)} 周，最大差异 {err.max():.3%}")
    # 无论主备源都沿用已收盘历史，只替换旧的未完成周。
    cut = old.index[-1].to_period("W-FRI")
    arkk = pd.concat([old[old.index.to_period("W-FRI") < cut],arkk[arkk.index.to_period("W-FRI") >= cut]])
save(arkk,"arkk_week.csv")
print("周频数据全部就绪")
