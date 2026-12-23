"""Render a local observer dashboard. No API, credentials or model actions."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from flow_alpha import CALIBRATION, MODELS, NAMES, RICH, PLAIN
from history import canonical,write,COINS


def slim(event):
    fc=event['forecast']
    out=event['outcome']
    models={}
    for name in MODELS:
        action=fc['policies'][name]['action'] if fc else None
        r=out['accounts'][name] if out else None
        models[name]=dict(target=action,est=fc['policies'][name]['estimates'] if fc else {},
                          net=r['net'] if r else None,reason=r['reason'] if r else None)
    return dict(cut=event['t'],published=event['published'],problem=event['issue'],
                id=fc['id'][:16] if fc else None,rows=models,training=fc['hours'] if fc else None,
                actual=out['label']['y'] if out else None,
                inputs=fc['features'] if fc else None,weights=fc['policies'][RICH]['weights'] if fc else None)


def render(cfg,row,events):
    report=row['report']
    series=[slim(e) for e in events]
    context=dict(start=cfg['start'],scoring=cfg['scoring'],end=cfg['end'],checked=row['checked'],
                 synthetic=cfg['policy']=='synthetic-only',
                 data=series,report=report,main=RICH,price=PLAIN,features=list(NAMES),
                 list=list(MODELS),coins=list(COINS),minimum=CALIBRATION,prefix=row['study'][:16])
    return PAGE.replace('/*data*/null',canonical(context).replace('<',r'\u003c'))


def save(root,cfg,row,events):
    write(root/'reports'/'Flow.html',render(cfg,row,events).encode())


PAGE=r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Atlas · Intraday forecasts</title>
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
.foot{border-top:1px solid var(--line);padding:14px 24px;font-size:13px;color:var(--quiet)}
.step{gap:8px}
.step button{border:1px solid var(--line);height:33px;line-height:1}
.step b{min-width:135px;text-align:center;font-size:14px}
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
footer{margin:22px 0}
footer a{margin-right:16px}
@media(max-width:800px){
 .pad{padding:17px}.foot{padding:12px 17px}
 main{padding:21px 0 30px}
 .kpis,.weekInfo{grid-template-columns:1fr 1fr}
 .kpis div+div{padding-left:13px}
 .kpis div:nth-child(3){border:0;padding-left:0}
 .weekInfo{padding:13px 17px}
 .tabs button{padding:7px 9px;font-size:12px}
 header>p{font-size:14px}
 nav span{display:none}
 table,tbody{display:block}
 thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
 tr{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px;padding:13px 17px;border-top:1px solid var(--line)}
 tbody tr td,tbody tr td:first-child,tbody tr td:last-child{padding:0;text-align:left;white-space:normal;overflow-wrap:anywhere;border:0}
 td:first-child{grid-column:1/-1;font-weight:600}
 td:not(:first-child):before{display:block;content:attr(data-col);font-size:11px;color:var(--quiet);font-weight:420}
}
.stage{background:#e3f2ec;color:#126050;border-radius:8px;padding:7px 12px;font-size:13px;font-weight:620}
h2+p,.explain{font-size:14px;color:var(--quiet);margin-top:6px}
#state{margin-top:14px;font-size:14px}
#progress{height:8px;background:#dfebec;border-radius:6px;overflow:hidden}
#progress i{display:block;height:100%;background:var(--green)}
.track{display:grid;grid-template-columns:repeat(3,1fr);gap:18px}
.track div{border-top:2px solid #d7e4e6;padding-top:10px}
.track div.on{border-color:var(--green)}
.track small{display:block;margin-top:4px}
.track b{font-size:14px}
#slider{display:block;width:100%;accent-color:#0b7c65;margin:18px 0}
#summary{background:#e8f4f0;padding:14px 24px}
#numbers{display:grid;grid-template-columns:1fr 1fr;gap:12px}
#numbers>div{background:#edf3f3;border-radius:10px;padding:14px}
#numbers b{display:block;font-size:24px}
#features{display:grid;grid-template-columns:1fr 1fr;gap:24px}
#features div div{display:grid;grid-template-columns:120px 1fr 75px;gap:8px;font-size:13px;margin:7px 0;align-items:center}
.track2{background:linear-gradient(to right,transparent 49.7%,#839298 49.7%,#839298 50.3%,transparent 50.3%);height:19px;position:relative}
.track2 i{position:absolute;top:3px;height:13px;border-radius:2px}
#features em{font-style:normal;text-align:right}
[hidden]{display:none!important}
.step button{background:white;font-size:16px}
.step b{min-width:150px}
#status{font-size:13px}
@media(max-width:650px){
 .track,#numbers,#features{grid-template-columns:1fr}
 .track{gap:8px}
 .track small{display:inline;margin-left:5px}
 #features div div{grid-template-columns:95px 1fr 68px}
 #summary{padding:14px 17px}
}
</style></head><body>
<nav><div><strong><i></i> Atlas <span>/ Intraday research</span></strong><b id="mode">Observation only</b></div></nav>
<main>
<header><div class="between"><h1>Does market depth help?</h1><b class="stage" id="stage"></b></div>
<p>Two models forecast the same 45-minute BTC and ETH moves. One sees prices alone. The other also sees the order book, open interest, turnover, funding, the mark and oracle prices, and reported liquidations.</p>
<p class="small" id="status"></p></header>
<section class="panel pad">
<div class="between"><h2>Forward trial</h2><span id="clock" class="small"></span></div>
<div class="kpis" id="counts"></div>
<div id="progress"></div><p id="state"></p>
<div class="track" style="margin:21px 0 2px" id="track"></div>
</section>
<section class="panel" id="latest">
<div class="pad"><div class="between"><h2>Forecast ledger</h2>
<div class="step"><button id="prev" aria-label="Earlier hour">←</button><b id="when"></b><button id="next" aria-label="Later hour">→</button></div></div>
<p>Choose an hour to compare the recorded proposals with later midpoint changes. The model can decline to trade even when it predicts a direction.</p>
<input type="range" id="slider" min="0" aria-label="Forecast hour"></div>
<div id="summary"></div><div class="scroll" id="actions"></div>
<div id="inputs"><div class="pad"><h2>What the models saw</h2>
<p>Latest values before the selected hour. Pressure averages the last five order book imbalances. Negative pressure indicates more displayed value on the sell side. Liquidation totals may be unavailable.</p></div>
<div class="scroll" id="market"></div></div>
<div class="pad" id="terms"><h2>What moved the forecast?</h2><p>Each bar shows a contribution to the market model in basis points. Negative values favor a short. Positive values favor a long.</p>
<div id="features"></div></div>
<div class="foot" id="seal"></div></section>
<section class="panel">
<div class="pad"><h2>Results after costs</h2>
<p>Each policy has an independent simulated $10,000. A later book determines each fill. Eligible positions close within the same funding hour. Stressed profit charges fees and adverse shortfall a second time on the same fills.</p>
<div id="numbers" style="margin-top:15px"></div></div>
<div id="scores" class="scroll"></div>
<div id="gates" class="foot"></div>
</section>
<section class="panel pad">
<h2>How an hour works</h2>
<div class="track" style="margin-top:15px"><div><b>00–03 min · Forecast</b><small>Use the prior hour. Seal a dated prediction before minute three.</small></div><div><b>04 min · Decide</b><small>Check both sides. Simulate one order at most, on a later book.</small></div><div><b>49 min · Close</b><small>Try to close on subsequent books. Carry any unresolved quantity into the safety review.</small></div></div>
</section>
<footer id="footer"></footer>
</main>
<script>
"use strict";
const data=/*data*/null;
const r=data.report, all=data.data, forecasts=all.filter(e=>e.cut<data.end);
const el=id=>document.getElementById(id),stamp=t=>new Date(t).toISOString().slice(0,16).replace("T"," ");
const date=t=>stamp(t).slice(0,10), fmt=(x,k=2)=>x==null?'—':Number(x).toFixed(k);
const money=x=>x==null?'—':(x<0?'−$':'$')+fmt(Math.abs(x));
const bp=x=>x==null?'—':fmt(x)+' bp';
function table(id,head,rows){
 el(id).innerHTML='<table><thead><tr>'+head.map(s=>'<th>'+s+'</th>').join('')+'</tr></thead><tbody>'+rows.map(v=>'<tr'+(v[0]===data.main?' class="highlight"':'')+'>'+v.map((s,j)=>'<td data-col="'+head[j]+'">'+s+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
}
el('stage').textContent=({learning:'Learning',evaluation:'Forward scoring',scheduled:'Scheduled',finished:'Study ended'})[r.phase];
if(data.synthetic){el('mode').textContent='Synthetic rehearsal';el('stage').textContent='No real returns'}
el('status').textContent='Last report '+stamp(data.checked)+' UTC · Study '+data.prefix;
el('clock').textContent='All times UTC';
const elapsed=r.completed||0, progress=100*elapsed/((data.end-data.start)/3600000);
el('progress').innerHTML='<i style="width:'+progress+'%"></i>';
el('counts').innerHTML=[['Completed hours',elapsed],['Scored hours',r.scored],['Paired predictions',r.paired_predictions||0],['Invalid records',r.issues||0]].map(([k,v])=>'<div><small>'+k+'</small><b>'+v+'</b></div>').join('');
el('track').innerHTML=[['Collect labels',data.start],['Start scoring',data.scoring],['Final review',data.end]].map(([k,t])=>'<div class="'+(t<=data.checked?'on':'')+'"><b>'+k+'</b><small>'+stamp(t)+'</small></div>').join('');
function freshness(){
 const t=Date.now(),deadline=data.start+all.length*3600000+180000;
 const late=t>=deadline&&r.phase!=='finished';
 el('state').className=late||r.valid_to_date===false?'down':'';
 el('state').textContent=late?'This copy is past its next publication deadline. Reopen the installed report and verify the observer.':
 r.valid_to_date===false?'Incomplete evidence. This comparison cannot pass the research screen.':
 r.phase==='scheduled'?'The first forecast record is due by '+stamp(data.start+180000)+' UTC.':
 r.phase==='learning'?'The first '+data.minimum+' hours collect outcomes for fitting. No calibration return counts toward the comparison.':
 r.phase==='finished'?'The prospective study has ended. Review the results below.':
 'One paired observation per market and hour. Both models use the same entry cost threshold and sizing rule.';
}
freshness();setInterval(freshness,30000);
el('latest').hidden=!forecasts.length;
let idx=forecasts.length-1;
function show(index){
 idx=index;
 const a=forecasts[idx], b=all[idx+1], rich=a.rows[data.main];
 el('prev').disabled=idx===0;el('next').disabled=idx===forecasts.length-1;
 el('slider').value=idx;
 el('when').textContent=stamp(a.cut);
 el('summary').textContent=a.problem?'Invalid record · '+a.problem:!a.id?'Missing record':
  a.training+' completed training hours · '+(a.training<data.minimum?'Collecting outcomes':
  rich.target?(rich.target.side>0?'Long ':'Short ')+rich.target.coin+' · '+money(rich.target.usd):'No market position proposed');
 const decision=s=>!a.id?'Missing':a.training<data.minimum?'Learning':!s.target?'Flat':(s.target.side>0?'Long ':'Short ')+s.target.coin+' · '+money(s.target.usd);
 table('actions',['Model','BTC forecast','ETH forecast','Proposal','Result','Net'],data.list.map(name=>{
  const s=a.rows[name],done=b?.rows[name];
  return [name,bp(s.est.BTC?.width!=null?s.est.BTC.score:null),bp(s.est.ETH?.width!=null?s.est.ETH.score:null),decision(s),done?.reason||'—',money(done?.net)];
 }));
 el('seal').textContent='Published '+(a.published?stamp(a.published)+' UTC':'without a receipt')+' · Model record '+(a.id||'missing')+' · Later midpoint changes '+(b?.actual?'BTC '+bp(b.actual.BTC)+' and ETH '+bp(b.actual.ETH):'unavailable');
 el('inputs').hidden=!a.inputs;
 if(a.inputs){
  const usd=x=>x==null?'—':'$'+Number(x).toLocaleString('en-US',{maximumFractionDigits:0});
  table('market',['Market','Midpoint','Hour move','Pressure','Open interest','24h turnover','Funding','Liquidations'],data.coins.map(c=>{
    const z=a.inputs[c],v=z.last,l=v.liquidations;
    return [c,money(v.mid),bp(z.move_bp),fmt(z.pressure*100,1)+'%',fmt(v.oi,1),usd(v.turnover),fmt(v.funding_bp,3)+' bp',l?usd(l.long+l.short):'Unknown'];
  }));
 }
 el('terms').hidden=!a.weights;
 if(a.weights){
  const features=data.coins.map(c=>a.inputs[c].x.map((v,j)=>v*a.weights[j]));
  const max=Math.max(...features.flat().map(Math.abs),.01);
  el('features').innerHTML=features.map((values,k)=>'<div><h3 style="margin:16px 0">'+data.coins[k]+' · '+bp(rich.est[data.coins[k]].score)+'</h3>'+values.map((v,j)=>'<div><span>'+data.features[j].replaceAll('_',' ')+'</span><span class="track2"><i style="width:'+Math.abs(v)*50/max+'%;'+(v>=0?'left:50%;background:#047960':'right:50%;background:#b2523c')+'"></i></span><em>'+fmt(v)+'</em></div>').join('')+'</div>').join('');
 }
}
el('slider').max=Math.max(0,idx);el('slider').oninput=e=>show(+e.target.value);
el('prev').onclick=()=>show(idx-1);el('next').onclick=()=>show(idx+1);
if(forecasts.length)show(idx);
el('numbers').innerHTML=[data.main,data.price].map(k=>'<div><small>'+k+' · Mean absolute error</small><b>'+bp(r.mae_bp?.[k])+'</b></div>').join('');
table('scores',['Policy','Trades','Net','Stressed','Per trade','Sharpe','Max drawdown','Lower bound'],data.list.map(k=>{
 const v=r.scored?r.policies[k]:null;
 return [k,v?.trades??'—',money(v?.net),money(v?.stress),money(v?.mean),fmt(v?.sharpe),v?.worst==null?'—':fmt(100*v.worst)+'%',bp(r.lower_daily?.[k]==null?null:10000*r.lower_daily[k])];
}));
el('gates').textContent=r.phase!=='finished'?'Sharpe needs ten complete days. Adjusted lower bounds for daily excess return are withheld until the final 90-day review.':r.screen?'Research criteria met. Independent verification and authorization are still required.':'Research criteria unmet. '+Object.keys(r.tests||{}).filter(k=>!r.tests[k]).join(' · ');
el('footer').textContent='This report uses locally archived public quotes. Simulated decisions add no paper hours, send no orders and confer no trading authority.';
</script></body></html>"""

