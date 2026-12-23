"""Self-contained, local research view of the fixed weekly study."""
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
from basket_diagnostics import OUT
from basket_study import REPORT,locked
from basket_data import ASSETS
from history import ROOT,canonical,digest,write

PAGE=ROOT/'reports'/'Basket.html'


def render(report,diagnostic,replication=None):
    if diagnostic['report_sha256']!=digest(report):
        raise ValueError('wrong diagnostic data')
    def compact(row):
        return {k:v for k,v in row.items() if k!='daily'}
    data=dict(assets=ASSETS,rows=[compact(x) for x in report['rows']],
              stress=compact(report['stress']),sensitivity=compact(report['gap_sensitivity']),
              checks=report['checks'],comparisons=report['comparisons'],decisions=report['decisions'],
              replay=replication,**diagnostic)
    return TEMPLATE.replace('/*DATA*/null',canonical(data).replace('<','\\u003c'))


TEMPLATE=r'''<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Atlas · Weekly relative value</title>
<style>
:root{--ink:#14263a;--quiet:#526780;--teal:#006c59;--blue:#4167b5;--line:#d5e0e7;--red:#b0443f}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:#f3f6f8;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
main,.bar{width:min(1200px,93%);margin:auto}header{color:#fff;background:#101f31}
.bar,section.head,.between,.legend,.switch,.move,.action,.pill,nav{display:flex;align-items:center;gap:14px}
.bar{min-height:66px}.brand{font-size:24px;letter-spacing:-1px;font-weight:650;display:flex;align-items:center;gap:8px}
.bar svg{height:32px}.bar span{color:#a7c2d1;padding-left:14px;border-left:1px solid #637688}
.bar strong{margin-left:auto;color:#91f5ce;font-size:12px}
a{color:var(--teal);font-weight:600}a:hover{text-decoration:none}
h1,h2,h3,p{margin:0}h1{font-size:clamp(26px,3vw,37px);letter-spacing:-1.3px}h2{font-size:19px;letter-spacing:-.5px}
h3{font-size:15px}p,.muted,small{color:var(--quiet)}p{max-width:78ch}.head,.between,.action{justify-content:space-between;flex-wrap:wrap}
.head{padding:24px 0 20px}.pill{font-size:13px;background:#fdebd9;color:#8b4606;padding:6px 12px;border-radius:6px;font-weight:600}
.panel{background:white;border:1px solid var(--line);border-radius:12px;padding:22px;margin:0 0 17px}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);padding:0}.tile{padding:18px 22px}.tile+.tile{border-left:1px solid var(--line)}
.tile>span,.eyebrow,thead{color:var(--quiet);font-size:12px;font-weight:600}.tile b{display:block;font-size:27px;letter-spacing:-1px}.tile small{font-size:12px}
.pos{color:var(--teal)}.neg{color:var(--red)}
button,select{border:1px solid #c2cfda;background:#fff;color:var(--ink);border-radius:7px;padding:8px 11px;cursor:pointer;font:inherit}
button:hover{background:#f0f5f6}button:disabled{opacity:.45;cursor:default}
button[aria-pressed=true]{color:#fff;background:#142f46;border-color:#142f46}
.switch{gap:4px;flex-wrap:wrap}.switch button{font-size:13px}.legend{margin:19px 0 4px;gap:18px;flex-wrap:wrap;font-size:12px;font-weight:550}
.legend span:before{content:"";display:inline-block;width:20px;border-bottom:3px solid var(--teal);margin:0 7px 3px 0}
.legend span+span:before{border-color:var(--blue)}.legend span:last-child:before{border-color:#b9662c;border-bottom-style:dashed}
#chart{display:block;width:100%;height:282px;cursor:crosshair;touch-action:pan-y}
#read{display:flex;gap:20px;flex-wrap:wrap;padding:7px 12px;background:#f4f7fa;border-radius:5px;font-size:13px}
#read time{font-weight:640}input[type=range]{width:100%;min-width:0;accent-color:var(--teal);cursor:pointer;margin:10px 0}
.swipe{display:none}.tablebox{overflow-x:auto;margin:10px 0 8px}
table{border-collapse:collapse;width:100%;white-space:nowrap;text-align:right;font-size:13px}
td,th{padding:10px 12px;border-bottom:1px solid #e5ecf0}th{font-weight:550}td:first-child,th:first-child{text-align:left;padding-left:7px;font-weight:600}
tr:last-child td{border:none}tbody tr:first-child.feature{background:#e7f6f0}
.edge{display:grid;grid-template-columns:1.1fr 1fr;gap:26px;margin-top:18px}.case{border-radius:9px;background:#f3f7f9;padding:20px}
.note{font-size:12px;line-height:1.6}.case strong{display:block;font-size:21px;margin:5px 0 12px}.case p{margin:8px 0}
.case .meta{display:grid;grid-template-columns:1fr 1fr;gap:8px;border-top:1px solid #d6e1e7;padding-top:15px;margin-top:14px}
.meta em{display:block;font-size:19px;font-style:normal;font-weight:600}.move button{padding:4px 11px;font-size:17px}
.action{gap:10px;margin-top:18px}#weekLabel{min-width:185px}.money{font-size:13px;color:var(--quiet)}
summary{font-weight:650;cursor:pointer}details{margin:14px 0 0}nav{flex-wrap:wrap;color:var(--quiet);font-size:13px;margin:22px 0 48px}
:focus-visible{outline:3px solid #7baeee;outline-offset:2px}
@media(max-width:800px){.swipe{display:block;color:var(--quiet);font-size:12px;margin-top:8px}.tiles{grid-template-columns:1fr 1fr}.tile{padding:14px}.tile:nth-child(3){border-left:none}.tile:nth-child(n+3){border-top:1px solid var(--line)}.tile b{font-size:23px}.panel:not(.tiles){padding:16px}.edge{display:flex;flex-direction:column;gap:4px}.bar span{display:none}.legend{gap:10px}#read{gap:8px}#chart{height:232px}.switch select{max-width:100%}.switch{width:100%}.case{padding:14px}td,th{padding:9px 7px}.head{padding:18px 0}.bar{min-height:58px}.brand{font-size:22px}.bar strong{font-size:11px}}
</style></head>
<body><header><div class="bar"><div class="brand"><svg viewBox="0 0 40 40" fill="none" aria-hidden="true"><path d="M3 33 18 6h5l15 27H24l-4-7-4 7H3Z" stroke="#8ef4ce" stroke-width="3" stroke-linejoin="round"/><path d="M13 33 24 14" stroke="#8ef4ce" stroke-width="3"/></svg>Atlas</div>
<span>Research archive</span><strong>Historical simulation only</strong></div></header>
<main>
<section class="head"><div><h1>Weekly relative value</h1><p>Eight Hyperliquid perpetuals · 21 Dec 2025 – 20 Dec 2026 UTC · $10,000 starting equity</p></div><div class="pill">No live authorization</div></section>
<div id="tiles" class="panel tiles"></div>
<section class="panel">
<div class="between"><h2>Return after trading costs</h2>
<div class="switch"><select aria-label="Comparison strategy" id="control"></select><button id="net" aria-pressed="true">Return</button><button id="dd" aria-pressed="false">Drawdown</button></div></div>
<div class="legend"><span>Weekly model</span><span id="peer"></span><span>Double costs</span></div>
<svg role="img" id="chart" aria-label="Daily closing results for the model, selected benchmark and doubled costs"></svg>
<div id="read"></div><input id="day" type="range" min="0" max="364" value="364" aria-label="Inspect daily result">
<p class="note">Use the date slider to inspect daily closes. The risk engine checks each four-hour opening and close and each fill, so its maximum drawdown can exceed the daily closing figure.</p>
</section>
<section class="panel"><div class="between"><h2>Benchmark comparison</h2><span id="checks" class="muted"></span></div><span class="swipe">Swipe the tables to see all columns.</span><div id="performance" class="tablebox"></div><p id="verdict"></p>
<details><summary>Cost assumptions and research checks</summary><div id="gates"></div><p class="note">Each simulated trade includes a 4.5 basis point taker fee and 10 basis points of adverse execution. The stress run doubles both. Each funding hour uses the enclosing four-hour close as its price proxy. Daily mean excess bounds use 14-day blocks and a 1% tail per comparison. The bounds cover this study only.</p></details>
</section>
<section id="followup" class="panel" hidden>
<h2>Did the funding benchmark repeat?</h2>
<p>The seven-day funding spread led the original comparison. A second test applied the same rule to an earlier period on the same eight contracts.</p>
<div class="tablebox" id="replication"></div>
<p id="conclusion"></p>
<details><summary>How much did market selection matter?</summary>
<div class="tablebox" id="exclusions"></div>
<p class="note">Each run removes one contract, ranks the remaining seven again and trades the revised basket for the full original year. The result can differ substantially from subtracting one closed position from the original ledger.</p></details>
</section>
<section class="panel"><h2>Weekly decisions</h2><p>Inspect a forecast, the proposed positions and the following seven days of market returns.</p>
<div class="action"><div class="move"><button id="prev" aria-label="Previous forecast">←</button><strong id="weekLabel"></strong><button id="next" aria-label="Next forecast">→</button></div><span class="money" id="version"></span></div>
<input id="week" type="range" min="0" max="51" value="0" aria-label="Forecast week">
<div class="edge"><div id="case" class="case"></div><div class="tablebox" id="scores"></div></div>
<p class="note">Scores predict returns relative to peers. Targets are weights before account limits and rounding. Subsequent returns include funding and exclude trade costs and stops. A dash indicates an unavailable observation. The last week ends before the full forecast horizon.</p>
<details><summary>Did agreement predict a stronger spread?</summary>
<div id="calibration" class="tablebox"></div><p id="ic" class="note"></p></details>
</section>
<section class="panel"><div class="between"><h2>Profit and loss by asset</h2><span class="money" id="episodes"></span></div><div class="tablebox" id="pnl"></div>
<p class="note">A position episode begins when the portfolio leaves zero inventory and ends when it returns to zero. The price column uses reference prices, with trading costs deducted separately. Funding can be a credit or a debit.</p>
<details><summary>Closed positions</summary><div id="trades" class="tablebox"></div></details>
</section>
<nav><a href="../docs/BASKET.md">Study notes</a><a href="../evidence/basket-design.json">Original design</a><a href="../evidence/basket-results.json">Full results</a><a href="../evidence/basket-diagnostics.json">Decision history</a><a href="../Snapshot.html">Paper dashboard snapshot</a></nav>
</main><script>
'use strict';
const data=/*DATA*/null;
const el=id=>document.getElementById(id), m=data.rows[0], stress=data.stress;
const pct=(v,n=2)=>v==null?'—':(v>0?'+':'')+(100*v).toFixed(n)+'%';
const money=v=>(v<0?'−':'')+'$'+Math.abs(v).toFixed(2);
const color=(v,s)=>'<span class="'+(v<0?'neg':v>0?'pos':'')+'">'+s+'</span>';
const date=(t,year=true)=>new Date(t).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:year?'numeric':undefined,timeZone:'UTC'});
const table=(cols,rows,feature=false)=>'<table><thead><tr>'+cols.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+rows.map((r,i)=>'<tr class="'+(i===0&&feature?'feature':'')+'">'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
const tile=(name,v,note)=>'<div class="tile"><span>'+name+'</span><b>'+v+'</b><small>'+note+'</small></div>';
el('tiles').innerHTML=tile('Model net return',color(m.net,pct(m.net)),money(10000*m.net)+' after costs')+tile('Annualized Sharpe',m.sharpe.toFixed(2),'Daily returns, zero cash rate')+tile('Max drawdown',pct(-m.drawdown),m.halt?'Drawdown stop reached':'At observed marks')+tile('Active decisions',data.decisions.active+' / 52',m.trades+' closed positions');
const peers=data.rows.slice(1);
el('control').innerHTML=peers.map((p,i)=>'<option value="'+i+'">'+p.name+'</option>').join('');
el('control').value=String(peers.indexOf([...peers].sort((a,b)=>b.sharpe-a.sharpe)[0]));
let down=false;
function curve(r){let peak=10000;return r.curve.map(x=>{peak=Math.max(peak,x.equity);return x.equity/(down?peak:10000)-1})}
function draw(){
 const peer=peers[+el('control').value];el('peer').textContent=peer.name;
 const svg=el('chart'), w=svg.clientWidth,h=svg.clientHeight,l=49,r=w-13,t=18,b=h-32;
 const series=[m,peer,stress].map(curve),values=series.flat(),hi=Math.max(0,...values),lo=Math.min(0,...values);
 const span=Math.max(.01,hi-lo), x=i=>l+(r-l)*i/364,y=v=>t+(hi-v)*(b-t)/span;
 let html='';
 for(let j=0;j<=4;j++){const v=hi-span*j/4;html+='<path d="M'+l+' '+y(v)+'H'+r+'" stroke="#e1e8eb"/><text text-anchor="end" x="'+(l-8)+'" y="'+(y(v)+4)+'">'+(v*100).toFixed(1)+'%</text>'}
 html+='<path stroke="#a8bbc6" d="M'+l+' '+y(0)+'H'+r+'"/>';
 for(let i=0;i<=364;i+=w<560?182:91)html+='<text y="'+(h-8)+'" x="'+x(i)+'" text-anchor="'+(i===0?'start':i===364?'end':'middle')+'">'+date(m.curve[i].t,false)+'</text>';
 const cs=['#006c59','#4167b5','#b9662c'],day=Number(el('day').value);
 for(let i of [1,2,0]){
   const d=series[i].map((v,j)=>(j?'L':'M')+x(j).toFixed(1)+' '+y(v).toFixed(2)).join('');
   html+='<path fill="none" stroke="'+cs[i]+'" stroke-width="'+(i===0?2.6:1.8)+'" stroke-linejoin="round" '+(i===2?'stroke-dasharray="5 4"':'')+' d="'+d+'"/>';
 }
 html+='<path d="M'+x(day)+' '+t+'V'+b+'" stroke="#7891a3" stroke-dasharray="2 3"/>';
 for(let i of [1,2,0])html+='<circle cx="'+x(day)+'" cy="'+y(series[i][day])+'" r="4" stroke="white" fill="'+cs[i]+'"/>';
 svg.innerHTML='<g font-size="11" fill="#526780">'+html+'</g>';
 el('read').innerHTML='<time>'+date(m.curve[day].t)+'</time>'+['Model',peer.name,'Double costs'].map((n,i)=>'<span>'+n+' <b>'+pct(series[i][day])+'</b></span>').join('');
}
el('chart').onpointermove=e=>{if(e.pointerType==='touch')return;const z=e.currentTarget.getBoundingClientRect();el('day').value=Math.round(364*(e.clientX-z.x-49)/(z.width-62));draw()};
el('control').onchange=el('day').oninput=window.onresize=draw;
for(let id of ['dd','net'])el(id).onclick=()=>{down=id==='dd';el('net').setAttribute('aria-pressed',String(!down));el('dd').setAttribute('aria-pressed',String(down));draw()};
draw();
el('performance').innerHTML=table(['Portfolio','Net return','Sharpe','Max drawdown','Positions','Fees','Slippage','Funding'],[...data.rows,stress].map(r=>[r===stress?'Model at double costs':r.name,color(r.net,pct(r.net)),r.sharpe.toFixed(2),pct(-r.drawdown),r.trades,money(r.fees),money(r.slippage),money(r.funding)]),true);
const checks={positive_net:'Positive net expectancy',twenty_episodes:'At least 20 closed positions',stable:'No drawdown stop or exposure breach in base and stress runs',positive_stress:'Positive stressed return',risk_adjusted_lead:'Higher Sharpe than all controls',positive_lower_bounds:'Positive lower bounds against all controls',complete_grid:'Complete data',observed_volume:'No simulated quantity exceeds total bar volume'};
el('gates').innerHTML=table(['Check','Result'],Object.entries(data.checks).map(([k,v])=>[checks[k],color(v?1:-1,v?'Pass':'Fail')]));
const total=Object.keys(data.checks).length,pass=Object.values(data.checks).filter(Boolean).length;
el('checks').textContent=pass+' of '+total+' research checks passed';
el('verdict').textContent=(pass===total?'Eligible for further research. ':'Strategy held back. ')+'The dates overlap earlier studies. Instrument selection and historical fill assumptions limit what these results establish.';
if(data.replay){
 const d=data.replay;
 el('followup').hidden=false;
 el('replication').innerHTML=table(['Funding spread','Net return','Sharpe','Max drawdown','Double costs','Positions','Net less best position'],d.rows.map(r=>[r.period,color(r.net,pct(r.net)),r.sharpe.toFixed(2),pct(-r.drawdown),color(r.stress,pct(r.stress)),r.trades,color(r.without,money(r.without))]));
 el('exclusions').innerHTML=table(['Market omitted','Return','Sharpe','Max drawdown','Positions'],d.omitted.map(r=>[r.excluded,color(r.net,pct(r.net)),r.sharpe.toFixed(2),pct(-r.drawdown),r.trades]));
 el('conclusion').textContent='One ARB position earned $1,082.26 of the original $836.23 gain. The earlier test passed '+d.count+' of '+d.total+' checks. The benchmark was chosen after seeing the later results. Both periods remain research only.';
}
function showWeek(){
 const i=+el('week').value,row=data.weekly[i];
 el('prev').disabled=i===0;el('next').disabled=i===51;
 el('weekLabel').textContent='Week '+(i+1)+' · '+date(row.t);
 el('version').textContent='04:00 UTC · '+row.id;
 const act=row.veto?'Risk veto':row.active?'Allocate long and short':'Abstain';
 el('case').innerHTML='<span class="eyebrow">Model decision</span><strong>'+act+'</strong><p>'+row.reason+'.</p><div class="meta"><span>Estimated spread<em>'+pct(row.spread)+'</em></span><span>Above cost<em>'+row.votes+' / 7 fits</em></span></div><p class="note">The model needs a spread above 0.58% and agreement from five staggered fits. The fits share data. Their votes are not probabilities.</p>';
 el('scores').innerHTML=table(['Asset','Forecast','Target','Next 7 days'],[...data.assets].sort((a,b)=>row.scores[b]-row.scores[a]).map(c=>[c,pct(row.scores[c]),row.eligible.includes(c)?color(row.target[c]||0,pct(row.target[c]||0,1)):'Excluded',pct(row.outcomes?.[c])]));
}
el('week').oninput=showWeek;
for(let [id,step] of [['prev',-1],['next',1]])el(id).onclick=()=>{el('week').value=String(+el('week').value+step);showWeek()};showWeek();
const fc=data.forecasts;
el('calibration').innerHTML=table(['Fits above cost','Full weeks','Positive spread','Above 0.58%','Mean spread'],[fc.high_agreement,fc.low_agreement].map((r,i)=>[i?'0 to 4':'5 to 7',r.n,r.positive,r.above_cost,pct(r.mean)]));
el('ic').textContent='The average rank correlation between forecasts and subsequent returns was '+(fc.mean_rank_correlation?.toFixed(3)??'unavailable')+' across '+fc.rank_weeks+' weeks. Spreads assume an unchanged long and short basket for seven days, including weeks when Atlas abstained or a risk limit intervened. This diagnostic excludes fees, slippage and exits.';
el('episodes').textContent=data.wins+' profitable positions out of '+m.trades;
const details=Object.entries(data.contribution).sort((a,b)=>b[1].net-a[1].net);
el('pnl').innerHTML=table(['Asset','Positions','Price','Fees','Slippage','Funding','Net'],details.map(([c,v])=>[c,v.episodes,money(v.gross),money(-v.fees),money(-v.slip),money(v.funding),color(v.net,money(v.net))]));
el('trades').innerHTML=table(['Asset','Side','Open UTC','Close UTC','Reason','Net'],data.positions.map(v=>[v.coin,v.side,date(v.opened),date(v.closed),v.reason,color(v.net,money(v.net))]));
</script></body></html>'''


def followup(report):
    import funding_concentration as fc
    import funding_transfer as ft
    original=json.loads(fc.OUTPUT.read_text())
    earlier=json.loads(ft.RESULT.read_text())
    if original['source']!=digest(report) or earlier['plan']!=ft.plan()['id']:
        raise ValueError('follow-up belongs to another study')
    def brief(period,row,stress,without):
        return dict(period=period,net=row['net'],sharpe=row['sharpe'],drawdown=row['drawdown'],
                    stress=stress['net'],trades=row['trades'],without=without)
    return dict(rows=[
        brief('21 Dec 2025 – 20 Dec 2026',original['base']['row'],original['stress']['row'],
              original['base']['ex_best_usd']),
        brief('24 Nov 2024 – 8 Jun 2025',earlier['rows'][0],earlier['stress'],earlier['excluding_best_usd'])],
        omitted=original['exclusions'],count=sum(earlier['checks'].values()),total=len(earlier['checks']))


if __name__=='__main__':
    report=json.loads(REPORT.read_text())
    if report['lock']!=locked()['id']:
        raise ValueError('study version mismatch')
    write(PAGE,render(report,json.loads(OUT.read_text()),followup(report)).encode())
    print(PAGE)
