"""Offline inspection of the funding-spread replication and every weekly rebalance."""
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
from history import canonical,ROOT,write
import spread_analysis as analysis
import spread_data as d
import spread_engine as e
from residual_model import check

PAGE=ROOT/'reports'/'Spread.html'


def compact(r,events,parts,calibration):
    paths=r['paths']
    metrics=('net','price_pnl','funding','fees','slippage','sharpe','drawdown','expectancy',
             'trades','halt','loss_days','range_drawdown','excluding_best')
    scores={k:{name:{field:table[k][field] for field in metrics} for name,table in paths.items()}
            for k in (e.BASE,e.DOUBLE,e.LATE)}
    factors={}
    for k,v in parts['scenarios'].items():
        triggers=[dict(t=x['t'],reason=x['reason']) for x in events['traces'][k] if x['kind']=='control']
        factors[k]=dict(weeks=v['weeks'],wins=v['wins'],active=v['active'],vetoes=v['vetoes'],
                        controls=triggers)
    signals=[dict(asof=p['asof'],id=p['id'],reason=p['reason'],inputs=p['inputs'],
                  target=p['policies'][e.NAME]) for p in events['signals']]
    check(all(len(v['weeks'])==len(signals)==r['weeks'] for v in factors.values()),'incomplete weeks')
    return dict(metrics=scores,parts=factors,signals=signals,controls=list(d.CONTROLS),
                name=e.NAME,first=r['first'],end=r['end'],tests=r['checks'],bounds=r['comparisons'],
                omitted={c:entry['net'] for c,entry in r['omissions'].items()},
                later={k:calibration[k]['net'] for k in ('original','same_entry','eight_hour')})


def render(data):
    return TEMPLATE.replace('/*DATA*/null',canonical(data).replace('<','\\u003c'))


def run():
    row,events=analysis.read()
    parts=analysis.breakdown(row,events)
    check(parts==json.loads(analysis.PATH.read_text()),'unverified contributions')
    payload=compact(row['result'],events,parts,json.loads(d.BRIDGE.read_text()))
    write(PAGE,render(payload).encode())
    print(PAGE.name,len(payload['signals']),'weekly decisions')


TEMPLATE=r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>Atlas · Funding spread</title>
<style>
:root{--bg:#f3f6f8;--ink:#12263d;--soft:#53677b;--border:#d9e3e9;--sea:#00765d;--sky:#4367be;--red:#ad4139;--gold:#a55d12}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
main,header>div{width:min(1180px,94%);margin:auto}
main{padding:28px 0 42px}header{background:#102037;color:white}header>div,.pair,.actions,.legend{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header>div{min-height:62px;padding:12px 0}header b{font-size:22px;letter-spacing:-.7px}header span{padding-left:14px;border-left:1px solid #46637b;color:#c5d5e2}
header strong{margin-left:auto;font-size:12px;color:#92efd3}
h1,h2,h3,p{margin:0}h1{font-size:clamp(28px,3.3vw,40px);line-height:1.17;letter-spacing:-1.4px;margin-bottom:8px}
h2{font-size:19px;letter-spacing:-.45px}h3{font-size:15px}p,small{color:var(--soft)}p{max-width:94ch;margin-top:5px}small{font-size:12px;display:block}
a{color:#086054;text-underline-offset:3px}
button{background:white;color:var(--ink);font:inherit;font-size:13px;font-weight:550;border:1px solid #c4d2da;border-radius:7px;padding:8px 12px;cursor:pointer}
button:hover{background:#eef4f7}button:disabled{cursor:default;opacity:.5}button[aria-pressed=true]{background:var(--ink);color:white;border-color:var(--ink)}
:focus-visible{outline:3px solid var(--sky);outline-offset:2px}
#period,.kicker{font-size:12px;font-weight:650;letter-spacing:1px;text-transform:uppercase;color:var(--soft)}
#period{margin-bottom:8px}.pair{justify-content:space-between}.actions{gap:5px}
.banner{background:#fff6e3;border:1px solid #eedab3;color:#694318;padding:12px 16px;border-radius:9px;margin:16px 0 20px}
section,details{background:white;padding:20px;border-radius:12px;border:1px solid var(--border);margin:15px 0;min-width:0}
.grid{display:grid;grid-template-columns:1.8fr 1fr;gap:16px}.grid>*{min-width:0}.grid section{margin:0}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);padding:0}
.tiles div{padding:15px 18px}.tiles div+div{border-left:1px solid var(--border)}
.tiles strong{display:block;font-size:clamp(21px,2.2vw,29px);letter-spacing:-.8px}
.tiles div>span,thead{font-size:12px;font-weight:600;color:var(--soft)}
.legend{margin-top:13px;font-size:12px;gap:16px}.legend span{display:flex;align-items:center;gap:6px}
.legend i{width:18px;height:3px;display:inline-block;background:var(--ink)}
.chart{width:100%;height:249px;display:block;margin:5px 0;touch-action:pan-y;cursor:crosshair}
.strip{display:flex;gap:8px 18px;flex-wrap:wrap;padding:10px;background:#f0f5f7;border-radius:7px;font-size:12px}
.strip b{white-space:nowrap}
#cash{margin:14px 0}.line{display:flex;justify-content:space-between;gap:9px;border-bottom:1px solid #e6edf2;padding:8px 0}
.line:last-child{border-bottom:none}
.up{color:var(--sea)}.down{color:var(--red)}
.scroll{overflow-x:auto;margin:11px 0}.scroll:focus-visible{outline-offset:0}
table{border-collapse:collapse;text-align:right;white-space:nowrap;width:100%;font-size:13px}
td,th{padding:9px 10px;border-bottom:1px solid #e9eef2}td:first-child,th:first-child{text-align:left}
th{font-weight:600}tr:last-child td,tr:last-child th[scope=row]{border:none}
.highlight{background:#e8f6f2}.long,.short{display:inline-block;border-radius:5px;font-size:11px;font-weight:600;padding:2px 7px;color:var(--sea);background:#e1f5ed}
.short{color:var(--red);background:#fff0eb}
input{accent-color:var(--sea);width:100%;margin:20px 0 8px;cursor:pointer}
#weekPnl{margin:12px 0;font-size:13px}.bar{height:9px;width:110px;position:relative;display:inline-block;border-radius:3px;background:linear-gradient(to right,#edf1f5 49.5%,#91a4b6 49.5%,#91a4b6 50.5%,#edf1f5 50.5%)}
.bar i{position:absolute;top:0;bottom:0;border-radius:2px}
#tests .line{font-size:13px;padding:6px 0}#tests b{font-size:12px}
summary{cursor:pointer;font-weight:600}details p{margin-top:11px}
@media(max-width:920px){.grid{grid-template-columns:1fr}.tiles{grid-template-columns:repeat(2,1fr)}.tiles div:nth-child(3){border-left:none}.tiles div:nth-child(n+3){border-top:1px solid var(--border)}}
@media(max-width:600px){main{padding-top:19px}header strong{margin-left:0}header>div{gap:7px 10px}header span{font-size:12px}main,header>div{width:93%}
section,details{padding:14px}.tiles div{padding:12px}.tiles strong{font-size:21px}.tiles small{font-size:11px}.actions button{padding:7px 9px;font-size:12px}.legend{gap:8px 11px}.chart{height:214px}}
</style>
</head>
<body>
<header><div><b>Atlas</b><span>Strategy research</span><strong>Offline replay · No orders</strong></div></header>
<main>
<div id="period"></div>
<h1>Did the funding spread hold up?</h1>
<p>The strategy buys two contracts with the lowest seven-day funding and shorts two with the highest.
An earlier sample tests whether the lead observed on later dates survived trading costs.</p>
<div class="banner" id="verdict"></div>
<div class="pair"><div><h2>Simulated $10,000 account</h2><small id="timing"></small></div>
<div id="scenarios" class="actions" role="group" aria-label="Execution scenario">
<button data-case="Base">Base</button><button data-case="Double costs">Double costs</button><button data-case="Later entry">Later entry</button></div></div>
<section class="tiles" id="top" aria-live="polite"></section>
<div class="grid">
<section><h2>Where the returns came from</h2><p>Each point shows cumulative dollars through the end of a holding period. Select a week to inspect its positions.</p>
<div class="legend"><span><i></i>Net</span><span><i style="background:var(--sky)"></i>Price moves</span><span><i style="background:var(--sea)"></i>Funding</span><span><i style="background:var(--gold)"></i>Trading costs</span></div>
<svg class="chart" id="plot" role="img" aria-label="Cumulative simulated profit and loss in dollars"></svg>
<div class="strip" id="readout"></div>
</section>
<section><h2>Account reconciliation</h2><p>All positions close by the final valuation.</p>
<div id="cash"></div><small id="costNote"></small>
</section></div>
<section>
<div class="pair"><div><div class="kicker" id="weekIndex"></div><h2 id="weekDate"></h2></div><div class="actions"><button id="worst">Largest loss</button><button id="prev">Previous</button><button id="next">Next</button></div></div>
<input id="week" type="range" min="1" step="1" aria-label="Holding period">
<div id="weekPnl" class="strip"></div>
<p id="decision"></p>
<div class="banner" id="trigger" hidden></div>
<div class="scroll" tabindex="0"><table id="ranks"></table></div>
<small>The seven-day rate is the sum of the past 168 hourly rates. Held amounts show signed exposure after rebalancing at the opening reference. The last period is shorter and includes closing costs. Gray labels indicate insufficient turnover.</small>
</section>
<section>
<div class="pair"><h2>Same dates, same execution assumptions</h2><b id="caseName"></b></div>
<p>Each control follows its own risk limits. The adjusted lower bounds compare the funding spread against each control at base costs.</p>
<div class="scroll" tabindex="0"><table id="controls"></table></div>
<small>Sharpe uses daily returns and a zero cash rate. The lower bound is daily excess return in basis points. A negative bound leaves the advantage uncertain.</small>
</section>
<div class="grid">
<section><h2>What if one market had been unavailable?</h2><p>Each row repeats the full ranking and simulation without that instrument. These results use the base scenario.</p>
<div class="scroll" tabindex="0"><table id="omit"></table></div></section>
<section><h2>Predefined checks</h2><div id="tests"></div><small>All checks apply to the fixed study. Changing the view cannot change the decision.</small></section>
</div>
<details><summary>History, execution and limitations</summary>
<p id="calibration"></p>
<p>Each Sunday the rule uses information through midnight UTC. BTC and at least four other markets must each average $2 million of daily turnover over seven days. The target is 3% of equity per leg, with a 0.5% sizing buffer. Ties at either cutoff keep the strategy flat.</p>
<p>The replay uses the close of each eight-hour candle as the funding price proxy. It values risk at opens, closes and fills. A 2% daily loss or 8% drawdown triggers liquidation on available observations. These prices do not show intermediate losses, historical oracle values or actual fill depth.</p>
<p>The universe consists of surviving markets. The strategy was chosen after seeing later returns. A successful historical result would still require future testing. The eight comparisons use 24,000 paired resamples with 28-day blocks. This correction covers this study only.</p>
<p><a href="../docs/SPREAD.md">Study notes</a> · <a href="../evidence/spread-plan.json">Registered design</a> · <a href="../evidence/spread-result.json">Recorded results</a> · <a href="Trend.html">Later sample</a></p>
</details>
</main>
<script>
"use strict";
const D=/*DATA*/null;
const $=id=>document.getElementById(id);
const num=(x,n=2)=>x.toLocaleString("en-US",{minimumFractionDigits:n,maximumFractionDigits:n});
const money=(v,n=2)=>(v<=-.5*10**(-n)?"−":"")+"$"+num(Math.abs(v),n);
const pct=(v,n=2)=>(v>0?"+":"")+num(100*v,n)+"%";
const date=t=>new Date(t).toLocaleDateString("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"UTC"});
const short=t=>new Date(t).toLocaleDateString("en-GB",{day:"numeric",month:"short",timeZone:"UTC"});
const tone=v=>v<-1e-8?"down":v>1e-8?"up":"";
const colored=(v,display=money)=>'<span class="'+tone(v)+'">'+display(v)+'</span>';
const line=(k,v)=>'<div class="line"><span>'+k+'</span><b>'+v+'</b></div>';
function table(id,names,body){
  $(id).innerHTML="<thead><tr>"+names.map(n=>'<th scope="col">'+n+"</th>").join("")+"</tr></thead><tbody>"+body.map(({cells,main,dim})=>
    '<tr class="'+(main?"highlight":"")+'" style="'+(dim?"color:var(--soft)":"")+'"><th scope="row">'+cells[0]+'</th>'+cells.slice(1).map(x=>"<td>"+x+"</td>").join("")+'</tr>').join("")+"</tbody>";
}
const labels={coverage:"Complete history",expectancy:"Positive net expectancy",count:"20 completed positions",stress:"Cost and timing stress",risk:"Risk and volume checks",periods:"Two profitable periods",concentration:"Positive without best trade",omissions:"Every omission profitable",sharpe:"Sharpe above all controls",inference:"Positive lower bounds"};
const n=D.signals.length;
let scenario="Base",i=0,series=[],plotLeft=0,plotWidth=0;
const data=()=>D.parts[scenario].weeks;
const worst=()=>data().reduce((at,w,j)=>w.net<data()[at].net?j:at,0);
$("period").textContent=date(D.first)+" – "+date(D.end)+" UTC · "+n+" weeks";
$("week").max=n;
const passed=Object.values(D.tests).filter(Boolean).length,total=Object.keys(D.tests).length;
$("verdict").textContent=passed+" of "+total+" checks passed. "+(!D.tests.coverage?"Data gaps limit this view to a complete later interval. No statistical decision.":passed<total?"The rule failed the historical screen. No trading approval.":"Historical screen passed. Future validation is still required.");
$("tests").innerHTML=Object.entries(labels).map(([k,label])=>line(label,D.tests[k]?'<span class="up">Pass</span>':'<span class="down">Fail</span>')).join("");
$("calibration").textContent="On 104 previously evaluated weeks the original strategy returned "+pct(D.later.original)+". With entries moved from 04:00 to 08:00 UTC, the four-hour replay returned "+pct(D.later.same_entry,3)+" and the eight-hour replay returned "+pct(D.later.eight_hour,3)+". Both chose the same weekly targets. The earlier test uses eight-hour candles.";
const omits=Object.entries(D.omitted).sort((a,b)=>a[1]-b[1]),maxO=Math.max(.001,...omits.map(x=>Math.abs(x[1])));
table("omit",["Left out","Return around 0%","Net return"],omits.map(([name,v])=>{
 const w=Math.abs(v)*50/maxO;
 return {cells:[name,'<span class="bar"><i style="left:'+(v>0?50:50-w)+'%;width:'+w+'%;background:var(--'+(v>0?'sea':'red')+')"></i></span>',colored(v,x=>pct(x))]};
}));
function chart(){
 const el=$("plot"),w=el.clientWidth,h=el.clientHeight;
 if(!w||!series.length)return;
 const lo=Math.min(0,...series.flat()),hi=Math.max(1,...series.flat());
 const step=Math.pow(10,Math.floor(Math.log10((hi-lo)/4)));
 const inc=([1,2,2.5,5,10].find(v=>v*step>=(hi-lo)/5)||10)*step;
 const bot=Math.floor(lo/inc)*inc,top=Math.ceil(hi/inc)*inc;
 plotLeft=w<410?50:61;plotWidth=w-plotLeft-9;
 const px=j=>plotLeft+j*plotWidth/n,py=v=>12+(h-40)*(top-v)/(top-bot);
 let svg="";
 const txt=(x,y,t,anchor="end")=>'<text x="'+x+'" y="'+y+'" fill="#576e83" font-size="11" text-anchor="'+anchor+'">'+t+'</text>';
 for(let y=bot;y<=top+inc*.001;y+=inc)svg+='<path d="M'+plotLeft+' '+py(y)+'H'+(w-9)+'" stroke="'+(Math.abs(y)<.00001?"#95aabd":"#e4ebf0")+'"/>'+txt(plotLeft-7,py(y)+4,money(Math.abs(y)<.00001?0:y,inc<1?1:0));
 const ticks=w<460?2:4;
 for(let j=0;j<=ticks;j++){
   const x=Math.round(n*j/ticks);
   svg+=txt(px(x),h-7,short(x?data()[x-1].until:D.first),!j?"start":j===ticks?"end":"middle");
 }
 const colors=["#12263d","#4367be","#00765d","#a55d12"];
 svg+='<path d="M'+px(i+1)+' 9V'+(h-28)+'" stroke="#778a9a" stroke-dasharray="3 4"/>';
 [1,2,3,0].forEach(k=>{
   const a=series[k],points=a.map((v,j)=>px(j)+","+py(v)).join(" ");
   svg+='<polyline fill="none" stroke="'+colors[k]+'" stroke-width="'+(k===0?2.8:1.9)+'" stroke-linejoin="round" '+(k===1?'stroke-dasharray="5 3"':'')+' points="'+points+'"/>';
   svg+='<circle fill="'+colors[k]+'" cx="'+px(i+1)+'" cy="'+py(a[i+1])+'" r="3.8" stroke="white" stroke-width="1.5"/>';
 });
 el.innerHTML=svg;
 $("readout").innerHTML="<b>"+date(data()[i].until)+"</b>"+["Net","Price","Funding","Costs"].map((x,k)=>'<span>'+x+' <b>'+money(series[k][i+1])+'</b></span>').join("");
}
function showWeek(index){
 i=Math.max(0,Math.min(n-1,index));$("week").value=i+1;$("prev").disabled=i===0;$("next").disabled=i===n-1;
  const w=data()[i],sig=D.signals[i];
  const triggers=D.parts[scenario].controls.filter(x=>x.t>=w.t&&x.t<w.until);
  $("trigger").hidden=!triggers.length;
  $("trigger").textContent=triggers.map(x=>x.reason+" triggered on "+date(x.t)+" at "+new Date(x.t).toISOString().slice(11,16)+" UTC.").join(" ");
 $("weekIndex").textContent="Decision "+(i+1)+" of "+n+" · "+(scenario==="Later entry"?"16":"08")+":00 UTC";
 $("weekDate").textContent=date(w.t)+" – "+date(w.until);
 $("weekPnl").innerHTML="<b>Period net "+colored(w.net)+"</b><span>Price "+colored(w.price)+"</span><span>Funding "+colored(w.funding)+"</span><span>Costs "+money(w.fees+w.slippage)+"</span>";
 $("decision").textContent=w.veto?"A risk limit blocked the rebalance.":sig.reason==="Tie"?"A tie at the selection boundary left the target flat.":sig.reason==="Liquidity"?"Too few markets met the turnover requirement.":"The two lowest eligible rates set the long targets. The two highest set the shorts.";
 const rows=Object.keys(w.markets).sort((a,b)=>sig.inputs[a].funding-sig.inputs[b].funding).map(name=>{
  const m=w.markets[name],v=sig.inputs[name],target=sig.target[name]||0;
  const label=target>0?'<span class="long">Long 3%</span>':target<0?'<span class="short">Short 3%</span>':v.eligible?"Flat":"Excluded";
  return {dim:!v.eligible,cells:[name,pct(v.funding,4),label,money(w.held[name]),colored(m.price),colored(m.funding),money(m.fees+m.slippage),colored(m.net)]};
 });
 table("ranks",["Market","7-day rate","Target","Held at entry","Price P&L","Funding","Costs","Net P&L"],rows);
 chart();
}
function change(label){
 scenario=label;
 document.querySelectorAll("[data-case]").forEach(el=>el.setAttribute("aria-pressed",String(el.dataset.case===label)));
 const metrics=D.metrics[label],r=metrics[D.name],part=D.parts[label],cost=r.fees+r.slippage;
 $("timing").textContent=(label==="Later entry"?"16:00":"08:00")+" UTC rebalance · "+(label==="Double costs"?"9 bp fee and 20 bp slippage":"4.5 bp fee and 10 bp slippage")+" per fill";
 const tile=(title,value,detail)=>"<div><span>"+title+"</span><strong>"+value+"</strong><small>"+detail+"</small></div>";
 $("top").innerHTML=tile("Net return",colored(r.net,x=>pct(x)),money(10000*r.net)+" after costs")+
    tile("Annualized Sharpe",num(r.sharpe),"Daily net returns")+
    tile("Max drawdown",num(100*r.drawdown)+"%",r.halt?"Drawdown halt":r.loss_days+" daily stops")+
    tile("P&L per position",r.expectancy===null?"—":colored(r.expectancy),r.trades+" completed positions");
 $("cash").innerHTML=line("Price moves",colored(r.price_pnl))+line("Funding received or paid",colored(r.funding))+line("Trading fees",money(-r.fees))+line("Slippage",money(-r.slippage))+line("After all costs",colored(r.net*10000))+line("Without best position",colored(r.excluding_best));
 $("costNote").textContent=part.wins+" of "+part.active+" periods with inventory at entry earned money. Risk controls blocked "+part.vetoes+" rebalances. Removing the best position leaves other trades unchanged.";
 $("caseName").textContent=label;
 const refs=[D.name,...D.controls].sort((a,b)=>metrics[b].sharpe-metrics[a].sharpe);
 table("controls",["Policy","Net return","Sharpe","Drawdown","Positions","Without best","Halted","Lower bound, bp"],refs.map(name=>{
  const v=metrics[name],bound=D.bounds[name];
  return {main:name===D.name,cells:[name,colored(v.net,x=>pct(x)),num(v.sharpe),num(v.drawdown*100)+"%",v.trades,colored(v.excluding_best),v.halt?"Yes":"No",bound&&label==="Base"?colored(bound.lower*10000,x=>num(x,3)):"—"]};
 }));
 series=[[0],[0],[0],[0]];
 for(const w of data()) [w.net,w.price,w.funding,-w.fees-w.slippage].forEach((v,k)=>series[k].push(series[k].at(-1)+v));
 showWeek(i);
}
document.querySelectorAll("[data-case]").forEach(el=>el.onclick=()=>change(el.dataset.case));
$("week").oninput=event=>showWeek(Number(event.target.value)-1);
$("prev").onclick=()=>showWeek(i-1);$("next").onclick=()=>showWeek(i+1);
$("worst").onclick=()=>showWeek(worst());
$("plot").onclick=event=>showWeek(Math.round((event.clientX-$("plot").getBoundingClientRect().left-plotLeft)*n/plotWidth)-1);
window.addEventListener("resize",chart);
i=worst();change("Base");
</script></body></html>'''


if __name__=='__main__':
    run()
