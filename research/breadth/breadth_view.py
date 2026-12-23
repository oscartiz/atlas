"""Create the offline instrument-transfer report using checked evidence only."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import json
from math import isclose
import sys

import breadth as b
import breadth_data as d
import breadth_depth
import breadth_execution
import breadth_score as score
from history import ROOT, BAR, DAY, canonical, digest, load, write
from residual_model import check

PAGE = ROOT/'reports'/'Breadth.html'
FIELDS = ('net','sharpe','drawdown','trades','expectancy','halt','fees','slippage',
          'funding','price_pnl','range_drawdown','volume','audit')


def weekly(points, rows, events, names):
    t0 = points[0]['asof']
    n = len(points)
    check(n in (52,104) and len(names)==8, 'Different assessment calendar')
    paths = {}
    for scenario,_,delay in d.CASES:
        table = rows[scenario]
        records = events[scenario]
        main = table[b.NAME]
        check(set(table)=={b.NAME,*b.REFS} and main['trace']==digest(records),'Different accounts or events')
        actions = [x for x in records if x['kind']=='signal']
        models = {}
        for name,r in table.items():
            series = r['curve']
            check([x['t'] for x in series]==[t0+DAY*i for i in range(7*n+1)] and series[0]['equity']==10000
                  and abs(r['net']*10000-series[-1]['equity']+10000)<1e-6
                  and abs(r['price_pnl']+r['funding']-r['fees']-r['slippage']-r['net']*10000)<1e-6
                  and abs(r['cash_ledger']['net_usd']-r['net']*10000)<1e-6
                  and abs(sum(x['net'] for x in r['assets'].values())-r['net']*10000)<1e-6,
                  'Unreconciled account')
            models[name] = dict(**{k:r[k] for k in FIELDS},
                                equity=[x['equity']-10000 for x in series[::7]],
                                components={c:r['assets'].get(c,{}).get('net',0.) for c in names})
        calls = []
        for i,(point,x) in enumerate(zip(points,actions,strict=True)):
            stamp = t0+7*i*DAY
            check(point['asof']==point['last_label']==stamp and x['t']==stamp+BAR*(1+delay)
                  and x['weights']==point['policies'][b.NAME] and x['id']==point['id']
                  and x['name']==b.NAME and set(point['inputs'])==set(names), 'Unmatched forecast')
            calls.append(dict(t=x['t'], veto=x['veto']))
        paths[scenario] = dict(accounts=models,calls=calls)
    votes = []
    for p in points:
        votes.append(dict(t=p['asof'],eligible=p['eligible'],down=p['down'],scale=p['scale'],
                          weights=p['policies'][b.NAME],id=p['id'],inputs=p['inputs']))
    return paths,votes


def assemble(r, bundle, names, samples):
    paths,votes = weekly(bundle['signals'],r['rows'],bundle['events'],names)
    timing = [x['sharpe'] for x in r['timing']]
    check(len(timing)==max(1,r['forecast_audit']['liquid']) and isclose(timing[0],r['rows']['Base'][b.NAME]['sharpe']),
          'Wrong timing comparison')
    return dict(paths=paths,votes=votes,model=b.NAME,controls=list(b.REFS),names=list(names),
                status=r['phase'],checks=r['forecast_audit'],gates=r['checks'],
                tests=r['tests'],blocks=r['blocks'],omitted={c:x['net'] for c,x in r['omissions'].items()},
                timing=timing,books=samples,approved_for_trading=False)


def snapshot():
    meta = score.locked()
    raw,proof = d.read()
    document = json.loads(d.RESULT.read_text())
    bundle = load(d.EVENTS)
    r = document['result']
    check(r['phase']!='incomplete','No chart is available without a complete price and funding window')
    check(document['lock']==meta['id'] and document['amendment']==meta['amendment']
          and document['earlier']==digest(json.loads(score.KNOWN.read_text()))
          and r['phase'] in ('diagnostic','scored') and r['protocol']==proof['plan']
          and r['source']==digest(raw) and digest(bundle)==r['decisions']
          and r['approved_for_trading'] is False and r['paper_hours']==0,
          'Results not bound to the study')
    data = score.markets(raw,proof['complete'],'signed')
    signals,audit = score.signal_calendar(data)
    check(digest(data)==r['market'] and audit==r['forecast_audit'] and
          list(signals.values())==bundle['signals'],'Changed weekly calendar')
    verdict = score.assess(r['rows'],r['omissions'],proof['valid'])
    check(all(r[k]==v for k,v in verdict.items()),'Changed gate decision')
    observer = breadth_depth.monitor()
    result = observer.summarize(load(observer.SAMPLES))
    check(json.loads(observer.RESULT.read_text())==result, 'Changed public quotes')
    books = dict(start=result['started'],end=result['finished'],rounds=result['rounds'],
                 sizes={k:{c:[x['usable'],x['within_delay'],x['median_round_trip_bp']] for c,x in rows.items()}
                        for k,rows in result['observations'].items()})
    execution = json.loads(breadth_execution.RESULT.read_text())
    check(execution==breadth_execution.assess(), 'Changed execution assumptions')
    details = {}
    for label,row in execution['cases'].items():
        cap=row['capacity']
        details[label]=dict(**{k:cap[k] for k in ('weeks','baskets','whole','never','every','attempts','passed')},
                            prices=row['prices'],
                            samples={str(w['t']):dict(count=w['passed'],orders=len(w['amounts'])) for w in cap['history']})
    return dict(assemble(r,bundle,d.FRESH,books),execution=details,exceptions=len(proof['conflicts']))


def render(display):
    return HTML.replace('/*PAYLOAD*/null',canonical(display).replace('<',r'\u003c'))


HTML = r"""
<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Atlas · When most markets fall</title>
<style>
*{box-sizing:border-box}
:root{--ink:#172d37;--quiet:#526973;--line:#d9e2e4;--green:#00765f;--red:#ae4538;--blue:#435aaf;--soft:#f1f5f6}
body{margin:0;background:#f2f5f5;color:var(--ink);font:15px/1.48 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
h1,h2,h3,p,dl,dt,dd{margin:0}
a{color:inherit;text-underline-offset:3px}
button,input,select{font:inherit;color:inherit}
button,select{cursor:pointer}
button:disabled{opacity:.4;cursor:default}
button:focus-visible,a:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #4d86ed;outline-offset:3px}
nav{background:#142f38;color:white}
nav div,main{width:min(1170px,94%);margin:auto}
nav div,.row,.tabs,.legend,.step,.between{display:flex;align-items:center}
nav div,.between{justify-content:space-between;gap:15px;flex-wrap:wrap}
nav div{padding:16px 0;font-size:13px}
nav strong{font-size:17px;letter-spacing:-.03em}
nav i{display:inline-block;border:3px solid #86e8c3;transform:rotate(45deg);width:13px;height:13px;margin-right:9px}
nav span{color:#c0d0d2;margin-left:9px}
main{padding:30px 0 54px}
h1{letter-spacing:-.048em;font-size:clamp(30px,4.5vw,48px);line-height:1.14;font-weight:640}
h2{font-size:20px;letter-spacing:-.03em}
h3{font-size:15px}
.small,dt,small,footer{font-size:13px;color:var(--quiet)}
.label{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.09em}
header>p{max-width:870px;font-size:16px;margin-top:10px}
.tone{background:#f9e6df;color:#90392f;letter-spacing:.02em;border-radius:8px;padding:7px 11px;font-size:13px;font-weight:620}
.panel{background:white;border:1px solid var(--line);border-radius:15px;margin-top:18px;overflow:hidden}
.pad{padding:21px 24px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:15px;margin:22px 0}
.kpis div+div{border-left:1px solid var(--line);padding-left:24px}
.kpis b{display:block;font-size:clamp(22px,2.5vw,30px);letter-spacing:-.04em;font-weight:610}
.tabs{background:#edf1f3;padding:3px;gap:2px;border-radius:9px;flex-wrap:wrap}
.tabs button,.step button{font-size:13px;font-weight:550;border:0;background:transparent;padding:7px 12px;border-radius:7px}
.tabs button[aria-pressed=true]{background:white;box-shadow:0 1px 3px #0a1d2620}
.legend{gap:10px 20px;flex-wrap:wrap;font-size:13px;color:var(--quiet)}
.legend b{font-weight:570;color:var(--ink)}
.dot{display:inline-block;height:10px;width:10px;border-radius:3px;background:var(--color);margin-right:6px}
select{padding:6px 9px;border:1px solid #cad6db;background:white;border-radius:6px;font-size:13px;max-width:100%}
#chart{position:relative;margin-top:12px;touch-action:pan-y;cursor:crosshair}
#chart svg{display:block;width:100%;height:260px}
#chart text{font:11px system-ui;fill:var(--quiet)}
.foot{border-top:1px solid var(--line);padding:14px 24px;font-size:13px;color:var(--quiet)}
.step{gap:8px}
.step button{border:1px solid var(--line);height:33px;line-height:1}
.step b{min-width:135px;text-align:center;font-size:14px}
#matrix{display:grid;grid-template-columns:68px 1fr;row-gap:3px;cursor:crosshair;align-items:center;margin:15px 0 8px;font-size:12px}
.strip{display:grid;gap:1px;height:19px;overflow:hidden;grid-template-columns:repeat(var(--n),minmax(0,1fr))}
.cell{background:#e6ebed}
.bear{background:#285f71}
.bull{background:#86c7b6}
.chosen{box-shadow:inset 0 0 0 2px #e88b15}
#week{display:block;accent-color:#285f71;margin:0 0 1px 68px;width:calc(100% - 68px)}
.weekInfo{background:#edf4f3;padding:16px 22px;display:grid;grid-template-columns:1fr 1fr 1fr 1fr;gap:14px}
.weekInfo b{display:block;font-size:18px;font-weight:590}
table{width:100%;border-spacing:0;font-size:13px;text-align:right;white-space:nowrap}
td,th{padding:10px 13px;border-bottom:1px solid #e6ebed}
td:first-child,th:first-child{padding-left:24px;text-align:left}
td:last-child,th:last-child{padding-right:24px}
th{color:var(--quiet);font-size:12px;font-weight:560;background:#f7f9fa}
tbody tr:last-child td{border-bottom:0}
tr.highlight{background:#e6f4ef;font-weight:600}
tr:hover td{background:#eef3f6a8}
.scroll{overflow:auto}
.up{color:var(--green)}
.down{color:var(--red)}
.grid{display:grid;grid-template-columns:1.07fr 1fr;gap:18px}
.grid>*{min-width:0}
.grid h2{margin-bottom:6px}
#checks{margin:14px 0 0;padding:0;list-style:none}
#checks li,.item{display:flex;justify-content:space-between;gap:10px;align-items:center;padding:7px 0;border-top:1px solid #e4eaec;font-size:13px}
#checks li b{font-weight:600}
#shifts{height:79px;display:flex;align-items:flex-end;gap:2px;margin:16px 0 9px}
#shifts span{display:block;background:#bbced5;flex:1;border-radius:3px 3px 0 0}
#shifts .actual{background:var(--green)}
#margins{margin:11px 0}
footer{margin:22px 0}
footer a{margin-right:16px}
#details{margin-top:12px}
@media(max-width:800px){
 .pad{padding:17px}.foot{padding:12px 17px}
 main{padding:21px 0 30px}
 .grid{display:block}
 .kpis,.weekInfo{grid-template-columns:1fr 1fr}
 .kpis div+div{padding-left:13px}
 .kpis div:nth-child(3){border:0;padding-left:0}
 .weekInfo{padding:13px 17px}
 #chart svg{height:214px}
 .tabs button{padding:7px 9px;font-size:12px}
 .strip{height:17px;gap:0}
 .chosen{box-shadow:inset 0 -5px #e88b15,inset 0 5px #e88b15}
 #matrix{grid-template-columns:58px 1fr;font-size:11px}
 #week{margin-left:58px;width:calc(100% - 58px)}
 header>p{font-size:14px}
 nav span{display:none}
 table,tbody{display:block}
 thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
 tr{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px;padding:13px 17px;border-top:1px solid var(--line)}
 tbody tr td,tbody tr td:first-child,tbody tr td:last-child{padding:0;text-align:left;white-space:normal;overflow-wrap:anywhere;border:0}
 td:first-child{grid-column:1/-1;font-weight:600}
 td:not(:first-child):before{display:block;content:attr(data-col);font-size:11px;color:var(--quiet);font-weight:420}
}
</style></head>
<body>
<nav><div><strong><i></i>Atlas<span> / Research</span></strong><a href="../Snapshot.html">Paper dashboard ↗</a></div></nav>
<main>
<header>
  <div class="between"><h1>When most markets fall</h1><span class="tone" id="verdict"></span></div>
  <p>Does waiting for a majority of downtrends improve a short basket? This test uses eight previously untested contracts over a familiar market period. Each simulated account starts with $10,000.</p>
  <p class="small" id="period"></p>
  <p class="small" style="color:#90392f" id="notice"></p>
</header>
<section class="panel pad">
  <div class="between"><div><h2>Profit after trading costs</h2><p class="small">Weekly closes in USD, including funding and the final exit</p></div>
    <div class="tabs" id="paths" role="group" aria-label="Execution assumptions"></div>
  </div>
  <div class="kpis" id="metrics"></div>
  <div class="between">
    <div class="legend"><b><i class="dot" style="--color:#00765f"></i>Majority short</b>
      <span><i class="dot" style="--color:#435aaf"></i>Compare with</span>
      <select id="versus" aria-label="Benchmark"></select>
    </div>
    <div id="asof" class="small"></div>
  </div>
  <div id="chart"></div>
  <p id="breakdown" class="small"></p>
</section>
<section class="panel">
  <div class="pad">
    <div class="between"><div><h2>What triggered a trade?</h2><p class="small">Select a week on the grid, chart or slider. The same week appears in both views.</p></div>
      <div class="step"><button id="prev" aria-label="Previous week">←</button><b id="weekLabel"></b><button id="next" aria-label="Next week">→</button></div>
    </div>
    <div id="matrix"></div>
    <input id="week" type="range" min="0" step="1" aria-label="UTC week of decision">
    <div class="legend"><span><i class="dot bear"></i>Downtrend</span><span><i class="dot bull"></i>Other trend</span><span><i class="dot cell"></i>Low volume</span><span>Orange marks the selected week</span></div>
    <p id="details" class="small"></p>
  </div>
  <div id="weekInfo" class="weekInfo"></div>
  <div id="assets" class="scroll"></div>
  <div class="foot" id="depthWeek"></div>
  <p class="foot">A downtrend means the 20-day average close is below the 60-day average. A contract needs $2 million of average daily volume over the last seven days. If at least four qualify and more than half are falling, the model shorts every qualifying market. It weights markets by inverse volatility, using 56 daily returns and a 1.5% minimum. It reduces exposure when estimated daily risk exceeds 0.30%. The weekly account change includes positions carried into the Sunday cutoff.</p>
</section>
<section class="panel">
  <div class="pad"><h2>Benchmark results</h2><p id="benchNote" class="small"></p></div>
  <div class="scroll" id="rankings"></div>
  <p class="foot">Sharpe uses daily returns. Drawdown uses observed marks. Position P&amp;L is the average net amount from opening a position to returning to flat. Partial reductions stay in the same position.</p>
</section>
<div class="grid">
  <section class="panel pad"><h2>Acceptance criteria</h2><p class="small">The original decision uses the base run and both stress tests. Switching views leaves it unchanged.</p><ul id="checks"></ul></section>
  <section class="panel pad"><h2>Did timing help?</h2><p class="small" id="timing"></p><div id="shifts"></div><p class="small">Each bar represents one schedule, sorted by Sharpe. Green marks the original. Shifts can use future decisions. This is a diagnostic only.</p>
  <h3 style="margin-top:18px">Omit one market at a time</h3><div id="margins"></div><p class="small">Each omission recomputes eligibility, the vote, position sizes and costs from scratch under base assumptions.</p></section>
</div>
<section class="panel">
 <div class="between pad"><div><h2>Current order book checks</h2><p id="bookDate" class="small"></p></div><div id="size" class="tabs" role="group" aria-label="Quote size"></div></div>
 <p class="foot" id="capacity"></p>
 <div id="books" class="scroll"></div>
 <p class="foot">Each attempt checks both sides twice. A usable pair must pass freshness, spread, size and depth checks. The delayed test compares both later prices with the first midpoint. These public quotes cannot establish historical fills.</p>
</section>
<footer><p>Research simulation only. No order or promotion authority. Dates overlap development, and selecting surviving assets can bias these results.</p><p style="margin-top:10px"><a href="../docs/BREADTH.md">Study notes</a><a href="../evidence/breadth-plan.json">Original plan</a><a href="../evidence/breadth-results.json">Recorded results</a></p></footer>
</main><script>
const data=/*PAYLOAD*/null;
const $=s=>document.getElementById(s), n=data.votes.length, day=86400000, money=(x,d=2)=>x==null?"—":(x<0?"−":"")+"$"+fmt(Math.abs(x),d);
const fmt=(v,d=2)=>v==null?"—":v.toLocaleString("en-US",{maximumFractionDigits:d,minimumFractionDigits:d}), pct=(v,d=2)=>v==null?"—":fmt(v*100,d)+"%";
const when=(t,year=true)=>new Date(t).toLocaleDateString("en-GB",{timeZone:"UTC",day:"numeric",month:"short",year:year?"numeric":undefined});
const tone=x=>x<0?"down":x>0?"up":"", colored=(v,z)=>'<span class="'+tone(v)+'">'+z+'</span>';
const esc=x=>String(x).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
function table(id,labels,rows,highlight=-1){
 $(id).innerHTML='<table><thead><tr>'+labels.map(s=>'<th scope="col">'+esc(s)+'</th>').join("")+'</tr></thead><tbody>'+rows.map((r,i)=>'<tr class="'+(i===highlight?'highlight':'')+'">'+r.map((x,j)=>'<td data-col="'+esc(labels[j])+'">'+x+'</td>').join("")+'</tr>').join("")+'</tbody></table>';
}
const options=(id,values,label,active,select)=>{
 $(id).replaceChildren();
 for(const v of values){
   const btn=document.createElement("button");btn.textContent=label(v);btn.setAttribute('aria-pressed',v===active);btn.onclick=()=>{select(v);$(id).querySelector('[aria-pressed=true]').focus({preventScroll:true})};
   $(id).append(btn);
 }
};
const paths=Object.keys(data.paths), model=data.model;
let mode="Base", choice=data.controls.slice().sort((a,b)=>data.paths.Base.accounts[b].sharpe-data.paths.Base.accounts[a].sharpe)[0];
let week=Math.max(0,data.votes.findIndex(x=>Object.values(x.weights).some(Boolean)));
const current=()=>data.paths[mode].accounts[model], alternative=()=>data.paths[mode].accounts[choice];
const select=(v)=>{week=Math.max(0,Math.min(n-1,v));inspect();};
const block=(title,x,caption)=>'<div><dt>'+title+'</dt><b>'+x+'</b><small>'+caption+'</small></div>';
$("week").max=n-1;$("week").oninput=e=>select(+e.target.value);
$("prev").onclick=()=>select(week-1);$("next").onclick=()=>select(week+1);
$("verdict").textContent=data.status!=="scored"?"Diagnostic only":Object.values(data.gates).every(Boolean)?"Research review only":"Criteria unmet";
if(data.exceptions)$("notice").textContent=data.exceptions+" reported hourly funding rates exceeded the documented limit. The figures below cap their magnitude at 0.50%. This scenario cannot qualify the strategy.";
$("period").textContent=when(data.votes[0].t)+" – "+when(data.votes.at(-1).t+7*day)+" UTC · "+n+" weekly decisions · "+data.checks.traded_weeks+" short signals"+
 (data.status==="scored"?"":" · Incomplete or disputed market data. Inference withheld.");
for(const c of data.controls)$("versus").append(new Option(c,c));
$("versus").value=choice;
$("versus").onchange=()=>{choice=$("versus").value;refresh()};
function plot(){
 const a=current().equity,c=alternative().equity,v=[0,...a,...c],lo=Math.min(...v),hi=Math.max(...v);
 const w=$("chart").clientWidth,h=$("chart").querySelector("svg")?.clientHeight||(w>760?260:214);
 if(w<120)return;
 const left=w<420?51:68,right=w-12,top=10,bottom=h-27;
 const span=Math.max(1,hi-lo),y=z=>top+(hi-z)*(bottom-top)/span,x=i=>left+i*(right-left)/n;
 const line=values=>values.map((z,i)=>x(i).toFixed(2)+","+y(z).toFixed(2)).join(" ");
 let html='<svg viewBox="0 0 '+w+' '+h+'" role="img" aria-label="Cumulative simulated net dollars for both accounts">';
 for(let j=0;j<=4;j++){
  const z=hi-span*j/4;
  html+='<path d="M'+left+' '+y(z)+'H'+right+'" stroke="#e3eaec"/><text text-anchor="end" x="'+(left-7)+'" y="'+(y(z)+4)+'">'+money(z,0)+'</text>';
 }
 if(lo<0&&hi>0)html+='<path d="M'+left+' '+y(0)+'H'+right+'" stroke="#9babad" stroke-dasharray="4 3"/>';
 const steps=w<540?2:4;
 for(let j=0;j<=steps;j++){
  const i=n*j/steps;
  const month=new Date(data.votes[0].t+i*7*day).toLocaleDateString("en-GB",{month:"short",year:"2-digit",timeZone:"UTC"});
  html+='<text x="'+x(i)+'" y="'+(h-6)+'" text-anchor="'+(j===0?'start':j===steps?'end':'middle')+'">'+month+'</text>';
 }
 for(const [values,stroke] of [[c,"#435aaf"],[a,"#00765f"]]){
  html+='<polyline points="'+line(values)+'" stroke="'+stroke+'" stroke-width="2.3" stroke-linejoin="round" fill="none"/>';
 }
 html+='<path id="cross" stroke="#b07118" stroke-dasharray="3 3"/>';
 for(const id of ["account","reference"])html+='<circle r="4.5" stroke="white" stroke-width="1.5" id="'+id+'" fill="'+(id==="account"?"#00765f":"#435aaf")+'"/>';
 $("chart").innerHTML=html+'</svg>';
 $("chart").onpointerdown=e=>select(Math.round((e.clientX-$("chart").getBoundingClientRect().left-left)/(right-left)*n)-1);
 $("chart").onpointermove=e=>{if(e.pointerType==="mouse"&&e.buttons===1)$("chart").onpointerdown(e)};
 mark=()=>{
  const u=week+1;
  $("cross").setAttribute("d","M"+x(u)+" "+top+"V"+bottom);
  for(const [key,values] of [["account",a],["reference",c]]){
   $(key).setAttribute("cx",x(u));$(key).setAttribute("cy",y(values[u]));
  }
 };
 mark();
}
let mark=()=>{};
function grid(){
 $("matrix").style.setProperty("--n",n);
 $("matrix").innerHTML=data.names.map(c=>'<b>'+esc(c)+'</b><div class="strip">'+data.votes.map((v,i)=>{
  const m=v.inputs[c],cls=!m.eligible?"":m.down?"bear":"bull";
  return '<span class="cell '+cls+'" data-idx="'+i+'" title="'+when(v.t)+' · '+esc(c)+'"></span>';
 }).join("")+'</div>').join("");
 for(const strip of $("matrix").querySelectorAll(".strip")){
  strip.onpointerdown=e=>select(Math.floor((e.clientX-strip.getBoundingClientRect().left)*n/strip.clientWidth));
 }
}
function inspect(){
 const v=data.votes[week],a=current(),count=v.eligible.length,call=data.paths[mode].calls[week];
 $("week").value=week;$("weekLabel").textContent=when(v.t);
 $("prev").disabled=!week;$("next").disabled=week===n-1;
 $("matrix").querySelectorAll(".chosen").forEach(x=>x.classList.remove("chosen"));
 $("matrix").querySelectorAll('[data-idx="'+week+'"]').forEach(x=>x.classList.add("chosen"));
 $("asof").textContent=when(v.t+7*day)+" · "+money(a.equity[week+1])+" vs "+money(alternative().equity[week+1]);
 mark();
 const amount=Object.values(v.weights).reduce((s,w)=>s+Math.abs(w),0);
 const result=call.veto?"Risk veto":count<4?"Too few markets":!amount?"No majority":"Short basket";
 const pnl=a.equity[week+1]-a.equity[week];
 const bookCheck=data.execution[mode].samples[call.t];
 $("depthWeek").textContent=bookCheck?"The model opened or increased "+bookCheck.orders+" short positions. Every requested size passed in "+bookCheck.count+" of "+data.books.rounds+" current collection rounds. Books were queried sequentially. Simultaneous liquidity is unverified.":"This week had no opening or increased short positions to check against current quotes.";
 $("details").textContent="Week "+(week+1)+" of "+n+" · Cutoff at 00:00 UTC · Scheduled execution at "+(mode==="Later entry"?"08":"04")+":00 UTC · "+v.id.slice(0,10);
 $("weekInfo").innerHTML=block("Signal",result,amount?"Before rounding":"No new target")+
    block("Downtrends",v.down+" of "+count,"Among eligible markets")+
    block("Gross target",pct(amount,2),call.veto?"Blocked by controls":"Before the sizing buffer")+
    block("Account change",colored(pnl,money(pnl)),"Sunday to Sunday");
 table("assets",["Market","Avg daily volume","20 vs 60 days","Sizing volatility","Target","Full test P&L","Omission return"],data.names.map(c=>{
   const m=v.inputs[c],gain=a.components[c];
   return ["<b>"+esc(c)+"</b>",money(m.volume/1e6,2)+"m",m.eligible?pct(m.fast/m.slow-1):"Ineligible",pct(m.volatility),
    pct(v.weights[c]||0),colored(gain,money(gain)),mode==="Base"?pct(data.omitted[c]):"Base only"];
 }));
}
function refresh(){
 options("paths",paths,v=>v,mode,v=>{mode=v;refresh()});
 const a=current(),cash=a.net*10000;
 $("metrics").innerHTML=block("Net profit",colored(cash,money(cash)),pct(a.net)+" return")+
 block("Annualized Sharpe",fmt(a.sharpe),fmt(alternative().sharpe)+" for "+esc(choice))+
 block("Maximum drawdown",pct(a.drawdown),a.halt?"Persistent halt":"No persistent halt")+
 block("Net per position",money(a.expectancy),fmt(a.trades,0)+" closed positions");
 $("breakdown").textContent="Price P&L "+money(a.price_pnl)+" · Net funding "+money(a.funding)+" · Fees "+money(a.fees)+" · Slippage "+money(a.slippage)+" · "+fmt(a.audit.fills,0)+" fills";
 const cap=data.execution[mode];
 $("capacity").textContent=mode+" · "+cap.whole+" of "+cap.baskets+" basket checks passed at the simulated order sizes. In "+cap.never+" of "+cap.weeks+" weeks with new exposure, no collection round supported every increase. Books were sampled sequentially. The fixed-size tests below reuse the same quotes.";
 const ranking=Object.entries(data.paths[mode].accounts).sort((v,w)=>w[1].sharpe-v[1].sharpe);
 $("benchNote").textContent=mode==="Base"&&data.status==="scored"?
   "Ranked by annualized Sharpe. The last column shows the adjusted lower bound for the model’s daily excess over each benchmark, in basis points.":
   "Ranked by annualized Sharpe. Statistical bounds require a complete base test.";
 const base=mode==="Base"&&data.status==="scored";
 table("rankings",["Portfolio","Net return","Sharpe","Drawdown","Positions","Net per position",...(base?["Lower bound · bp"]:[])],
  ranking.map(([name,r])=>["<b>"+esc(name)+"</b>",colored(r.net,pct(r.net)),fmt(r.sharpe),pct(r.drawdown),
    fmt(r.trades,0),money(r.expectancy),...(base?[name===model?"—":fmt(data.tests[name].lower*1e4,3)]:[])]),
  ranking.findIndex(row=>row[0]===model));
 plot();inspect();
}
function displayBooks(size){
 const s=data.books;
 options("size",Object.keys(s.sizes),v=>"$"+v,size,v=>displayBooks(v));
 $("bookDate").textContent=when(s.start)+" · "+new Date(s.start).toISOString().slice(11,19)+" to "+new Date(s.end).toISOString().slice(11,19)+" UTC · "+s.rounds+" paired attempts per market";
 table("books",["Market","Usable pairs","Delayed both ways ≤10 bp","Median same-book round trip"],data.names.map(c=>{
  const [usable,ok,cost]=s.sizes[size][c];
  return ["<b>"+esc(c)+"</b>",usable+" / "+s.rounds,ok+" / "+s.rounds,cost==null?"—":fmt(cost)+" bp"];
 }));
}
const gates={data:"Complete and consistent inputs",expectancy:"Positive profit and expectancy",episodes:"At least 20 closed positions",stress:"Profitable at both stress settings",risk:"Exposure, halt and volume checks",stability:"At least three profitable half years",concentration:"Profit survives removing best position",omissions:"All market omissions profitable",sharpe:"Higher Sharpe than all nine controls",inference:"All adjusted lower bounds positive"};
$("checks").innerHTML=Object.entries(gates).map(([k,label])=>'<li><span>'+label+'</span><b class="'+(data.gates[k]?'up':'down')+'">'+(data.gates[k]?'Pass':k==="inference"&&data.status!=="scored"?'Withheld':'Fail')+'</b></li>').join("");
const samples=data.timing.map((z,i)=>({z,i})).sort((a,b)=>a.z-b.z),left=samples[0].z,right=samples.at(-1).z;
$("timing").textContent=samples.length>1?
  samples.filter(x=>x.i&&x.z>=data.timing[0]).length+" of "+(samples.length-1)+" shifted schedules matched or beat the original Sharpe. Each rotation preserves the number of eligible weeks with an entry signal.":
  "Too few eligible weeks to compare schedules.";
$("shifts").innerHTML=samples.map(x=>'<span class="'+(!x.i?"actual":"")+'" title="Shift '+x.i+' · Sharpe '+fmt(x.z)+'" style="height:'+(10+90*(x.z-left)/(right-left||1))+'%"></span>').join("");
$("margins").innerHTML=data.names.map(c=>'<div class="item"><span>Without '+esc(c)+'</span>'+colored(data.omitted[c],pct(data.omitted[c]))+'</div>').join("");
grid();refresh();displayBooks("150");window.addEventListener('resize',plot);
</script></body></html>"""


if __name__=='__main__':
    html = render(snapshot())
    if sys.argv[1:]==['check']:
        check(PAGE.read_text()==html, 'Different report page')
    elif sys.argv[1:]:
        raise SystemExit('Usage: python3 research/breadth/breadth_view.py [check]')
    else:
        write(PAGE,html.encode())
    print('Verified all weekly decisions, accounts and public book summaries')
