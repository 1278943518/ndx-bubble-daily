"""独立刷新各来源。校验通过后替换，失败保留已验证历史并记录日志。"""
from pathlib import Path
import subprocess
import openpyxl
import json, urllib.request, csv, io, datetime, ssl
import pandas as pd

OUT = "bubble_data"
import os
os.makedirs(OUT, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"}

def http_get(url, headers=None, timeout=25, retries=3):
    ctx = ssl.create_default_context()
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                return r.read()
        except Exception as e:
            last = e
            print(f"  retry {i+1}/{retries} {url[:60]}... {e}")
    resp = subprocess.run(["curl","-fsSL","--max-time","22","-A",UA["User-Agent"],url],
                          capture_output=True,timeout=27)
    if resp.returncode==0 and resp.stdout:
        return resp.stdout
    raise last

# ---------- 1. 腾讯月K ----------
def fetch_tencent(code):
    url = f"https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get?param={code},month,,,1200,qfq"
    d = json.loads(http_get(url))
    rows = d["data"][code]["month"]
    out = []
    for r in rows:
        # [日期, 开, 收, 高, 低, 成交量, ...]
        out.append({"date": r[0], "open": float(r[1]), "close": float(r[2]),
                    "high": float(r[3]), "low": float(r[4]), "vol": float(r[5])})
    df = pd.DataFrame(out)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    return df


def persist(name, frame, minimum=50):
    path = Path(OUT) / (name+".csv")
    frame = frame.sort_index()
    frame = frame[~frame.index.duplicated(keep="last")]
    if len(frame) < minimum or frame.index.hasnans:
        raise ValueError("记录不完整")
    if path.exists():
        prev = pd.read_csv(path, index_col=0, parse_dates=True)
        if frame.index.max() < prev.index.max() or len(frame) < .95*len(prev):
            raise ValueError("上游日期回退或历史大幅缩短")
    tmp = path.with_suffix(".tmp")
    frame.to_csv(tmp)
    os.replace(tmp,path)
    print(name,len(frame),frame.index[-1].date())


def refresh_vix():
    vix_raw = http_get("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv", timeout=30)
    vix_txt = vix_raw.decode("utf-8")
    rows = list(csv.reader(io.StringIO(vix_txt)))
    vix = pd.DataFrame(rows[1:], columns=["date", "open", "high", "low", "close"])
    vix["date"] = pd.to_datetime(vix["date"], format="%m/%d/%Y")
    vix["close"] = pd.to_numeric(vix["close"], errors="coerce")
    vix = vix.dropna(subset=["close"]).set_index("date")["close"].sort_index()
    persist("vix_daily", vix, 3000)


def refresh_cape():
    # 原作者网站的附件地址会更新。限定来源与文件名，读取 Data 表中的标准 CAPE。
    import html,re,xlrd
    index=http_get("https://shillerdata.com/",timeout=18,retries=2).decode("utf-8","replace")
    url=re.search(r'href=["\x27]((?:https:)?//img1\.wsimg\.com/[^"\x27\s]+/ie_data\.xls(?:\?[^"\x27\s]*)?)["\x27]',index,re.I)
    if not url:
        raise ValueError("Shiller 下载地址已变更")
    url=html.unescape(url.group(1))
    if url.startswith("//"):
        url="https:"+url
    book=xlrd.open_workbook(file_contents=http_get(url,timeout=22,retries=2))
    sheet=book.sheet_by_name("Data")
    hdr=next(i for i in range(20) if sheet.cell_value(i,0)=="Date" and "CAPE" in sheet.row_values(i))
    col=sheet.row_values(hdr).index("CAPE")
    values={}
    for i in range(hdr+1,sheet.nrows):
        raw,ratio=sheet.cell_value(i,0),sheet.cell_value(i,col)
        if not isinstance(raw,(float,int)) or raw<1881 or not isinstance(ratio,(float,int)):
            continue
        year,month=divmod(round(raw*100),100)  # 2026.1 表示 10 月
        day=pd.Timestamp(year=year,month=month,day=1)
        if day in values:
            raise ValueError("Shiller 月份重复")
        values[day]=ratio
    cape=pd.Series(values,name="cape").sort_index()
    cape.index.name="date"
    if (not cape.between(1,200).all() or
        not cape.index.to_period("M").equals(pd.period_range(cape.index.min(),cape.index.max(),freq="M")) or
        cape.index.max().date()>datetime.date.today()+datetime.timedelta(days=1)):
        raise ValueError("Shiller 月份缺失、日期超前或数值异常")
    persist("shiller_cape",cape,1500)

def refresh_effr():
    # 同一业务日的纽约联储 EFFR 与目标区间。区间调整按生效日期记录。
    url="https://markets.newyorkfed.org/api/rates/unsecured/effr/last/100.json"
    rows=json.loads(http_get(url, timeout=12, retries=2))["refRates"]
    rates=pd.DataFrame([r for r in rows if r.get("type")=="EFFR"])
    rates.index=pd.to_datetime(rates.effectiveDate, format="%Y-%m-%d")
    rates=rates[["percentRate","targetRateFrom","targetRateTo"]].astype(float).sort_index()
    rates.columns=["effr","lower","upper"]
    rates.index.name="date"
    if (not rates.index.is_unique or rates.isna().any().any() or
        not rates.effr.between(-2,30).all() or not rates.lower.between(-2,30).all() or
        not (rates.upper-rates.lower).between(0,3).all() or
        rates.index[-1].date()>datetime.datetime.now(datetime.timezone.utc).date() or
        rates.index.to_series().diff().max()>pd.Timedelta(days=7)):
        raise ValueError("纽约联储利率异常")
    persist("nyfed_effr",rates,90)

def refresh_margin():
    data = http_get("https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    rows = list(wb.active.iter_rows(values_only=True))
    wb.close()
    if "debit" not in str(rows[0][1]).lower():
        raise ValueError("FINRA 表头变更")
    values = {}
    for row in rows[1:]:
        if len(row)<2 or not row[0] or not row[1]:
            continue
        date = pd.to_datetime(str(row[0]),errors="coerce")
        if pd.isna(date):
            continue
        values[date.to_period("M").start_time] = float(str(row[1]).replace(",",""))
    series = pd.Series(values,name="debit").sort_index()
    series.index.name="date"
    if not series.index.to_period("M").equals(pd.period_range(series.index.min(),series.index.max(),freq="M")):
        raise ValueError("FINRA 数据断月")
    if (series.index[-1]+pd.offsets.MonthEnd(0)).date()>=datetime.datetime.now(datetime.timezone.utc).date():
        raise ValueError("FINRA 参考月未结束")
    if not (series > 0).all() or not .5 < series.iloc[-1]/series.iloc[-2] < 2:
        raise ValueError("FINRA 数值异常")
    persist("margin_month",series,240)


def refresh_fred(code, name):
    data = http_get("https://fred.stlouisfed.org/graph/fredgraph.csv?id="+code,timeout=10,retries=2)
    values = pd.read_csv(io.BytesIO(data), index_col=0,parse_dates=True)[code]
    values = pd.to_numeric(values,errors="coerce").dropna().rename("val")
    values.index.name="date"
    persist(name,values)


def refresh_fng():
    fg_raw = http_get("https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
                      headers={"Accept": "application/json", "Referer": "https://www.cnn.com/markets/fear-and-greed",
                               "Origin": "https://www.cnn.com",
                               "Cookie": "countryCode=US; isEU=false"}, timeout=30)
    fg = json.loads(fg_raw)
    hist = fg["fear_and_greed_historical"]["data"]
    fg_df = pd.DataFrame(hist)
    fg_df["x"] = pd.to_datetime(fg_df["x"], unit="ms")
    fg_df = fg_df.set_index("x").sort_index()
    persist("fng_daily",fg_df)


if __name__ == "__main__":
    # 旧 ICI 序列自 2020 起混用全部 ETF，永久隔离，不自动覆盖种子。
    for label, job in [
        ("FINRA",refresh_margin), ("CAPE",refresh_cape), ("VIX",refresh_vix),
        ("NY Fed EFFR",refresh_effr),
        ("T10Y2Y",lambda:refresh_fred("T10Y2Y","t10y2y_daily")),
        ("NDX-M",lambda:persist("ndx_month",fetch_tencent("usNDX"))),
        ("INX-M",lambda:persist("inx_month",fetch_tencent("usINX"))),
        ("FNG",refresh_fng)]:
        try:
            job()
        except Exception as e:
            print(f"::warning::{label} 更新失败，保留缓存：{e}")
