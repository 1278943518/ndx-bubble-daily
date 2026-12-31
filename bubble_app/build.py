# -*- coding: utf-8 -*-
"""构建「定投量化策略」H5（动态加载版）

产出:
  1. data.json   —— 纯数据（美股周频/月频 + A股双读数 + meta 时间戳）
                    前端优先 fetch 此文件 → 云端自动化只更新它即可
  2. index.html  —— 首页：三张卡片（我的定投方案 / 美股温度计 / A股温度计）
  3. us.html     —— 美股温度计详情页
  4. cn.html     —— A股温度计详情页
  每个 html 内嵌一份**裁剪过的**快照作兜底（本地/离线/构建失败也可用）

数据源: bubble_out/scores_weekly.csv + scores_monthly.csv + cn_scores.json

⚠️ 改页面必须改 *.template.html，不要直接改 index.html（构建产物会被覆盖）。
⚠️ cn 节点向后兼容：cn_scores.json 不存在时，**保留 data.json 里已有的 cn**，
   绝不清空（否则某天 A股抓取失败会把手机上的 A股卡片清成空白）。
"""
import datetime
import json
import math
import os

import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
OUT = os.path.join(ROOT, "bubble_out")

JSON_PATH = os.path.join(BASE, "data.json")
CN_PATH = os.path.join(OUT, "cn_scores.json")

# 内嵌兜底的裁剪长度（data.json 仍是全量）
FB_WEEK, FB_MONTH, FB_CN = 320, 72, 320


def load_series(name):
    """读取 CSV，返回 [{d, ndx, total, s1..s6,s8, f5}, ...]（过滤非有限数值行）"""
    df = pd.read_csv(os.path.join(OUT, name), index_col=0)
    df.index = df.index.astype(str)
    recs = []
    for d, r in df.iterrows():
        try:
            vals = {"ndx": float(r["ndx"]), "total": float(r["total"])}
            for k in ["s1", "s2", "s3", "s4", "s5", "s6", "s8"]:
                vals[k] = float(r[k])
            vals["f5"] = float(r.get("f5_raw", 0) or 0)
        except (ValueError, TypeError):
            continue
        if not all(math.isfinite(v) for v in vals.values()):
            continue                       # 非法数值整行丢弃, 保证 JSON 合法
        rec = {"d": d, "ndx": round(vals["ndx"], 0), "total": round(vals["total"], 1),
               "f5": round(vals["f5"], 1)}
        for k in ["s1", "s2", "s3", "s4", "s5", "s6", "s8"]:
            rec[k] = round(vals[k], 1)
        recs.append(rec)
    return recs


def load_cn():
    """读 A股模块产物；缺失则回退到 data.json 里已有的 cn（返回 (cn, 来源)）。"""
    if os.path.exists(CN_PATH):
        with open(CN_PATH, "r", encoding="utf-8") as f:
            cn = json.load(f)
        if cn.get("records"):
            return cn, "cn_scores.json"
    if os.path.exists(JSON_PATH):
        with open(JSON_PATH, "r", encoding="utf-8") as f:
            old = json.load(f)
        if old.get("cn", {}).get("records"):
            return old["cn"], "沿用 data.json 旧 cn"
    return None, "无"


def write(tpl, out_name, payload):
    tpl_path = os.path.join(BASE, tpl)
    out_path = os.path.join(BASE, out_name)
    with open(tpl_path, "r", encoding="utf-8") as f:
        html = f.read()
    assert "__DATA__" in html, f"{tpl} 缺少 __DATA__ 占位符"
    with open(os.path.join(BASE,"strategy.js"),encoding="utf8") as js:
        html = html.replace("__GUIDE__",js.read())
    html = html.replace("__DATA__", payload.replace("</", "<" + chr(92) + "/"))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return len(html)


def evidence(week,cn):
    """Condition outcomes on the signal at i. Entry i+1, exit i+53."""
    import statistics
    import bisect
    out={}
    def calculate(rows,field,price,begin,bounds):
        rows=[r for r in rows if r["d"]>=begin]
        scores=[r[field] for r in rows]
        prices=[r[price] for r in rows]
        if not all(math.isfinite(x) and x>0 for x in prices):
            raise ValueError("行情缺失 "+price)
        groups=[[] for _ in range(len(bounds)+1)]
        for i in range(len(rows)-53):
            cost=prices[i+1]
            group=bisect.bisect_right(bounds,scores[i])
            groups[group].append((rows[i]["d"],100*(prices[i+53]/cost-1),min(prices[i+2:i+54])<=cost*.9))
        def stats(rows):
            if not rows:return None
            return dict(n=len(rows),years=len(set(t[0][:4] for t in rows)),median=round(statistics.median(r[1] for r in rows),1),
                        loss=round(sum(r[2] for r in rows)*100/len(rows),1))
        cases=sum(groups,[])
        def sample(start):
            def take(g):return stats([x for x in g if x[0]>=start])
            return dict(all=take(cases),groups=[take(g) for g in groups])
        return dict(asof=rows[-1]["d"],last=rows[-54]["d"],score=scores[-1],bounds=bounds,
                    full=sample(begin),recent=sample("2021-01-01"))
    data=pd.read_csv(os.path.join(OUT,"scores_weekly.csv"),index_col=0)
    aligned=[dict(d=r["d"],total=r["total"],ndx=float(data.at[r["d"],"ndx"]),inx=float(data.at[r["d"],"inx"])) for r in week]
    for sym in ("ndx","inx"):
        out[sym]=calculate(aligned,"total",sym,"2010-01-01",[45,55,70])
    if cn["meta"].get("totalReturn"):
        out["val"]=calculate(cn["records"],"val","pxValTr","2014-01-01",[30,40,50,70])
    out["mkt"]=calculate(cn["records"],"mkt","pxAll","2014-01-01",[40,70])
    return out



def main():
    if os.path.basename(BASE) == "ndx_site" and not os.path.isdir(OUT):
        raise SystemExit("请在同级 ndx-bubble-daily 中运行 python bubble_app/build.py，按发布说明同步至 ndx_site。")
    week = load_series("scores_weekly.csv")
    month = load_series("scores_monthly.csv")
    cn, cn_src = load_cn()

    now_bj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    meta = {"updated": now_bj.strftime("%Y-%m-%d %H:%M"),
            "asof": week[-1]["d"] if week else None}
    with open(os.path.join(OUT,"us_status.json"), encoding="utf8") as f:
        us = json.load(f)
    if not week or not month or not cn or us.get("asof") != meta["asof"]:
        raise ValueError("周、月、A 股数据不完整或缓存版本不匹配")
    if us.get("version")!=4:
        raise ValueError("需先运行新版周评分")
    meta.update(schema=5, us=us, evidence=evidence(week,cn))
    if cn_src != "cn_scores.json" or os.environ.get("CN_REFRESH_FAILED")=="1":
        cn["meta"].update(source="cache",quality={"ok":False,"reasons":["数据更新未完成"]})
    if cn:
        meta["cnAsof"] = cn.get("meta", {}).get("asof")
        meta["cnUpdated"] = cn.get("meta", {}).get("updated")

    data = {"week": week, "month": month, "meta": meta}
    if cn:
        data["cn"] = cn
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    assert "NaN" not in payload and "Infinity" not in payload, "payload 含非法数值!"

    # 1) data.json —— 全量，运行时数据源
    with open(JSON_PATH, "w", encoding="utf-8") as f:
        f.write(payload)

    # 2) 三个页面，各自内嵌裁剪过的兜底快照
    def fb(w=FB_WEEK, m=FB_MONTH, c=FB_CN):
        d = {"week": week[-w:], "month": month[-m:], "meta": meta}
        if cn:
            d["cn"] = {"records": cn["records"][-c:], "meta": cn.get("meta", {})}
        return json.dumps(d, ensure_ascii=False, separators=(",", ":"))

    n_home = write("index.template.html", "index.html", fb())
    n_us = write("us.template.html","us.html",payload)
    n_cn = write("cn.template.html","cn.html",payload)
    for name in ["plan.html","plan-v16.html"]:
        write("plan.template.html",name,fb())
    print(f"week : {len(week)} 条, 最新 {week[-1]['d']} total={week[-1]['total']} "
          f"ndx={week[-1]['ndx']}")
    print(f"month: {len(month)} 条, 最新 {month[-1]['d']} total={month[-1]['total']}")
    if cn:
        r = cn["records"][-1]
        print(f"cn   : {len(cn['records'])} 条, 最新 {r['d']} "
              f"市场={r['mkt']} 价值={r['val']}　(来源: {cn_src})")
    else:
        print(f"cn   : 缺失（{cn_src}）→ data.json 不含 cn 节点")
    print(f"data.json   {os.path.getsize(JSON_PATH)/1024:.0f} KB  "
          f"(updated={meta['updated']}, asof={meta['asof']})")
    for n, s in (("index.html", n_home), ("us.html", n_us), ("cn.html", n_cn)):
        print(f"{n:<12}{s/1024:.0f} KB")


if __name__ == "__main__":
    main()
