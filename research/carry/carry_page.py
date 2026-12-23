"""Render verified per-leg research results in one self-contained, read-only page."""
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

from history import ROOT,canonical,load,digest,write
from unit_data import check,read
from unit_study import RESULT,TRACE,guarded
from unit_depth import SUMMARY,BOOKS,summarize
import carry_horizon

PAGE=ROOT/'reports'/'Carry.html'


def payload():
    lock,plan=guarded()
    _,coverage=read()
    r=json.loads(RESULT.read_text())
    trace=load(TRACE)
    books=summarize(load(BOOKS))
    trial=json.loads(carry_horizon.RESULT.read_text())
    rule=json.loads(carry_horizon.PLAN.read_text())
    check(rule['definition']==carry_horizon.definition() and
          trial['plan']==rule['id']==digest({k:v for k,v in rule.items() if k!='id'})
          and trial['trace']==digest(load(carry_horizon.TRACE))
          and trial['exploratory'] and not trial['approved_for_trading'],'Invalid duration study')
    check(books==json.loads(SUMMARY.read_text()) and
          r['lock']==lock['id']==trace['lock'] and r['protocol']==plan['id']==trace['plan']
          and r['trace']==digest(trace) and r['coverage']==digest(coverage) and
          not r['approved_for_trading'],'Unmatched transfer reports')
    for coin,account in r['accounts'].items():
        check(account['complete']==coverage['counts'][coin]['complete'],'Coverage changed')
        if not account['complete']:
            continue
        for costs,policies in account['paths'].items():
            for policy,row in policies.items():
                check(abs(row['net']*10000-row['verified']['net_usd'])<1e-6,'Net mismatch')
                row['basis']=sum(e['basis'] for e in row.pop('episodes'))
                del row['closing_equity']
    return dict(study=r,stats=books['stats'],start=books['start'],end=books['end'],duration=trial,
                markets=plan['markets'],counts=coverage['counts'])


def render():
    data=canonical(payload()).replace('<','\\u003c')
    write(PAGE,TEMPLATE.replace('/*DATA*/null',data).encode())
    print(PAGE)


TEMPLATE=r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Atlas · Funding and trading costs</title>
<style>
:root{--ink:#142538;--muted:#56697b;--line:#dce4ea;--navy:#102033;--green:#007864;--red:#b03432}
*{box-sizing:border-box}body{margin:0;font:14px/1.46 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;color:var(--ink);background:#f2f5f8;font-variant-numeric:tabular-nums}
header{background:var(--navy);color:white}main,header>div{width:min(1216px,94%);margin:auto}
.row,.spread,.bar,.tabs{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.spread{justify-content:space-between}.bar{min-height:66px;color:#b9ccdc}.bar b{font-size:24px;line-height:1;color:white;letter-spacing:-1px}.bar span{border-left:1px solid #586879;padding-left:14px}.bar small{margin-left:auto;color:#91f5ce}
h1,h2,h3,p,figure{margin:0}h1{font-weight:660;font-size:clamp(25px,3vw,35px);letter-spacing:-.04em}h2{font-size:18px;letter-spacing:-.025em}h3{font-size:14px}p,small,th{color:var(--muted)}
small,th{font-size:12px}.intro{margin:25px 0 18px}.intro p{max-width:850px}
.tabs{gap:4px}.tabs button{padding:8px 13px}.tabs button[aria-pressed=true]{background:var(--navy);color:#fff;border-color:var(--navy)}
button,select{font:inherit;cursor:pointer;color:inherit;border:1px solid #c9d4de;border-radius:7px;background:#fff;padding:7px 10px}
button:hover{border-color:#556a80}button:focus-visible,select:focus-visible{outline:3px solid #5eb2df;outline-offset:2px}
.note{padding:12px 15px;background:#fff1dc;border:1px solid #ecd9bc;color:#7f470c;border-radius:9px;margin:14px 0}
.grid{display:grid;gap:16px;grid-template-columns:1.72fr 1fr;margin-bottom:16px}
.panel{border-radius:13px;border:1px solid var(--line);background:white;padding:21px;min-width:0}
.metrics{display:grid;grid-template-columns:repeat(4,1fr);padding:0;margin-bottom:16px}
.metrics div{padding:16px 20px}.metrics div+div{border-left:1px solid var(--line)}
.metrics b{display:block;font-size:clamp(22px,2vw,28px);letter-spacing:-.035em}
.pos{color:var(--green)}.neg{color:var(--red)}
.legend{display:flex;gap:14px;flex-wrap:wrap;margin-top:13px;font-size:12px;color:var(--muted)}
.legend span:before{content:"";display:inline-block;width:18px;border-top:3px solid var(--color);margin-right:6px;vertical-align:middle}
.legend span:nth-child(n+3):before{border-top-style:dashed}
.study{color:#5c477e;background:#f4eefb;font-size:12px;font-weight:600;padding:5px 10px;border-radius:5px}
#chart{width:100%;height:230px;display:block;margin-top:5px;cursor:crosshair}
#day{width:100%;accent-color:var(--green);cursor:pointer}.reading{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;margin-top:6px}
.receipt{display:flex;justify-content:space-between;align-items:center;padding:11px 0;gap:12px;border-bottom:1px solid var(--line)}
.receipt:last-child{border:0;font-weight:650}.receipt b{font-size:15px}.receipt i{display:block;height:5px;border-radius:3px;background:currentColor;margin-top:4px}
.receipt>span{flex:1}.receipt>span:first-child{color:var(--muted)}.receipt>span+span{text-align:right}
.caption{font-size:12px;line-height:1.55;margin-top:13px}.stack{margin-bottom:16px}
.scroll{overflow-x:auto;margin-top:14px}table{border-collapse:collapse;white-space:nowrap;width:100%;text-align:right;font-size:13px}
td,th{padding:11px 10px;border-bottom:1px solid var(--line)}th{font-weight:550}
tr:last-child td{border:none}td:first-child,th:first-child{text-align:left;font-weight:590;padding-left:9px}
.focus{background:#e8f7f2}.muted{color:var(--muted)}
.audit{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-top:13px}
.audit div{padding:10px 14px;border-radius:7px;background:#f2f5f8}.audit b{display:block}
footer{padding:0 0 26px;color:var(--muted);font-size:12px}
@media(max-width:850px){.grid{grid-template-columns:1fr}.metrics{grid-template-columns:repeat(2,1fr)}.metrics div:nth-child(3){border-left:none}.metrics div:nth-child(n+3){border-top:1px solid var(--line)}.audit{grid-template-columns:1fr 1fr}}
@media(max-width:540px){.bar{font-size:12px;gap:8px}.bar small{font-size:11px}.bar span{padding-left:9px}.bar b{font-size:21px}.intro{margin:16px 0}.panel:not(.metrics){padding:15px}.metrics div{padding:11px}.metrics small{font-size:11px}.row,.spread{gap:8px}.tabs button{font-size:13px;padding:7px 10px}
.audit{grid-template-columns:1fr}.audit div{display:flex;justify-content:space-between;gap:8px}.reading{gap:6px 12px}.reading b{width:100%}
table,tbody{display:block;white-space:normal}thead{display:none}tr{display:grid;grid-template-columns:1fr 1fr;gap:6px;border-top:1px solid var(--line);padding:12px 8px}td{display:block;padding:0;text-align:left;border:none}td:first-child{grid-column:1/-1;padding:0;font-size:15px}td+td:before{content:attr(data-label);display:block;font-size:11px;color:var(--muted)}}
</style></head>
<body><header><div class="bar"><b>Atlas</b><span>Funding research</span><small>Offline replay</small></div></header>
<main>
<div class="intro"><h1>Can funding cover both trades?</h1>
<p>Buy spot and short the same quantity on the perpetual market. Compare a 28-day funding forecast with two simpler rules and cash over 264 days.</p></div>
<div class="spread">
<div class="tabs" aria-label="Markets"><button id="primary">New markets</button><button id="diagnostic">Prior markets</button></div>
<div class="tabs" aria-label="Costs"><button id="base">Base costs</button><button id="stress">Double costs</button></div>
</div>
<div id="notice" class="note" role="status"></div>
<section class="panel metrics" id="metrics"></section>
<div class="grid">
<section class="panel"><div class="spread"><h2>Cumulative return after costs</h2><small>31 Mar – 20 Dec 2026 · UTC</small></div>
<div id="legend" class="legend"></div>
<svg id="chart" role="img" aria-label="Cumulative returns of three strategies and the cash baseline"></svg>
<input id="day" aria-label="Observation date" type="range" min="0" max="264" step="1" value="264">
<div class="reading" id="reading"></div></section>
<section class="panel"><div class="spread"><h2>Profit breakdown</h2><select id="policy" aria-label="Strategy breakdown"></select></div>
<div id="money"></div><p class="caption">The basis is the price difference between the perpetual and spot. Funding and changes in this difference contribute separately. Negative amounts reduce equity.</p></section>
</div>
<section class="panel stack"><h2>Strategy comparison</h2><div class="scroll"><table id="policies"></table></div>
<p class="caption" id="comparison"></p></section>
<section class="panel stack"><div class="spread"><h2 id="markets">Market contributions</h2><small>Separate $10,000 accounts · No transfers</small></div>
<div class="scroll"><table id="assets"></table></div><p class="caption" id="depth"></p></section>
<section class="panel stack"><h2>Review criteria</h2><p id="context" class="caption"></p><div id="gates" class="audit"></div></section>
<section class="panel stack"><div class="spread"><h2>What if a hedge closes early?</h2><span class="study">Exploratory follow-up</span></div>
<p class="caption">The original forecast assumes 28 days of funding. After seeing the results, we tested a rule that reduces the forecast using the previous 90 days of market eligibility. The table compares its estimate at the original entry dates with the actual holding periods.</p>
<div class="scroll"><table id="duration"></table></div><p class="caption" id="insight"></p></section>
<footer>Public Hyperliquid data · Historical simulation only · No authorization to trade</footer>
</main>
<script>
const raw=/*DATA*/null, report=raw.study, $=id=>document.getElementById(id);
const names=['Forecast carry','Continuous hedge','Trailing seven days','Cash'],colors=['#007864','#325cad','#b56222','#748596'];
let group='primary',cost='base',which=names[0];
const decimal=(v,n=2)=>v==null?'—':v.toLocaleString('en-US',{minimumFractionDigits:n,maximumFractionDigits:n});
const pct=v=>decimal(v*100,3)+'%', usd=v=>v==null?'—':(v<0?'−':'')+'$'+decimal(Math.abs(v)),tone=v=>v>1e-9?'pos':v< -1e-9?'neg':'';
const date=t=>new Date(t).toLocaleDateString('en-GB',{timeZone:'UTC',day:'numeric',month:'short'});
function table(id,headers,rows){
  $(id).innerHTML='<thead><tr>'+headers.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr class="'+(r[0]===which?'focus':'')+'">'+r.map((c,i)=>'<td data-label="'+headers[i]+'">'+c+'</td>').join('')+'</tr>').join('')+'</tbody>';
}
function chart(){
  const el=$('chart'),w=Math.max(230,el.clientWidth),h=230,d=report[group],i=+$('day').value;
  const paths=names.map(k=>d.paths[cost][k].equity.map(v=>v/d.initial-1)),vals=paths.flat();
  let lo=Math.min(...vals),hi=Math.max(...vals),span=hi-lo||.001;
  lo-=.1*span;hi+=.1*span;
  const x=j=>64+j*(w-78)/264,y=v=>9+(hi-v)/(hi-lo)*(h-34);
  let svg='';
  for(let k=0;k<=4;k++){
    const v=lo+(hi-lo)*k/4;
    svg+='<path stroke="#e4eaf0" d="M64 '+y(v)+' H'+(w-14)+'"/><text x="56" y="'+(y(v)+4)+'" fill="#586879" text-anchor="end" font-size="11">'+decimal(v*100,Math.abs(span)<.002?3:2)+'%</text>';
  }
  for(const j of (w<420?[0,132,264]:[0,66,132,198,264]))svg+='<text fill="#586879" font-size="11" x="'+x(j)+'" y="226" text-anchor="'+(j===264?'end':j===0?'start':'middle')+'">'+date(report.start+j*86400000)+'</text>';
  for(const k of [3,1,2,0]){
    const a=paths[k];
    svg+='<path d="'+a.map((v,j)=>(j?'L':'M')+x(j).toFixed(2)+' '+y(v).toFixed(2)).join(' ')+'" fill="none" stroke="'+colors[k]+'" stroke-width="'+(k?1.65:2.3)+'" stroke-dasharray="'+(k===3?'3 4':k===2?'6 3':'none')+'"/>';
  }
  svg+='<path d="M'+x(i)+' 5 V203" stroke="#8894a5" stroke-dasharray="3 3"/>';
  paths.slice(0,3).forEach((p,k)=>svg+='<circle r="3" cx="'+x(i)+'" cy="'+y(p[i])+'" fill="'+colors[k]+'"/>');
  el.setAttribute('viewBox','0 0 '+w+' '+h);el.innerHTML=svg;
  const day=date(report.start+i*86400000);
  $('day').setAttribute('aria-valuetext',day+' 2026');
  $('reading').innerHTML='<b>'+day+'</b>'+paths.slice(0,3).map((a,k)=>'<span style="color:'+colors[k]+'">'+['Forecast','Continuous','Trailing'][k]+' '+pct(a[i])+'</span>').join('');
}
function render(){
  const d=report[group],paths=d.paths[cost],m=paths[names[0]],row=paths[which];
  for(const key of ['primary','diagnostic','base','stress'])$(key).setAttribute('aria-pressed',String(key===group||key===cost));
  $('notice').textContent=group==='primary'?'No promotion. WLD had no spot candles. Its $10,000 stayed in cash throughout the test.':'Diagnostic only. Earlier tests already used BTC, ETH and SOL perpetual histories. Their spot series were new to this test.';
  $('metrics').innerHTML=[['Forecast net',pct(m.net),usd(m.net_usd)+' after costs',m.net],['Sharpe ratio',decimal(m.sharpe),'Annualized daily returns'],['Net per episode',usd(m.expectancy),m.trades+' completed positions',m.expectancy],['Drawdown',pct(m.drawdown),'Daily closing equity']].map(r=>'<div><small>'+r[0]+'</small><b class="'+tone(r[3])+'">'+r[1]+'</b><small>'+r[2]+'</small></div>').join('');
  const items=[['Funding',row.funding],['Basis change',row.basis],['Fees',-row.fees],['Slippage',-row.slippage],['Net result',row.net_usd]],max=Math.max(.01,...items.map(r=>Math.abs(r[1])));
  $('money').innerHTML=items.map(([label,v])=>'<div class="receipt"><span>'+label+'</span><span class="'+tone(v)+'"><b>'+usd(v)+'</b><i style="width:'+Math.abs(v)/max*100+'%;margin-left:auto"></i></span></div>').join('');
  table('policies',['Policy','Net USD','Return','Sharpe','Drawdown','Episodes','Net per episode'],names.map(p=>{
    const q=paths[p];return [p,usd(q.net_usd),pct(q.net),decimal(q.sharpe),pct(q.drawdown),q.trades,usd(q.expectancy)]}));
  $('comparison').textContent=(cost==='base'?'Estimated round trip per hedge is 35 basis points. ':'Fees and slippage are both doubled, and every decision is replayed. ')+(paths[names[1]].equity.every((v,i)=>v===paths[names[2]].equity[i])?'The continuous and trailing rules followed identical paths in this group. ':'')+'Cash earns zero interest. A dash indicates no completed positions or no measurable variation.';
  $('markets').textContent=which+' by market';
  table('assets',['Perpetual / spot','Net USD','Funding','Fees + slippage','Episodes','Limit breaches','Quoted samples','Cost in bp'],d.members.map(c=>{
    const acct=report.accounts[c],q=acct.complete?acct.paths[cost][which]:null,s=raw.stats[c];
    return [c+' / '+raw.markets[c].token,q?usd(q.net*10000):'Held cash',q?usd(q.funding):'—',q?usd(q.fees+q.slippage):'—',q?q.trades:'—',q?q.exposure.breaches:'—',s.usable+' of '+s.observed,decimal(s.median_bp)]}));
  $('depth').textContent='Limit breaches count sampled marks, including marks before a reduction. The last two columns are independent observations on 20 December 2026. They show usable $1,700 quotes per leg and median round-trip cost at quoted prices, including base fees. These snapshots cannot establish historical fills.';
  $('context').textContent='The screen evaluates base returns, cost stress and all controls together. Selecting a different strategy or cost case leaves these checks unchanged. Only the new markets can count toward the transfer test.';
  const labels={complete:'Complete histories',episodes:'20 closed episodes',positive:'Positive expectancy',stress:'Profit at double costs',risk_adjusted:'Sharpe lead',paired:'Positive lower bounds',risk:'Risk limits held',breadth:'Two profitable markets',leave_one_out:'Profit after each omission'};
  $('gates').innerHTML=Object.entries(labels).map(([k,v])=>'<div>'+v+'<b class="'+(d.checks[k]?'pos':'neg')+'">'+(d.checks[k]?'Passed':'Failed')+'</b></div>').join('');
  const trial=raw.duration,rr=trial.groups[group][cost];
  table('duration',['Market','Original trades','Median held','Median estimated','Revised trades','Revised net USD'],d.members.map(c=>{
    const a=trial.accounts[c],q=a.earlier,next=a.paths?.[cost];
    if(!q)return [c,'Held cash','—','—','0','$0.00'];
    const days=v=>v==null?'—':decimal(v,1)+' days';
    return [c,q.trades,days(q.actual_median_days),days(q.model_median_days),next.trades,usd(next.net*10000)]}));
  $('insight').textContent='Holding periods and estimates use the original base-cost entries. The revised rule earned '+usd(rr.net_usd)+' from '+rr.trades+' completed positions at '+(cost==='stress'?'double':'base')+' costs. '+(rr.trades===0?'All funds stayed in cash. No expectancy can be estimated.':'The sample is too small for promotion.')+' This follow-up reused the same historical dates.';
  chart();
}
$('legend').innerHTML=names.map((n,i)=>'<span style="--color:'+colors[i]+'">'+n+'</span>').join('');
$('policy').innerHTML=names.map(n=>'<option>'+n+'</option>').join('');
for(const k of ['primary','diagnostic'])$(k).onclick=()=>{group=k;render()};
for(const k of ['base','stress'])$(k).onclick=()=>{cost=k;render()};
$('policy').onchange=e=>{which=e.target.value;render()};
$('day').oninput=chart;
$('chart').onpointermove=e=>{if(e.pointerType==='mouse'){const box=$('chart').getBoundingClientRect();$('day').value=Math.round((e.clientX-box.left-64)*264/(box.width-78));chart()}};
window.addEventListener('resize',chart);
render();
</script></body></html>'''


if __name__=='__main__':
    render()
