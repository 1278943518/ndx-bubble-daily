"""离线回归检查。日更推送之前运行，不需要联网。"""
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from html.parser import HTMLParser

BASE = Path(__file__).resolve().parent

class Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        for key,value in attrs:
            if key not in ("href","src") or not value:
                continue
            parsed=urlsplit(value)
            if parsed.scheme or parsed.netloc or not parsed.path:
                continue
            assert (BASE/parsed.path).exists(), "本地引用缺失 "+value

def check():
    d = json.loads((BASE/"data.json").read_text(encoding="utf8"))
    assert d["meta"]["schema"] == 5 and d["meta"]["us"]["version"] == 4
    assert d["meta"]["us"]["flow"] == "neutral"
    assert len(d["week"]) >= 520 and len(d["cn"]["records"]) >= 520
    assert d["week"][-1] == d["month"][-1]
    assert d["week"][-1]["d"] == d["meta"]["asof"] == d["meta"]["us"]["asof"]
    last_by_month = {}
    for r in d["week"]:
        assert r["s6"] == 50 and r["s5"] >= 50
        total = sum(r["s"+str(i)]*w for i,w in enumerate([20,12,10,18,10,15,0,15],1) if w)/100
        assert 0<=r["total"]<=100 and abs(total-r["total"])<=.10001, r["d"]
        last_by_month[r["d"][:7]] = r
    assert d["month"] == list(last_by_month.values())
    for key,ev in d["meta"]["evidence"].items():
        assert ev["last"]<ev["asof"]
        for sample in [ev["full"],ev["recent"]]:
            assert sample["all"]["n"]==sum(row["n"] for row in sample["groups"] if row)
            assert all(0<=row["loss"]<=100 for row in sample["groups"] if row)
    us=d["meta"]["us"]
    assert "s7" not in d["week"][-1] and "rate" in us
    assert us["cape"]["source"]=="Shiller" and us["cape"]["month"]<us["cape"]["through"][:7]
    if us["rate"]:
        r=us["rate"]
        assert -2<=r["effr"]<=30 and r["lower"]<=r["upper"]
    for key,days in (("cape",7),("margin",28)):
        import calendar
        first=date.fromisoformat(us["dates"][key])
        end=first.replace(day=calendar.monthrange(first.year,first.month)[1])
        assert (date.fromisoformat(us["asof"])-end).days>=days
    weeks={r["d"]:r for r in d["week"]}
    assert all((date.fromisoformat(b)-date.fromisoformat(a)).days in range(4,11)
               for a,b in zip(weeks,list(weeks)[1:]))
    prev=None
    for pt in us["pivots"]:
        assert pt["d"]<pt["at"]<=us["asof"] and (not prev or prev["kind"]!=pt["kind"])
        assert pt["sc"]==weeks[pt["d"]]["total"] and pt["confirmScore"]==weeks[pt["at"]]["total"]
        assert pt["move"]<=-10 if pt["kind"]=="high" else pt["move"]>=10
        prev=pt
    page=(BASE/"us.html").read_text(encoding="utf8")
    assert "利率宽松" not in page and "KEY_POINTS" not in page and "纽约联储" in page
    cn = d["cn"]
    for x in (d["week"],cn["records"]):
        ds = [date.fromisoformat(r["d"]) for r in x]
        assert ds == sorted(set(ds))
    for r in cn["records"]:
        total = r["est"]*.55+r["bkg"]*.30+r["crowd"]*.15
        assert 0<=r["val"]<=100 and abs(r["val"]-total)<=.10001
    cm = cn["meta"]
    assert cn["records"][-1]["d"] == cm["asof"] == d["meta"]["cnAsof"]
    q = cm.get("quality",{})
    if q.get("ok"):
        assert cm["source"]=="live" and cm["totalReturn"]
        assert len(q["dates"]) == 8 and set(q["dates"].values()) == {q["tradeDate"]}
        assert len(cm["fixed"])==5
        assert sum(row["n"] for row in cm["fixed"]) == len([r for r in cn["records"] if r["d"] >= "2014-01-01"])-53
    else:
        print("::warning::A 股数据未通过校验，仅保留基准与历史展示")
    for name in ["index","us","cn","plan","plan-v16"]:
        page = (BASE/(name+".html")).read_text(encoding="utf8")
        assert "__DATA__" not in page and "__GUIDE__" not in page
        assert page.count("const Guide =") == 1 and "ndx_data_best_v5" in page
        assert "顶部拐点预警" not in page
        Links().feed(page)
    assert (BASE/"plan-v16.html").read_bytes()==(BASE/"plan.html").read_bytes()
    print("v5 validated",len(d["week"]),len(d["month"]),len(cn["records"]),q.get("ok"))

if __name__ == "__main__":
    check()
