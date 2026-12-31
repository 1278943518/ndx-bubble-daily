# -*- coding: utf-8 -*-
"""周评分 v4。已结束周计分，纽约联储快照独立更新；资金流中性占位。"""
import json, datetime
import pandas as pd, numpy as np, os

B = "bubble_data"
os.makedirs("bubble_out", exist_ok=True)

def load(name, idxcol=0):
    return pd.read_csv(f"{B}/{name}", index_col=idxcol, parse_dates=True)

# ============ 1. 数据装载 (周频) ============
ndx = load("ndx_week.csv")["close"]
inx = load("inx_week.csv")["close"]
arkk = load("arkk_week.csv")["close"]
vix = load("vix_daily.csv")["close"]
cape = load("shiller_cape.csv")["cape"]
margin = load("margin_month.csv")["debit"]

today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).date()
cutoff = pd.Timestamp(today) - pd.Timedelta(days=((today.weekday()-4)%7 or 7))
ndx = ndx[ndx.index.to_period("W-FRI") <= cutoff.to_period("W-FRI")].dropna()
# 腾讯历史缺两周。仅在缺失时补入 Nasdaq 经 FRED 发布的周五收盘价。
# https://fred.stlouisfed.org/data/NASDAQ100.txt  不生成 OHLC 或成交量。
for day,close in [("2021-05-14",13393.12),("2021-05-21",13411.74)]:
    ts=pd.Timestamp(day)
    if ndx.index.min()<ts<ndx.index.max() and ts.to_period("W-FRI") not in ndx.index.to_period("W-FRI"):
        ndx.loc[ts]=close
ndx=ndx.sort_index()
if not ndx.index.to_period("W-FRI").equals(pd.period_range(ndx.index.min(),ndx.index.max(),freq="W-FRI")):
    raise ValueError("纳指周行情缺周或同周重复，请核对源数据")
if len(ndx) < 520 or not ndx.index.is_monotonic_increasing or not ndx.index.is_unique:
    raise ValueError("纳指周数据不完整")
# 周五休市时使用本周最后一个收盘价。
df = pd.DataFrame(index=ndx.index)
df["ndx"] = ndx
df["inx"] = inx.reindex(df.index,method="ffill")
df["arkk"] = arkk.reindex(df.index,method="ffill")
vix_w = vix.dropna().groupby(vix.dropna().index.to_period("W-FRI")).mean()
df["vix"] = vix_w.reindex(df.index.to_period("W-FRI")).to_numpy()

def as_published(s, days):
    # 月标记转月末并增加保守等待期，绝不按月初直接填入。
    lag = s.dropna().copy()
    lag.index = lag.index + pd.offsets.MonthEnd(0) + pd.Timedelta(days=days)
    lag = lag[~lag.index.duplicated(keep="last")]
    return lag.reindex(df.index, method="ffill", tolerance=pd.Timedelta(days=62))

def rank_months(s,window):
    # 月度指标每月只投一票，分母不含当月。早期融资史不足十年时，至少五年。
    f=s.dropna()
    return f.rolling(window+1,min_periods=min(window,60)+1).apply(
        lambda v: (v[:-1] < v[-1]).mean()*100,raw=True)

# 席勒原表末月可能只是暂估，需下一月记录佐证本月已结束。
cape_stamp=cape.index.max()
cape_rows=cape[(cape.index.day==1)&cape.notna()]
cape=cape_rows[cape_rows.index.to_period("M") < cape_stamp.to_period("M")]
for series in (cape,margin):
    if not series.index.to_period("M").equals(pd.period_range(series.index.min(),series.index.max(),freq="M")) or not series.between(0.001,1e10).all():
        raise ValueError("月度序列异常")
margin_yoy=(margin / margin.shift(12) - 1)*100
df["cape"] = as_published(cape,7)
df["margin_lag"] = as_published(margin,28)
df["margin_yoy"] = as_published(margin_yoy,28)
df["F1_cape"] = df["cape"]
# 特征2: 预期继续上涨 = 52周动量
df["mom52"] = df["ndx"] / df["ndx"].shift(52) - 1
df["F3_vix"] = df["vix"]
# 特征5: 投机狂热 = ARKK/NDX 相对52周动量 (v2.3 正名, 见月频版注释)
df["arkk_ndx_mom"] = (df["arkk"] / df["arkk"].shift(52) - 1) - (df["ndx"] / df["ndx"].shift(52) - 1)
# 暂不使用口径错位的旧 ICI 文件。既不改动历史种子，也不把其他因子放大。
df["ici_anom"] = np.nan
# 特征8: 科技泡沫 = NDX/INX 相对156周收益 (v2.3: 52周→156周, 修复成长泡沫漏报)
df["rel_mom156"] = (df["ndx"] / df["ndx"].shift(156) - 1) - (df["inx"] / df["inx"].shift(156) - 1)

# ============ 3. 打分: 滚动520周分位 (10年) ============
def calc_pct(s, window=520, min_p=52):
    vals = s.values.astype(float)
    n = len(vals)
    out = np.full(n, np.nan)
    for i in range(n):
        v = vals[i]
        if np.isnan(v):
            out[i] = 50.0          # 数据不足(如ARKK早期)时给中性分, 避免NaN污染总分
            continue
        start = max(0, i - window)
        hist = vals[start:i]
        hist = hist[~np.isnan(hist)]
        out[i] = 50.0 if len(hist) < min_p else (hist < v).mean() * 100
    return pd.Series(out, index=s.index)

f1 = as_published(rank_months(cape,360),7).fillna(50)  # 过去30年月度 CAPE
f2 = calc_pct(df["mom52"])                          # 预期: 动量高分位 → 高分
f3 = 100 - calc_pct(df["F3_vix"])                   # 情绪: VIX 低分位 → 高分
f4 = as_published(rank_months(margin_yoy,120),28).fillna(50)  # 过去10年融资同比
f5_raw = calc_pct(df["arkk_ndx_mom"])               # 投机: 相对动量高分位
f5 = np.maximum(f5_raw, 50)                         # 修复: 单向加分但刻度一致(50=中性)
f6 = pd.Series(50., index=df.index)  # 资金流源停用，保留中性贡献
f8 = calc_pct(df["rel_mom156"])                      # 科技: 相对动量(156周)高分位

df["s1"] = f1; df["s2"] = f2; df["s3"] = f3; df["s4"] = f4
df["s5"] = f5; df["s6"] = f6; df["s8"] = f8
df["f5_raw"] = f5_raw

# ============ 4. 总分 ============
W = {"s1": 0.20, "s2": 0.12, "s3": 0.10, "s4": 0.18, "s5": 0.10, "s6": 0.15, "s8": 0.15}
assert abs(sum(W.values()) - 1.0) < 1e-9
df["total"] = sum(df[k] * w for k, w in W.items())

df = df[df.index >= "2003-01-01"]

# 月频视图与周频同源，取每月最后一个已结束周，不再展示过时的另一套算法。
month = df.groupby(df.index.to_period("M")).tail(1)
def last_day(s):
    vals = s.loc[:df.index[-1]].dropna()
    return str(vals.index[-1].date()) if len(vals) else None

def applied(s,lag):
    available = s.loc[s.index+pd.offsets.MonthEnd(0)+pd.Timedelta(days=lag)<=df.index[-1]]
    return last_day(available)

dates = dict(ndx=last_day(ndx),inx=last_day(inx),arkk=last_day(arkk),vix=last_day(vix),
             cape=applied(cape,7),margin=applied(margin,28))
stale=[]
for k,limit in {"ndx":10,"inx":10,"arkk":10,"vix":10}.items():
    missing_week = k in ("ndx","inx","arkk","vix") and dates[k] and pd.Timestamp(dates[k]).to_period("W-FRI") < cutoff.to_period("W-FRI")
    if missing_week or not dates[k] or (today - pd.Timestamp(dates[k]).date()).days>limit:
        stale.append(k)
for key,col in [("cape","cape"),("margin","margin_lag"),("vix","vix")]:
    if pd.isna(df[col].iat[-1]) and key not in stale:
        stale.append(key)
def rate_info():
    path=os.path.join(B,"nyfed_effr.csv")
    if not os.path.exists(path):
        return None
    try:
        r=load("nyfed_effr.csv").sort_index()
        if (len(r)<2 or not r.index.is_unique or r.index[-1].date()>today or
            not r.effr.between(-2,30).all() or not r.lower.between(-2,30).all() or
            not (r.upper-r.lower).between(0,3).all()):
            raise ValueError("纽约联储快照异常")
        x=r.iloc[-1]
        result=dict(date=str(x.name.date()),effr=float(x.effr),lower=float(x.lower),
                    upper=float(x.upper),start=str(r.index[0].date()),change=None)
        delta=r[["lower","upper"]].diff().dropna()
        moves=delta[(delta.lower!=0)|(delta.upper!=0)]
        if len(moves):
            step=moves.iloc[-1]
            if r.index.to_series().diff().at[step.name] <= pd.Timedelta(days=5):
                result["change"]=dict(date=str(step.name.date()),lowBp=round(step.lower*100,2),
                                      highBp=round(step.upper*100,2))
        return result
    except Exception as exc:
        print("::warning::纽约联储快照不可用",str(exc)[:100])
        return None

def pivots(frame):
    # NDX 周收盘反向移动满 10% 时才确认前一个极值。未确认尾段绝不标为顶或底。
    points=[]
    prices=frame.ndx.to_numpy()
    dates=frame.index
    hi=lo=trend=0
    def emit(kind,k,i):
        points.append({"kind":kind,"d":str(dates[k].date()),"at":str(dates[i].date()),
                       "price":round(float(prices[k]),2),"sc":round(float(frame.total.iloc[k]),1),
                       "confirmScore":round(float(frame.total.iloc[i]),1),
                       "move":round(float(prices[i]/prices[k]-1)*100,2),
                       "after13":round(float(prices[i+13]/prices[i]-1)*100,2) if i+13<len(frame) else None})
    for i,p in enumerate(prices):
        if p>prices[hi]: hi=i
        if p<prices[lo]: lo=i
        if trend>=0 and p<=prices[hi]*.90:
            if hi>0: emit("high",hi,i)
            trend=-1
            lo=i
        elif trend<=0 and p>=prices[lo]*1.10-1e-9:
            if lo>0: emit("low",lo,i)
            trend=1
            hi=i
    return points

def num(x):
    return round(float(x),5) if pd.notna(x) and np.isfinite(x) else None

def debt_row(date):
    if not date: return None
    key=pd.Timestamp(date)
    return dict(month=date[:7],millionUSD=num(margin.at[key]),yoy=num(margin_yoy.at[key]),
                mom=num(margin.pct_change(fill_method=None).at[key]*100))

asof=df.index[-1]
last_cape=dates["cape"]
cape_info=dict(source="Shiller",month=last_cape[:7] if last_cape else None,ratio=num(df.cape.iloc[-1]),
               through=str(cape_stamp.date()),pending=None)
if cape_rows.index[-1]+pd.offsets.MonthEnd(0)+pd.Timedelta(days=7)<=asof and cape_rows.index[-1]>cape.index[-1]:
    cape_info["pending"]=str(cape_rows.index[-1].date())[:7]
# 异常长的滞后单独报警。估值缓存尚无下月记录时明确标为暂估。
for k,lag in (("margin",28),("cape",7)):
    due=(asof-pd.Timedelta(days=lag))+pd.offsets.MonthEnd(0)
    if due>asof-pd.Timedelta(days=lag): due-=pd.offsets.MonthEnd(1)
    if (not dates[k] or pd.Timestamp(dates[k]).to_period("M")<due.to_period("M")) and k not in stale:
        stale.append(k)
current_debt=margin[margin.index+pd.offsets.MonthEnd(0)<pd.Timestamp(today)]
meta = {"version":4,"asof":dates["ndx"],"dates":dates,"stale":stale,"flow":"neutral",
        "rate":rate_info(),"cape":cape_info,"debt":{"scored":debt_row(dates["margin"]),
        "latest":debt_row(str(current_debt.index[-1].date())) if len(current_debt) else None},
        "pivots":pivots(df)}
for frame,name in [(df,"weekly"),(month,"monthly")]:
    path = f"bubble_out/scores_{name}.csv"
    frame.to_csv(path+".tmp")
    os.replace(path+".tmp",path)
with open("bubble_out/us_status.json","w",encoding="utf8") as fp:
    json.dump(meta,fp,ensure_ascii=False)
print("周数",len(df),"月数",len(month),"最新总分",round(df.total.iat[-1],1),"待核对",stale,"拐点",len(meta["pivots"]))
