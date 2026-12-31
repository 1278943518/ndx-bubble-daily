// 共用逻辑由 build.py 内嵌，首页、方案、A 股页使用相同设置与数据版本。
const Guide = (() => {
  const cache = "ndx_data_best_v5", modeKey = "ndx_mode_v3";
  const plans = {
    base: ["基准定投", [1,1,1,1,1]],
    mild: ["红利低波温和调额", [1.5,1.25,1,.75,.5]],
    legacy: ["旧版双项联动", [2,1.5,1,.5,0]]
  };
  const bounds = [30,40,50,70], zones = ["低位","偏低","中性","偏高","警戒"];
  const assets = ["纳斯达克 100","标普 500","A股红利低波","A股自由现金流"];
  const weights = [30,30,20,20];
  const el = id => document.getElementById(id);
  const read = key => { try { return localStorage.getItem(key); } catch(e){return null;} };
  const save = (key,value) => { try { localStorage.setItem(key,value); } catch(e){} };
  const strDate = s => /^\d{4}-\d{2}-\d{2}$/.test(s || "") && Number.isFinite(Date.parse(s));
  const today = () => new Date(Date.now()+28800000).toISOString().slice(0,10);
  const days = (a,b) => (Date.parse(a)-Date.parse(b))/86400000;
  const fmt = x => x == null ? "—" : "¥"+Math.round(x).toLocaleString("zh-CN");
  const pick = s => Object.prototype.hasOwnProperty.call(plans,s) ? s : "base";
  let mode = pick(read(modeKey));
  const zone = x => bounds.filter(n=>x>=n).length;
  function status(data, day=today()){
    const c=data?.cn, last=c?.records?.[c.records.length-1], meta=c?.meta, q=meta?.quality;
    let error="";
    if(data?.meta?.schema!==5 || !last || !Number.isFinite(last.val) || last.val<0 || last.val>100)
      error="缺少有效的新版读数";
    else if(meta?.source!=="live" || q?.ok!==true || !meta.totalReturn)
      error="本次数据来自缓存或未通过完整性检查";
    else if(!strDate(last.d) || !strDate(q.tradeDate) || meta.asof!==last.d ||
        new Date(last.d).getUTCDay()!==5 || days(last.d,q.tradeDate)<0 || days(last.d,q.tradeDate)>4 ||
        !["px_all","amt_all","pe_all","px_val","amt_val","pe_val","px_valtr","margin"].every(k=>q.dates?.[k]===q.tradeDate))
      error="实际交易日与周读数未对齐";
    else if(days(day,last.d)<1 || days(day,last.d)>7 || days(day,q.tradeDate)>10)
      error="最新完整周尚未更新";
    if(error) return {ok:false, error, mode};
    const i=zone(last.val);
    return {ok:true,d:last.d,trade:q.tradeDate,raw:meta.rawVal,val:last.val,zone:i,label:zones[i],mult:plans[mode][1][i],mode};
  }
  function compute(data,x){
    const a=status(data), value=Number.isFinite(+x)&&+x>0?+x:0;
    const rows=assets.map((name,i)=>{
      const linked = i===2 ? mode!=="base" : i===3 && mode==="legacy";
      const mult=linked?(a.ok?a.mult:null):1;
      const exact=value*weights[i]/2100;
      const act=mult==null?null:Math.round(exact*mult);
      return {name,p:weights[i],mult,linked,base:Math.round(exact),act,week:i>=2&&act!=null?act*5:null};
    });
    const total=rows.some(r=>r.act==null)?null:rows.reduce((s,r)=>s+r.act,0);
    const weekly=total==null?null:rows[2].week+rows[3].week;
    const delta=total==null?null:total-rows.reduce((s,r)=>s+r.base,0);
    return {a,rows,total,weekly,delta};
  }
  function summary(a){
    if(!a.ok) return a.error+"。暂停生成温度倍数，仅显示不依赖分数的基准金额。";
    const mult = mode==="legacy" ? "两项均 "+a.mult+"×" :
                  mode==="mild" ? "红利低波 "+a.mult+"× · 自由现金流 1×" : "各项 1×";
    return "价值温度 "+a.val.toFixed(1)+" · 固定档位 "+a.label+" · "+mult;
  }
  function describe(box,result){
    const {a,delta}=result;
    const note = mode==="legacy" ? "旧版使用代理信号，可能同时停投或需要额外预算。" :
      mode==="mild" ? "仅红利低波按分数调整，美股和自由现金流保持基准。" :
      "分数仅作观察，按目标比例计算新增投入。";
    box.replaceChildren();
    const strong=document.createElement("b");
    strong.textContent=summary(a);
    const info=document.createElement("div");
    info.textContent=(a.ok?"实际交易日 "+a.trade+"。":"")+note;
    box.append(strong,info);
    if(a.ok && Number.isFinite(a.raw) && zone(a.raw)!==a.zone){
      const warning=document.createElement("div");
      warning.textContent="估值口径会改变档位。未校正为 "+a.raw.toFixed(1)+" 分，调额前请核对 A 股页两档历史。";
      box.append(warning);
    }
    if(delta){
      const detail=document.createElement("div");
      detail.textContent=(delta>0?"较基准每周需额外 ":"较基准每周少投 ")+fmt(Math.abs(delta)*5)+
        (delta>0?"，请先核对可用预算。":"，余款去向请单独记录。");
      box.append(detail);
    }
    box.classList.toggle("guide-caution",!a.ok||mode==="legacy"||delta>0);
  }
  function bind(input,render){
    const sel=el("strategy");
    function restore(){
      const saved=read("pamt") ?? read("plan_amt");
      if(saved!==null && Number.isFinite(+saved) && +saved>=0) input.value=saved;
      mode=pick(read(modeKey));
      sel.value=mode;
      render();
    }
    sel.addEventListener("change",()=>{
      mode=pick(sel.value);
      save(modeKey,mode);
      render();
    });
    input.addEventListener("input",()=>{
      if(input.value!=="" && Number.isFinite(+input.value) && +input.value>=0){
        save("pamt",input.value);save("plan_amt",input.value);
      }
      render();
    });
    window.addEventListener("storage",e=>{if(["pamt","plan_amt",modeKey].includes(e.key))restore();});
    window.addEventListener("pageshow",e=>{if(e.persisted)restore();});
    restore();
  }
  function evidence(data,isCN,ok){
    const box=el("outcomes"),meta=data.meta.evidence;
    const signed=v=>(v>0?"+":"")+v.toFixed(1)+"%";
    const keys=isCN?["val","mkt"]:["ndx","inx"];
    const labels={ndx:"纳指 100",inx:"标普 500",val:"红利低波",mkt:"中证全指"};
    const short=isCN?"2014":"2010";
    if(!meta || !keys.every(k=>meta[k])){box.textContent="缺少完整历史，暂不提供分档参考。";return;}
    const selected=box.querySelector("select")?.value||"full";
    const picker=document.createElement("select");
    picker.setAttribute("aria-label","历史样本起点");
    picker.add(new Option(short+" 年起","full"));
    picker.add(new Option("2021 年起","recent"));
    picker.value=selected;
    const head=document.createElement("div");
    head.className="ev-head";
    head.textContent="同档历史表现";
    head.append(picker);
    const rows=document.createElement("div");
    box.replaceChildren(head,rows);
    function render(){
      const mode=picker.value;
      const un=data.cn.meta.rawVal;
      const unstable=isCN && Number.isFinite(un) && zone(un)!==zone(meta.val.score);
      const advice=!ok?"数据待更新，仅供复盘。":isCN?
        unstable?"估值校正会改变红利低波分档。建议先核对估值，保留基准预算。":
        meta.val.score>=70?"红利低波处于高档。优先核对持仓占比，避免仅凭温度停投。":
        meta.val.score<40?"红利低波处于低档。先看是否低于目标配置，避免借钱加投。":"按原计划定投，检查配置是否偏离目标。":
        meta.ndx.score>=70?"美股热度较高。复核持仓是否超配，避免仅凭热度清仓。":
        meta.ndx.score<45?"美股热度偏低。仍可能继续下跌，优先按计划分批投入。":"美股按基准计划投入，接近分界时无需频繁调整。";
      let html='<div class="ev-hint">'+advice+'</div>';
      function row(key,score,trial){
        const series=meta[key], slice=series[mode];
        const b=series.bounds, i=b.filter(x=>score>=x).length;
        const band=i===0?"低于 "+b[0]:i===b.length?b[i-1]+" 及以上":b[i-1]+" 至低于 "+b[i];
        const a=slice.groups[i],base=slice.all;
        let h='<div class="ev-item"><b>'+(trial?"未校正估值":labels[key])+'</b> · '+score.toFixed(1)+' 分　'+band;
        if(!a||!base)return h+'<p>此档暂无完整样本。</p></div>';
        h+='<div class="ev-grid"><span>52 周收益中位数<strong>'+signed(a.median)+'</strong>全部 '+signed(base.median)+'</span>'+
          '<span>途中跌幅 ≥10%<strong>'+a.loss.toFixed(1)+'%</strong>全部 '+base.loss.toFixed(1)+'%</span></div>'+
          '<small>'+a.n+' 个信号周，分布在 '+a.years+' 个年份'+(a.years<3||a.n<30?' · 样本集中，谨慎解读':'')+'</small></div>';
        return h;
      }
      for(const k of keys)html+=row(k,meta[k].score,false);
      if(unstable)html+='<details><summary>若按未校正的 '+un.toFixed(1)+' 分归档</summary>'+row("val",un,true)+'只改变当前分档，沿用原历史分组。</details>';
      html+='<div class="g-dim">信号截至 '+meta[keys[0]].last+'。下一周收盘买入，持有 52 个交易周。右列为期间周收盘较买入价下跌至少 10% 的历史占比。各周有重叠，不能视为独立预测。'+
        (isCN?'红利低波含分红再投，中证全指为价格指数。自由现金流缺少独立回测。':'两个价格指数共用美股温度，收益不含分红。')+'</div>';
      rows.innerHTML=html;
    }
    picker.onchange=render;
    render();
  }


  function valid(j){
    const d=j?.meta;
    const us=d?.us, last=j?.week?.[j.week.length-1];
    if (!us || us.asof!==d.asof || !Array.isArray(us.stale) || !us.dates || us.cape?.source!=="Shiller" || !us.debt ||
        !Array.isArray(us.pivots) || !us.pivots.every(k=>strDate(k.d) && strDate(k.at) &&
          k.at>k.d && k.at<=d.asof && ["high","low"].includes(k.kind) &&
          [k.sc,k.confirmScore,k.price,k.move].every(Number.isFinite) &&
          (k.after13===null || Number.isFinite(k.after13))) ||
        !["s1","s2","s3","s4","s5","s6","s8"].every(k=>Number.isFinite(last?.[k]) && last[k]>=0 && last[k]<=100))
      return false;
    for(const key of ["ndx","inx","val","mkt"]){
      if(key==="val" && !j.cn?.meta?.totalReturn)continue;
      const ev=d.evidence?.[key],cn=key==="val"||key==="mkt";
      if(!ev||ev.asof!==(cn?d.cnAsof:d.asof)||!strDate(ev.last)||!Array.isArray(ev.bounds)||
        ev.score!==(cn?j.cn?.records?.[j.cn.records.length-1]?.[key]:last.total)||
        !ev.bounds.every(Number.isFinite))return false;
      for(const part of [ev.full,ev.recent]){
        if(!Array.isArray(part?.groups)||part.groups.length!==ev.bounds.length+1||
          ![part.all,...part.groups].every(v=>v===null||[v.n,v.years,v.median,v.loss].every(Number.isFinite)))return false;
      }
    }
    const rate=us.rate;
    if(rate!==null && (!strDate(rate?.date) || ![rate?.lower,rate?.upper,rate?.effr].every(Number.isFinite) ||
        rate.lower>rate.upper || rate.effr< -2 || rate.effr>30 || rate.lower< -2 || rate.upper>30))
      return false;
    if (!["ndx","inx","arkk","vix","cape","margin"].every(k=>strDate(us.dates[k]) && us.dates[k]<=us.asof) ||
        !strDate(us.cape.through) || us.cape.month!==us.dates.cape.slice(0,7) || us.cape.month>=us.cape.through.slice(0,7) ||
        us.debt.scored?.month!==us.dates.margin.slice(0,7)) return false;
    return d?.schema===5 && d.us?.version===4 && strDate(d.asof) &&
      /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(d.updated) &&
      Array.isArray(j.week) && j.week.length>=26 && Array.isArray(j.month) && j.month.length>1 &&
      j.week[j.week.length-1].d===d.asof && Number.isFinite(j.week[j.week.length-1].total) &&
      Array.isArray(j.cn?.records) && j.cn.records.length>0 && strDate(j.cn.meta?.asof);
  }
  function better(a,b){
    if(!valid(b))return a;
    if(!a)return b;
    if(b.meta.asof<a.meta.asof || b.cn.meta.asof<a.cn.meta.asof)return a;
    return b.meta.updated>=a.meta.updated?b:a;
  }
  function seed(local){
    try{ return better(local,JSON.parse(read(cache))); }catch(e){return local;}
  }
  async function load(local){
    const sources=["data.json",
      "https://raw.githubusercontent.com/1278943518/ndx-bubble-daily/main/bubble_app/data.json?v="+today(),
      "https://cdn.jsdelivr.net/gh/1278943518/ndx-bubble-daily@main/bubble_app/data.json"];
    const items=await Promise.all(sources.map(async u=>{
      const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),5500);
      try {
        const res=await fetch(u,{cache:"no-store",signal:ctl.signal});
        return res.ok?await res.json():null;
      }catch(e){return null;}finally{clearTimeout(timer);}
    }));
    const newest=items.reduce(better,local);
    if(newest!==local)save(cache,JSON.stringify(newest));
    return newest;
  }
  function change13(w){
    if(!w || w.length<14)return null;
    const diff=w[w.length-14].total-w[w.length-1].total;
    return Number.isFinite(diff)?Math.round(diff*10)/10:null;
  }
  function watch(refresh){
    let last=Date.now(), day=today();
    const check=()=>{
      if(document.hidden)return;
      if(today()!==day || Date.now()-last>1800000){
        day=today();last=Date.now();
        if(!el("strategy"))mode=pick(read(modeKey));
        refresh();
      }
    };
    document.addEventListener("visibilitychange",check);
    window.addEventListener("pageshow",e=>{if(e.persisted){last=0;check();}});
    setInterval(check,60000);
  }
  return {evidence,watch,compute,status,bind,summary,describe,seed,load,change13,fmt,zone,today,days,valid};
})();
