"""Offline comparison of the registered trend transfer and its development sample."""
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

from history import ROOT, EVIDENCE, digest, canonical, write, load
from residual_model import check
import residual_transfer as transfer
import residual_search as search
import residual_score as score
import residual_attribution as attribution
import residual_depth as depth
import residual_decisions as decisions
import residual_sensitivity as sensitivity

PAGE=ROOT/'reports'/'Trend.html'


def compact(report, attribution_rows, weekly, comparisons):
    check(not report['approved_for_trading'] and attribution_rows['primary']==digest(report),
          'wrong evidence')
    paths={}
    for label,row in {**report['paths'],**attribution_rows['controls']}.items():
        check(len(row['curve'])==729 and row['curve'][0]['t']==transfer.TEST and
              row['curve'][-1]['t']==transfer.END,'wrong time axis')
        paths[label]={k:row[k] for k in ('net','sharpe','drawdown','halt','trades','expectancy')}
        paths[label]['equity']=[round(c['equity'],6) for c in row['curve']]
        if label in {s[0] for s in score.SCENARIOS}:
            paths[label].update({k:row[k] for k in ('periods','excluding_best','fees','slippage','funding',
                                                     'price_pnl','assets','volume','range_drawdown','cash_ledger')})
    check(len(weekly)==104 and all(x['id']==y['id'] for x,y in
          zip(weekly,attribution_rows['weeks'],strict=True)),'mixed week data')
    check(comparisons['source']==digest(report),'mixed benchmark samples')
    reruns={case:{name:dict(net=v['net'],sharpe=v['sharpe'],halt=v['halt'],
                          equity=[round(c['equity'],6) for c in v['curve']])
                  for name,v in records.items()} for case,records in comparisons['cases'].items()}
    return dict(paths=paths,checks=report['checks'],comparisons=report['comparisons'],decisions=weekly,reruns=reruns,
                omit={k:r['net'] for k,r in report['omit'].items()},
                groups=attribution_rows['groups'],differences=attribution_rows['differences'],
                weeks=[[r['gross'],r['btc_trend'],r['values'][transfer.NAME]['pnl'],
                        r['values'][attribution.MATCH]['pnl']] for r in attribution_rows['weeks']])


def render(dev, held, selected, books):
    check(selected['winner']==transfer.NAME and len(selected['trials'])==16,'different search')
    trials=[[k,*(r['net'] for r in runs),min(r['sharpe'] for r in runs),k in selected['scores']]
            for k,runs in selected['trials'].items()]
    trials.sort(key=lambda r:(not r[-1],-r[-2],r[0]))
    probes={size:{coin:[r[k] for k in ('usable','within_both','within_delay','median_round_trip_bp')]
                  for coin,r in rows.items()} for size,rows in books['observations'].items()}
    payload=dict(development=dev,transfer=held,trials=trials,probes=probes,start=transfer.TEST,
                 refs=list(transfer.REFS),model=transfer.NAME,fixed=attribution.FIXED,matched=attribution.MATCH)
    return TEMPLATE.replace('/*PAYLOAD*/null',canonical(payload).replace('<','\\u003c'))


def run():
    record=json.loads(transfer.RESULT.read_text())
    primary=record['result']
    dev=json.loads((EVIDENCE/'residual-development.json').read_text())
    analysis=json.loads(attribution.EVIDENCE_PATH.read_text())
    selection=json.loads(search.RESULT.read_text())['output']
    books=json.loads(depth.RESULT.read_text())
    check(record['id']==digest([record['created'],primary]) and
          primary['trace']==digest(load(transfer.TRACE)) and primary['source']==digest(transfer.read()) and
          primary['lock']==dev['lock']==score.locked()['id'] and dev['source']==selection['source'] and
          analysis['lock']==attribution.locked()['id'] and books==depth.summarize(load(depth.SAMPLES)),
          'evidence mismatch')
    extra=sensitivity.read()
    page=render(compact(dev,analysis['development'],decisions.report(dev,False),extra['development']),
                compact(primary,analysis['transfer'],decisions.report(primary,True),extra['transfer']),selection,books)
    write(PAGE,page.encode())
    print(PAGE.name,len(page.encode()),'bytes')


TEMPLATE=r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>Atlas · Shorting downtrends</title>
<style>
:root{--bg:#f4f7f8;--ink:#162a40;--muted:#51667a;--edge:#d9e2e8;--green:#007461;--blue:#486abc;--red:#b0433a;--accent:#0c5264}
*{box-sizing:border-box}body{margin:0;background:var(--bg);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:var(--ink);font-variant-numeric:tabular-nums}
main,header>div{width:min(1200px,93%);margin:auto}
header{background:#102037;color:white}header>div,.row,.name,.picker,.legend,.legend span{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header>div{min-height:63px}.name{font-size:21px;letter-spacing:-.6px;font-weight:650;gap:8px}
header small{font-size:13px;color:#b7cddc;padding-left:15px;border-left:1px solid #526779}
header strong{margin-left:auto;color:#94e9d7;font-size:12px}
h1,h2,h3,p{margin:0}h1{font-size:clamp(27px,3.4vw,40px);line-height:1.25;letter-spacing:-1.6px}h2{font-size:19px;line-height:1.4;letter-spacing:-.5px}h3{font-size:15px}p{max-width:92ch;color:var(--muted)}p+p{margin-top:7px}
a{color:var(--accent);font-weight:600}button,select{font:inherit;color:var(--ink);font-weight:550;font-size:13px;padding:8px 11px;background:white;border:1px solid #bfccd6;border-radius:7px;cursor:pointer;max-width:100%}
button:hover{background:#eef2f6}button[aria-pressed=true]{background:var(--ink);color:#fff;border-color:var(--ink)}:focus-visible{outline:3px solid #326bbd;outline-offset:3px}
.row{justify-content:space-between}.picker{gap:5px}.intro{margin:24px 0 17px}.intro p{margin-top:5px}
section,details{margin-bottom:16px;background:white;border:1px solid var(--edge);padding:21px;border-radius:12px;min-width:0}
.note{background:#fff4df;color:#714015;border:1px solid #f2dcb9;border-radius:9px;padding:13px 16px;margin:12px 0 16px;font-size:13px;line-height:1.55}.note b{font-size:14px;margin-right:10px}
.grid{display:grid;gap:16px;grid-template-columns:1.72fr 1fr}.two{grid-template-columns:1fr 1fr}
.tile{padding:0;display:grid;grid-template-columns:repeat(4,1fr)}.tile div{padding:16px 20px}.tile div+div{border-left:1px solid var(--edge)}.tile strong{display:block;font-size:28px;letter-spacing:-1px}
small,.tile span,thead,.kicker,.legend,.read,.helper{font-size:12px;color:var(--muted)}.tile span,thead,.kicker{font-weight:600}.kicker{letter-spacing:1px;text-transform:uppercase;margin:2px 0 5px}.pos{color:var(--green)}.neg{color:var(--red)}
.legend{margin:15px 0 3px;gap:16px;font-weight:600}.legend span{gap:8px}.legend span:before{content:"";width:18px;border-top:3px solid var(--green)}.legend span+span:before{border-color:var(--blue);border-top-style:dashed}
#plot{display:block;width:100%;height:246px;cursor:crosshair;touch-action:pan-y}.read{display:flex;align-items:center;flex-wrap:wrap;gap:12px;background:#f1f5f8;padding:8px 10px;border-radius:6px;color:var(--ink)}input[type=range]{width:100%;margin:10px 0 5px;accent-color:var(--green);cursor:pointer}
.scroll{overflow:auto;margin:12px 0 8px}table{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap;font-size:13px}td,th{padding:8px 9px;border-bottom:1px solid #e6ecf1}th{font-weight:550}th:first-child,td:first-child{text-align:left;padding-left:8px}tbody>tr:last-child>*{border-bottom:0}.hl{background:#e4f6ef}
#criteria div,.cash div{display:flex;justify-content:space-between;align-items:center;gap:10px;border-bottom:1px solid #e8edf0;padding:8px 0;font-size:13px}#criteria{margin:10px 0}#criteria b{font-size:12px}#criteria .fail{color:var(--red);font-weight:600}
#markets td:nth-child(2){width:30%}.track{width:100%;min-width:80px;height:10px;position:relative;background:linear-gradient(to right,transparent 49.5%,#b1bcc6 49.5%,#b1bcc6 50.5%,transparent 50.5%)}.track i{height:100%;position:absolute;border-radius:2px}
.cash{margin:8px 0 13px}.cash div:last-child{font-weight:bold;border-bottom:0}.sub{margin-top:16px}.swipe{display:none}summary{cursor:pointer;font-weight:650;font-size:16px}details p,section>p{margin-top:7px}footer{padding:8px 2px 30px;color:var(--muted);font-size:13px}
@media(max-width:950px){.grid{grid-template-columns:1fr;gap:0}.tile div{padding:14px}.tile strong{font-size:24px}.tile small{font-size:11px}.intro{margin-top:18px}.swipe{display:block}}
@media(max-width:680px){header small{display:none}.tile{grid-template-columns:1fr 1fr}.tile div:nth-child(3){border-left:0}.tile div:nth-child(n+3){border-top:1px solid var(--edge)}.tile div{padding:12px}.tile strong{font-size:23px}section,details{padding:15px}#plot{height:210px}button,select{padding:7px;font-size:12px}h2{font-size:17px}.intro{gap:13px}.note b{display:block}.legend,.read{gap:6px 10px}.kicker{font-size:11px}.read b{width:100%}td,th{padding:7px}.name{font-size:19px}header>div{min-height:52px}p{font-size:13px}}
</style>
</head>
<body>
<header><div><div class="name"><svg aria-hidden="true" width="31" height="31" viewBox="0 0 32 32"><path d="M3 26 15 5l5 9-3 5-2-4-6 11Z" fill="#78e2c5"/><path d="m13 26 9-15 8 15h-6l-2-5-3 5Z" fill="#fff"/></svg>Atlas</div><small>Hyperliquid research</small><strong>Simulation only · $0 allocated</strong></div></header>
<main>
<div class="row intro"><div><div class="kicker">Weekly strategy · 104 weeks</div><h1>Shorting downtrends</h1><p>22 Dec 2024 – 20 Dec 2026 UTC · $10,000 starting equity</p></div>
<div class="picker" aria-label="Instrument sample" role="group"><button id="transfer">Reserved markets</button><button id="development">Development</button></div></div>
<p id="intro"></p>
<div class="note" role="status" id="verdict"></div>
<div class="row"><h2>Simulated performance</h2>
<select id="scenario" aria-label="Candidate simulation"><option value="Downtrends only">Base costs</option><option>Double costs</option><option value="Delayed execution">Four-hour delay</option></select></div>
<section class="tile" style="margin-top:12px" id="metrics" aria-label="Performance"></section>
<div class="grid">
<section><div class="row"><h2>Equity history</h2><div class="picker"><button id="returns">Return</button><button id="drawdown">Drawdown</button></div></div>
<div class="row sub"><label for="ref">Compare with</label><select id="ref"></select></div>
<div class="legend"><span id="key"></span><span id="other"></span></div>
<svg id="plot" role="img" aria-label="Daily equity comparison"></svg>
<div id="reading" class="read"></div>
<input type="range" id="day" min="0" max="728" value="728" aria-label="Daily observation">
<p class="helper">The chart uses daily closes. The headline drawdown also accounts for intraday marks. The model and reference share the same cost and timing assumptions. Reference stress tests were added after the initial result.</p></section>
<section><div class="row"><h2>Validation rules</h2><b id="count"></b></div>
<div id="criteria"></div><p class="helper">All nine rules must pass. The decision always includes all three simulations and all ten benchmarks. No result enables trading.</p></section>
</div>
<div class="grid two">
<section><h2>Sources of profit and loss</h2><div class="cash" id="pnl"></div><p class="helper" id="cashnote"></p><h3 class="sub">Returns by consecutive 26-week period</h3><div id="period" class="scroll"></div></section>
<section><h2>Contribution by market</h2><div id="markets" class="scroll"></div><p class="helper">Net dollars include funding and both trading costs. The last column reruns the base strategy without that market, recomputing signals and weights.</p></section>
</div>
<section>
<div class="kicker">Base costs · primary comparison</div><h2>Was the model better than simpler rules?</h2>
<p id="interpret"></p><div class="scroll" id="refs"></div>
<p class="helper">Excess is the model’s daily return minus the reference, in basis points. The lower bound uses 24,000 paired resamples of 28-day blocks with an adjustment for ten tests. It must exceed zero in every row. Stops remain in effect for each strategy.</p></section>
<details id="stressTable"><summary>How higher costs and later execution affect the benchmarks</summary><p>After scoring the primary test, Atlas reran each reference with the same two stress tests as the model. These additional comparisons cannot change the nine validation rules. Each column reports net return or annualized Sharpe.</p><div class="scroll" id="sensitivity"></div></details>
<section>
<div class="kicker">Additional analysis · base costs</div><h2>Did market selection help?</h2>
<p id="selection"></p><div class="scroll" id="matched"></div>
<p class="helper">Both comparisons use inverse volatility across all eligible markets. One matches the model’s weekly target exposure. The other aims for 6% each week. Actual fills can differ. The split uses the 20-day BTC mean relative to its 60-day mean at the start of the week.</p>
<p id="matchedBounds" class="helper"></p>
</section>
<section>
<div class="kicker">Decision history · base costs</div>
<div class="row"><h2>From signal to position</h2><div class="picker"><button id="prev" aria-label="Previous week">←</button><b id="weeknum"></b><button id="next" aria-label="Next week">→</button></div></div>
<div class="read sub" id="weekly"></div>
<input type="range" id="week" min="0" max="103" value="103" aria-label="Weekly decision">
<p id="execution" class="helper"></p>
<div id="decisions" class="scroll"></div>
<p class="helper">At Sunday 00:00 UTC the rule shorts markets whose 20-day mean close is below the 60-day mean. Volatility is the daily sizing estimate. An excluded market may still require a closing trade. Quantities show the change at 04:00 and holdings immediately afterward. Negative units indicate shorts. Weekly net profit includes changes before 04:00 and all costs through the next Sunday cutoff.</p>
</section>
<details id="method"><summary>How the simulation works</summary>
<p>The model can short eligible markets up to 12% of equity in total. It weights the markets by inverse volatility over the past 56 daily returns. Any weight assigned to a market without a downtrend stays in cash. If estimated daily portfolio volatility exceeds 0.30%, the rule reduces every target by the same fraction.</p>
<p>BTC and at least four other markets must each average $2 million in daily trading volume over seven days. The simulator checks positions at four-hour opens, closes and after fills. It limits daily loss to a 2% trigger and halts at 8% drawdown. Losses can exceed either threshold between checks. The range stress combines adverse highs or lows within each bar, which may occur at different times.</p>
<p>The base case uses a simulated 4.5 bp taker fee and 10 bp slippage per side. Hourly funding uses four-hour closing prices as a proxy for the oracle. The double-cost simulation doubles the fee and slippage. A separate delay test moves weekly rebalancing from 04:00 to 08:00 UTC. Both tests recalculate all trades and stops.</p>
<p>Market selection uses contracts still listed at the research date. Common market moves and the shared calendar limit how much this result tells us about a different period. There are no historical depth or matching records in this simulation. The paper worker remains unchanged.</p></details>
<details id="book"><summary>Public order books · reserved markets</summary>
<p>Six paired observations per market on 20 Dec 2026, spaced 90 seconds apart. Each pair tests selling and buying back from the displayed depth. The delayed prices are measured from the original midpoint, with 4.3 to 5.5 seconds between usable quotes. Two STX spreads were too wide. These brief observations cannot establish historical fill quality.</p>
<div class="scroll" id="quotes"></div><p class="helper">Usable requires both snapshots to pass book and size checks. The 10 bp threshold applies to each side before fees. Median immediate round-trip cost includes fees and uses usable pairs only.</p></details>
<details id="search"><summary>Development search · all 16 alternatives</summary><p>The five qualifying alternatives are ranked by their lowest Sharpe across base costs, doubled costs and a delayed rebalance. Only the first was selected for the reserved markets.</p><div class="scroll" id="trials"></div></details>
<footer>Offline simulation · <a href="../docs/TREND.md">Methods and limitations</a> · <a href="../docs/RESULTS.md">Validation report</a> · <a href="../Snapshot.html">Paper dashboard snapshot</a></footer>
</main>
<script>
'use strict';
const data=/*PAYLOAD*/null;

const $=id=>document.getElementById(id),model=data.model, match=data.matched, fixed=data.fixed;
const minus='−',sign=x=>x<0?minus:x>0?'+':'',fmt=(x,p=2)=>x==null?'—':x.toLocaleString('en-US',{maximumFractionDigits:p,minimumFractionDigits:p}).replace('-',minus);
const pct=(x,p=2)=>x==null?'—':sign(x)+fmt(Math.abs(x)*100,p)+'%',cash=x=>x==null?'—':sign(x)+'$'+fmt(Math.abs(x));
const tone=x=>x>0?'pos':x<0?'neg':'',paint=(v,t)=>'<span class="'+tone(v)+'">'+t+'</span>';
const date=n=>new Date(data.start+86400000*n).toLocaleDateString('en-GB',{timeZone:'UTC',month:'short',day:'numeric',year:'numeric'});
function table(id,heads,rows){
 $(id).innerHTML='<table><thead><tr>'+heads.map(x=>'<th scope="col">'+x+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr'+(r[0]===model?' class="hl"':'')+'><th scope="row">'+r[0]+'</th>'+r.slice(1).map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
}
const rules={expectancy:'Positive net and mean profit',count:'At least 20 closed positions',robust:'Positive in both stress tests',risk:'Risk and bar volume checks',periods:'Three or more profitable periods',concentration:'Positive without the best trade',omissions:'Positive after each omission',sharpe:'Sharpe above all ten references',inference:'All ten lower bounds above zero'};
let sample='transfer',dd=false,coords;
const group=()=>data[sample],current=()=>group().paths[$('scenario').value];
function showPath(){
 const z=current(),ref=$('ref').value,caseName=$('scenario').value,b=caseName===model?group().paths[ref]:group().reruns[caseName][ref],svg=$('plot'),width=svg.clientWidth,height=svg.clientHeight;
 if(!width)return;
 const series=r=>{let high=10000;return r.equity.map(e=>{high=Math.max(e,high);return e/(dd?high:10000)-1})};
 const a1=series(z),a2=series(b);
 const top=Math.max(0,...a1,...a2),bottom=Math.min(0,...a1,...a2);
 const step=Math.max(.005,Math.ceil((top-bottom)/.02)*.005),mx=step*Math.ceil(top/step),mn=Math.min(mx-step,step*Math.floor(bottom/step));
 const x=i=>46+(width-57)*i/728,y=v=>12+(height-42)*(mx-v)/(mx-mn);
 coords={a1,a2,x,y,width,height};
 const line=(x1,y1,x2,y2,c)=>'<line x1="'+x1+'" x2="'+x2+'" y1="'+y1+'" y2="'+y2+'" stroke="'+c+'"/>';
 const txt=(x,y,t,anchor)=>'<text x="'+x+'" y="'+y+'" text-anchor="'+anchor+'" fill="#536b7d" font-size="11">'+t+'</text>';
 let out='';
 for(let i=0;i<=Math.round((mx-mn)/step);i++){
  const value=mn+i*step;
  out+=line(x(0),y(value),x(728),y(value),Math.abs(value)<1e-9?'#99acba':'#e0e7eb')+txt(40,y(value)+4,fmt(Math.round(value*200)/2,Math.abs(value*100-Math.round(value*100))<1e-7?0:1)+'%','end');
 }
 for(const i of (width<455?[0,364,728]:[0,182,364,546,728])){
  out+=txt(x(i),height-6,date(i).slice(3),i===0?'start':i===728?'end':'middle')
 }
 const path=s=>s.map((v,i)=>(i?'L':'M')+x(i).toFixed(2)+' '+y(v).toFixed(2)).join('');
 out+='<path d="'+path(a2)+'" stroke="var(--blue)" stroke-dasharray="5 3" stroke-width="1.7" fill="none"/><path d="'+path(a1)+'" stroke="var(--green)" stroke-width="2" fill="none" stroke-linejoin="round"/><g id="cursor"></g>';
 svg.innerHTML=out;
 $('key').textContent=$('scenario').value===model?model:$('scenario').value;
 $('other').textContent=ref;
 $('returns').setAttribute('aria-pressed',!dd);$('drawdown').setAttribute('aria-pressed',dd);
 showDay();
}
function showDay(){
 const i=+$('day').value,{x,y,height,a1,a2}=coords;
 $('cursor').innerHTML='<path stroke="#56718b" opacity=".7" d="M'+x(i)+' 12V'+(height-30)+'"/>'+[a1,a2].map((a,j)=>'<circle cx="'+x(i)+'" cy="'+y(a[i])+'" r="4" stroke="white" fill="'+(j?'var(--blue)':'var(--green)')+'"/>').join('');
 $('reading').innerHTML='<b>'+date(i)+'</b><span>Model '+pct(a1[i])+'</span><span>Reference '+pct(a2[i])+'</span>';
 $('day').setAttribute('aria-valuetext',$('reading').innerText);
}
function showWeek(){
 const i=+$('week').value,[gross,trend,profit,other]=group().weeks[i];
 const d=group().decisions[i];
 $('prev').disabled=i===0;$('next').disabled=i===103;
 $('weeknum').textContent='Week '+(i+1)+' / 104';
 $('weekly').innerHTML='<b>'+date(7*i)+'</b><span>Short target '+fmt(100*gross)+'%</span><span>BTC mean gap '+pct(trend)+'</span><span>Model '+cash(profit)+'</span><span>Matched '+cash(other)+'</span>';
 $('week').setAttribute('aria-valuetext',$('weekly').innerText);
 $('execution').textContent='Decision '+d.id+' · '+(d.veto?'Risk veto':gross?'Rebalance permitted':'Cash target')+' · Volatility scaling '+fmt(100*d.scale,1)+'%';
 const units=x=>x.toLocaleString('en-US',{maximumFractionDigits:5}).replace('-',minus);
 table('decisions',['Market','Mean gap','Volatility','Target','Change in units','Units held','Funding','Costs','Weekly net'],Object.entries(d.assets).map(([coin,[m,v,w,q,h,f,c,p]])=>[coin,pct(m),fmt(v*100)+'%',w===null?'Excluded':pct(w),units(q),units(h),cash(f),'$'+fmt(c),paint(p,cash(p))]));
}
function scenario(){
 const z=current(),row=group(),ledger=z.cash_ledger;
 const base=$('scenario').value===model;
 for(const option of $('ref').options)option.disabled=!base&&!data.refs.includes(option.value);
 if(!base&&!data.refs.includes($('ref').value))$('ref').value=sample==='transfer'?'Funding spread':'Equal downtrends';
 $('metrics').innerHTML=[['Net return',pct(z.net),cash(ledger.net_usd)+' after costs',tone(z.net)],['Annualized Sharpe',fmt(z.sharpe),'728 daily returns',''],['Max drawdown',fmt(z.drawdown*100)+'%',fmt(z.range_drawdown*100)+'% range stress',''],['Per closed position',cash(z.expectancy),z.trades+' completed positions',tone(z.expectancy)]].map(a=>'<div><span>'+a[0]+'</span><strong class="'+a[3]+'">'+a[1]+'</strong><small>'+a[2]+'</small></div>').join('');
 $('pnl').innerHTML=[['Price change',z.price_pnl],['Hourly funding',z.funding],['Taker fees',-z.fees],['Simulated slippage',-z.slippage],['After all costs',ledger.net_usd]].map(([k,v])=>'<div>'+k+'<b class="'+tone(v)+'">'+cash(v)+'</b></div>').join('');
 $('cashnote').textContent=ledger.fills+' simulated fills and '+fmt(ledger.settlements,0)+' funding settlements. Removing the best position leaves '+cash(z.excluding_best)+'.';
 table('period',['Starting','Net return'],z.periods.map((v,i)=>[date(i*182),paint(v,pct(v))]));
 const names=Object.keys(row.omit),amount=c=>z.assets[c]?.net||0,M=Math.max(1,...names.map(c=>Math.abs(amount(c))));
 table('markets',['Market','Net P&L','USD','If omitted'],names.sort((a,b)=>amount(b)-amount(a)).map(c=>{
 const v=amount(c),len=Math.abs(50*v/M);
 return [c,'<div class="track"><i style="width:'+len+'%;left:'+(v<0?50-len:50)+'%;background:var(--'+(v<0?'red':'green')+')"></i></div>',paint(v,cash(v)),pct(row.omit[c])]}));
 showPath();
}
function change(k){
 sample=k;
 for(const n of ['transfer','development'])$(n).setAttribute('aria-pressed',n===sample);
 const z=group(),v=z.paths[model],n=Object.values(z.checks).filter(Boolean).length;
 const fresh=sample==='transfer';
 $('scenario').value=model;
 $('intro').textContent=(fresh?'Eight markets held out of the search. Dates and the BTC filter overlap development. ':'These eight markets were used to select the strategy. ')+Object.keys(z.omit).join(' · ');
 const verdict=n===9?'Passed the historical screen.':'Failed the historical screen.';
 const failed={sharpe:'A reference matched or beat the model on Sharpe.',inference:'The data do not establish a reliable advantage over all ten references.',periods:'Fewer than three periods earned a profit.',risk:'A risk or volume check failed.',expectancy:'The model lacked positive net expectancy.',robust:'At least one stress test lost money or broke even.',omissions:'Removing one market erased the gain.',concentration:'The gain depended on the best position.',count:'The model closed fewer than 20 positions.'};
 $('verdict').innerHTML='<b>'+(fresh?verdict:'Development sample only.')+'</b> '+n+' of 9 rules passed. '+(n===9?'Forward validation is still required.':Object.keys(failed).filter(k=>!z.checks[k]).slice(0,2).map(k=>failed[k]).join(' '));
 $('count').textContent=n+' / 9';
 $('criteria').innerHTML=Object.entries(rules).map(([k,t])=>'<div class="'+(z.checks[k]?'':'fail')+'">'+t+'<b class="'+(z.checks[k]?'pos':'neg')+'">'+(z.checks[k]?'Pass':'Fail')+'</b></div>').join('');
 const sorted=data.refs.slice().sort((a,b)=>z.paths[b].sharpe-z.paths[a].sharpe);
 $('ref').value=sorted[0];
 table('sensitivity',['Strategy','Base','Double costs','Sharpe at 2×','Delayed','Sharpe if delayed'],[model,...sorted].map(k=>{
 const value=name=>k===model?z.paths[name]:z.reruns[name][k],s=value('Double costs'),l=value('Delayed execution');
 return [k,pct(z.paths[k].net),paint(s.net,pct(s.net)),fmt(s.sharpe),paint(l.net,pct(l.net)),fmt(l.sharpe)]}));
 $('interpret').textContent='The model beat '+sorted.filter(k=>z.comparisons[k].delta>0).length+' of 10 references on Sharpe. '+sorted.filter(k=>z.comparisons[k].lower>0).length+' of 10 adjusted lower bounds were positive.';
 table('refs',['Strategy','Net','Sharpe','Drawdown','Positions','Excess bp/day','Lower bp/day','Stop'],[model,...sorted].map(k=>{
 const r=z.paths[k],c=z.comparisons[k];return [k,paint(r.net,pct(r.net)),fmt(r.sharpe),fmt(100*r.drawdown)+'%',r.trades,c?fmt(10000*c.mean,3):'—',c?paint(c.lower,fmt(c.lower*10000,3)):'—',r.halt?'Halted':'—']}));
 const diff=z.differences[model],timing=z.differences[match],below=z.groups.Below,above=z.groups['At or above'];
 $('matchedBounds').textContent='Lower bounds on mean daily excess across these two tests were '+fmt(10000*diff.lower,3)+' bp for selection and '+fmt(10000*timing.lower,3)+' bp for varying exposure.';
 $('selection').textContent='Choosing specific markets changed the total return by '+fmt(100*diff.net)+' percentage points compared with the matched basket. Varying the basket’s size changed the return by '+fmt(100*timing.net)+' points compared with a fixed 6% target.';
 table('matched',['Strategy','Return','Sharpe','Below · '+below.weeks+' weeks','At or above · '+above.weeks+' weeks'],[model,match,fixed].map(k=>[k,pct(z.paths[k].net),fmt(z.paths[k].sharpe),cash(below.pnl[k]),cash(above.pnl[k])]));
 scenario();showWeek();
}
$('ref').replaceChildren(...[...data.refs,match,fixed].map(k=>new Option(k,k)));
$('ref').onchange=showPath;$('scenario').onchange=scenario;
$('transfer').onclick=()=>change('transfer');$('development').onclick=()=>change('development');
$('drawdown').onclick=()=>{dd=true;showPath()};$('returns').onclick=()=>{dd=false;showPath()};
$('day').oninput=showDay;$('week').oninput=showWeek;
$('prev').onclick=()=>{$('week').stepDown();showWeek()};$('next').onclick=()=>{$('week').stepUp();showWeek()};
$('plot').onpointermove=e=>{const b=$('plot').getBoundingClientRect();$('day').value=Math.round(728*(e.clientX-b.left-46)/(b.width-57));showDay()};
window.addEventListener('resize',showPath);
table('trials',['Strategy','Base','Doubled costs','Delayed','Worst Sharpe','Qualified'],data.trials.map(([k,b,s,l,w,q])=>[k,pct(b),pct(s),pct(l),fmt(w),q?'Yes':'No']));
table('quotes',['Market','Size','Usable','Within 10 bp','After delay','Median bp'],Object.entries(data.probes).flatMap(([size,rows])=>Object.entries(rows).map(([c,r])=>[c,'$'+size,...r.slice(0,3).map(n=>n+' / 6'),fmt(r[3])])));
change('transfer');
</script>
</body>
</html>
'''


if __name__=='__main__':
    run()
