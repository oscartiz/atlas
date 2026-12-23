"""Render the offline BTC comparison. No account reads and no remote data in this page."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from pathlib import Path
from json import dumps
import sys
import factor_model as m
import factor_audit as audit
import factor_data as d
from residual_model import check

PAGE=_ATLAS_ROOT/'reports'/'Factor.html'


def package(attribution,r,signals,coverage,dev,execution,tape,orders):
    cards={}
    for label,table in r['rows'].items():
        rows={}
        for name,v in table.items():
            rows[name]=dict(**{k:v[k] for k in ('net','drawdown','sharpe','btc_beta','trades',
                                                  'expectancy','halt','loss_days','max_gross')},
                            pnl=[y['equity']-10000 for y in v['curve']])
        cards[label]=dict(data=rows,**attribution['scenarios'][label])
    forecasts=[]
    for point in signals:
        inputs=point['base']['inputs']
        forecasts.append(dict(t=point['asof'],id=point['id'],beta=point['beta'],raw=point['raw_beta'],
            usable=point['usable'],eligible=point['base']['eligible'],scale=point['base']['scale'],
            down=[c for c,x in inputs.items() if x['eligible'] and x['down']],
            weights=point['policies'][m.NAME]))
    observed=[w[0]['received'] for w in tape['windows']]
    quotes=[]
    for frames in tape['windows']:
        initial=frames[0].get('books',{})
        quotes.append({c:[x['bids'][0][0],x['asks'][0][0]] for c,x in initial.items()
                       if x.get('bids') and x.get('asks')})
    active=[i for i,s in enumerate(forecasts) if s['weights']]
    check(len(active)==execution['weekly_targets'] and len(observed)==execution['windows'],
          'inconsistent execution windows')
    groups={}
    for pct in execution['results']:
        paths=[x for x in orders if x['depth']==int(pct)]
        check([(x['week'],x['window']) for x in paths]==[(i,j) for j in range(len(observed))
              for i in active],'orders on wrong targets')
        groups[pct]=[dict(**{k:x[k] for k in ('week','window','entry','blocked','flat','mismatch',
                    'positions','cash','entry_value','retry_needed')},
                    orders=[[o[k] for k in ('frame','coin','qty','limit','filled','canceled',
                                 'result','fee')] for o in x['orders']]) for x in paths]
    metrics=('net','drawdown','sharpe','btc_beta')
    return dict(candidate=m.NAME,baseline=m.MATCH,scenarios=cards,forecasts=forecasts,
        comparisons=list(m.REFS),assets=list(signals[0]['base']['inputs']),
        development={k:{key:dev['results'][k][key] for key in metrics} for k in (m.NAME,m.MATCH)},
        conflicts=len(coverage['conflicts']),phase=r['phase'],checks=r['checks'],tests=r['tests'],
        gates=d.registered()['study']['gates'],passed=r['passes_screen'],blocks=r['blocks'],
        omissions={c:v['net'] for c,v in r['omissions'].items()},
        windows=observed,books=execution['results'],quotes=quotes,paths=groups,source=r['decisions'],
        missing=execution['missing_frames'])


def snapshot():
    args=audit.bind()
    books=audit.receipts(args[1]['decisions'])
    return package(*args,*books)


def render(data):
    raw=dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    return HTML.replace('%%%DATA%%%',raw)


HTML=r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
<title>Atlas · The Bitcoin hedge</title>
<style>
:root{--paper:#f4f4ee;--ink:#132f2a;--muted:#546960;--line:#d9e0d7;--green:#006751;--clay:#ae4d28;--lime:#d9ef89;--card:#fffefa}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
main,header{width:min(1220px,94vw);margin:auto}
main{padding:39px 0 65px}
header,.between,.row,nav,.controls,.tags,.axis,.legend{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
header,.between,.axis{justify-content:space-between}
header{padding:18px 0;border-bottom:1px solid #b7c9bb}
nav{gap:20px;font-size:14px;font-weight:550}
a{color:var(--green);text-underline-offset:4px}nav a{text-decoration:none}a:hover{text-decoration:underline}
.brand{display:flex;align-items:center;gap:10px;font-size:23px;font-weight:750;letter-spacing:-1px}
.logo{width:28px;height:28px;background:var(--ink);clip-path:polygon(50% 0%,100% 100%,75% 100%,50% 46%,34% 79%,52% 79%,62% 100%,0 100%)}
.eyebrow,.pill,.stamp,label{font:600 11px/1.4 ui-monospace,Menlo,monospace;letter-spacing:1.25px;text-transform:uppercase}
.eyebrow,.stamp,label{color:var(--muted)}
.stamp{padding-left:14px;border-left:1px solid var(--line);letter-spacing:.85px}
h1,h2,h3,p{margin:0}
h1{font:normal clamp(40px,5.3vw,72px)/1.06 Georgia,serif;letter-spacing:-.05em;margin:10px 0 13px}
h2{font-size:23px;letter-spacing:-.65px;line-height:1.3}
h3{font-size:16px}
p{color:var(--muted);max-width:82ch}
p+p{margin-top:9px}
.intro{font-size:17px;max-width:68ch}
.pill{display:inline-flex;align-items:center;gap:8px;background:#f7e2d3;border-radius:16px;padding:7px 13px;color:#8c3519}
.pill:before{content:"";width:7px;height:7px;background:currentColor;border-radius:50%}
.controls{justify-content:space-between;margin:28px 0 14px}
button,select{border:1px solid #becbc2;color:var(--ink);font:inherit;background:var(--card);border-radius:8px;padding:9px 12px;cursor:pointer;max-width:100%}
button:disabled{cursor:default;opacity:.4}
button:hover:not(:disabled),select:hover{border-color:var(--green)}
:focus-visible{outline:3px solid #358a72;outline-offset:3px}
.switch{display:flex;gap:3px;background:#e4e9df;padding:4px;border-radius:12px}
.switch button{background:transparent;border:1px solid transparent;font-size:14px;font-weight:550}
.switch button[aria-pressed=true]{background:var(--ink);color:white}
.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));background:var(--ink);color:white;border-radius:16px;padding:24px 0;margin-bottom:15px}
.metrics>div{padding:0 23px;border-left:1px solid #37564d}
.metrics>div:first-child{border:none}
.metrics .eyebrow{color:#c2d5cc}
.metrics b{display:block;margin:6px 0 2px;font:500 clamp(25px,3.4vw,43px)/1.25 Georgia,serif;letter-spacing:-.02em}
.metrics>div:first-child b{color:var(--lime)}
.metrics small{color:#d6e3db;font-size:13px}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;min-width:0;padding:23px}
.split,.two{display:grid;gap:15px;align-items:stretch}
.split{grid-template-columns:minmax(0,1.75fr) minmax(325px,1fr)}
.two{grid-template-columns:repeat(2,minmax(0,1fr))}
.legend{margin:10px 0 0;font-size:13px;color:var(--muted)}
.legend span:before{content:"";display:inline-block;width:20px;height:3px;margin:0 6px 4px 0;background:var(--green)}
.legend span+span:before{background:var(--clay)}
canvas{display:block;height:244px;width:100%;margin-top:8px;cursor:crosshair;touch-action:pan-y}
.axis{font-size:12px;color:var(--muted);padding-left:49px}
.timeline{display:grid;align-items:center;grid-template-columns:auto 1fr auto;gap:12px;margin-top:15px}
input[type=range]{width:100%;accent-color:var(--green);margin:0;cursor:pointer}
.timeline button{padding:4px 11px;font-size:19px}
.mini{font-size:13px;color:var(--muted);line-height:1.5}
.fact{display:flex;justify-content:space-between;gap:10px;border-bottom:1px solid var(--line);padding:9px 0}
.fact b{text-align:right}
.tags{gap:6px;margin-top:12px}
.tag{padding:3px 8px;border-radius:5px;background:#e2eee8;color:#134739;font:600 12px/1.55 ui-monospace,Menlo,monospace}
.tag.down{color:#813610;background:#fae6d9}
.tag.off{color:#68766f;background:#ededeb;text-decoration:line-through}
.pad{margin-top:15px}
.heading{margin:38px 0 15px}
.heading p{margin-top:6px;font-size:14px}
.scroller{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:14px;white-space:nowrap}
th,td{text-align:right;border-bottom:1px solid var(--line);padding:10px 9px}
th:first-child,td:first-child{text-align:left;padding-left:0}
th:last-child,td:last-child{padding-right:0}
th{font-size:12px;font-weight:550;color:var(--muted)}
td:first-child{font-weight:520}
.highlight td{background:#e9f1e5;font-weight:650}
.highlight td:first-child{padding-left:7px}
td.pos,.pos{color:var(--green)}
td.neg,.neg{color:#a34021}
.gates{display:grid;grid-template-columns:1fr 1fr;gap:0 30px;list-style:none;padding:0;margin:15px 0}
.gates li{display:flex;gap:14px;align-items:flex-start;border-top:1px solid var(--line);padding:10px 0;font-size:14px}
.gates li b{font:600 12px/21px ui-monospace,Menlo,monospace}
.gates span:first-letter{text-transform:uppercase}
.side{display:flex;flex-wrap:wrap;align-items:center;gap:9px;max-width:100%}
.side select{font-size:14px}
#outcome{font-size:16px;font-weight:550}
#path{min-width:0;max-width:100%}
#gateNote{max-width:95ch}
footer{font-size:13px;color:var(--muted);margin-top:28px;display:grid;gap:10px;overflow-wrap:anywhere}
@media(max-width:900px){.split,.two{grid-template-columns:1fr}.metrics>div{padding:0 14px}.metrics .eyebrow{font-size:10px;letter-spacing:.6px}.metrics small{font-size:12px}.intro{font-size:16px}}
@media(max-width:660px){
main,header{width:92vw}main{padding-top:26px}
header{gap:12px;padding-top:12px}nav{font-size:13px;gap:17px}
.card{padding:16px}.gates{grid-template-columns:1fr}.metrics{grid-template-columns:repeat(2,minmax(0,1fr));padding:15px 0;row-gap:18px}
.metrics>div:nth-child(3){border:none}.metrics b{font-size:29px}
h2{font-size:20px}.switch{width:100%}.switch button{flex:1;padding:8px 2px;font-size:12px}
.controls{margin-top:20px}.side{width:100%;justify-content:space-between}.side select{max-width:100%}
canvas{height:210px}
.stamp{font-size:10px}.eyebrow{letter-spacing:1px}.axis{padding-left:40px;font-size:11px}.heading{margin:30px 0 12px}
}
</style></head><body>
<header><div class="row"><span class="brand"><i class="logo"></i>Atlas</span><span class="stamp">Strategy research</span></div>
<nav><a href="#returns">Returns</a><a href="#costs">Costs</a><a href="#checks">Validation</a><a href="#depth">Execution</a></nav></header>
<main>
<div class="between"><div id="dates" class="eyebrow"></div><span id="verdict" class="pill"></span></div>
<h1>The Bitcoin hedge</h1>
<p id="summary" class="intro"></p>
<div id="returns" class="controls"><div class="switch" id="cases" aria-label="Historical scenario"></div>
<div class="side"><label for="reference">Compare with</label><select id="reference"></select></div></div>
<div id="metrics" class="metrics" aria-live="polite"></div>
<div class="split"><section class="card">
<div class="between"><h2>Net profit on $10,000</h2><div class="mini" id="asof"></div></div>
<div class="legend"><span id="fitted"></span><span id="contrast"></span></div>
<canvas id="plot" role="img" aria-label="Daily net profit in dollars. Choose a week with the slider to read values."></canvas>
<div class="axis" id="axis"></div>
<div class="timeline"><button id="prev" aria-label="Previous week">←</button><input id="slider" type="range" min="0" step="1" aria-label="Decision week"><button id="next" aria-label="Next week">→</button></div>
</section>
<section class="card"><div class="between"><span id="week" class="eyebrow"></span><span class="mini" id="weekTime"></span></div>
<h2 id="vote" style="margin:10px 0 4px"></h2>
<div id="coins" class="tags"></div>
<p class="mini" style="margin:8px 0 5px">Orange means falling. Green means flat or rising. A line through a market means it was ineligible.</p>
<div id="decision"></div><p id="note" class="mini pad"></p>
</section></div>
<div id="costs" class="heading"><h2>What the hedge contributed</h2>
<p>The fitted account holds short positions and a long Bitcoin hedge. The matched account takes the same short targets on its own balance. Amounts below are in USD.</p></div>
<div class="two"><section class="card"><h3>Whole period</h3><div id="all" class="scroller"></div><p class="mini pad" id="interaction"></p></section>
<section class="card"><h3 id="selected"></h3><div id="portion" class="scroller"></div><p class="mini pad" id="weekly"></p></section></div>
<section class="card pad"><div class="between"><h2>Risk on the same dates</h2><span id="riskNote" class="mini"></span></div>
<div class="scroller" id="risk"></div><p class="mini pad" id="tails"></p></section>
<section class="card pad"><div class="between"><h2>All strategies</h2><span id="rankNote" class="mini"></span></div>
<div class="scroller" id="ranking"></div><p class="mini pad" id="inference"></p></section>
<section class="card pad" id="checks"><div class="between"><h2>Registered checks</h2><span class="pill" id="count"></span></div>
<p id="gateNote" class="pad"></p><ul class="gates" id="gates"></ul>
<h3>Consecutive 26-week returns</h3><div class="tags" id="blocks"></div>
<h3 class="pad">Returns after excluding each market and refitting</h3><div class="tags" id="omits"></div>
</section>
<div class="heading" id="depth"><div class="between"><h2>Could both sides trade?</h2><div class="switch" id="depths" aria-label="Available depth at execution"></div></div>
<p id="depthNote"></p></div>
<section class="card">
<div id="depthStats" class="scroller"></div>
<p class="mini pad">Remaining depth applies after the first observation. The simulator blocks a basket if any leg fails its initial checks. No fill counts only baskets that passed those checks. An unknown fill stays unresolved. Each path starts flat and has up to two attempts to close.</p>
<div class="between pad"><h3>Entry checks and receipts</h3><div class="side"><label for="path">Inspect a path</label><select id="path"></select></div></div>
<div class="scroller" id="spreads"></div>
<div id="outcome" class="pad"></div><div id="receipts" class="scroller"></div><p class="mini pad" id="residual"></p>
</section>
<footer><p>Offline simulation using Hyperliquid perpetuals. The dates overlap previous research. Selecting markets that still trade can bias results. Funding uses four-hour closes in place of hourly oracle prices. Realized Bitcoin sensitivity is the slope of all daily net returns on daily Bitcoin returns.</p>
<p>See <a href="../docs/FACTOR.md">study notes</a> for the assumptions and <a href="../evidence/factor-result.json">complete historical results</a>. No wallet, orders or paper time.</p>
<span id="seal"></span></footer>
</main>
<script>
const data=%%%DATA%%%;
const el=id=>document.getElementById(id), text=(id,s)=>el(id).textContent=s;
const day=86400000, start=data.forecasts[0].t, N=data.forecasts.length, main=data.candidate, matched=data.baseline;
const date=t=>new Date(t).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'});
const stamp=t=>new Date(t).toISOString().slice(11,19)+' UTC';
const sign=(n,digits)=>Number(n)<-.5*10**-digits?'−':'';
const number=(v,k=2)=>v==null?'—':sign(v,k)+Math.abs(+v).toLocaleString('en-US',{minimumFractionDigits:k,maximumFractionDigits:k});
const usd=(v,k=2)=>v==null?'—':sign(v,k)+'$'+number(Math.abs(+v),k);
const pct=v=>v==null?'—':number(100*v)+'%';
const cell=v=>'<span class="'+(v>.005?'pos':v<-.005?'neg':'')+'">'+usd(v)+'</span>';
const facts=(k,v)=>'<div class="fact"><span>'+k+'</span><b>'+v+'</b></div>';
const tag=(s,cls='')=>'<span class="tag '+cls+'">'+s+'</span>';
function table(id,header,rows,hot=''){
 const line=(array,kind)=>array.map(t=>'<'+kind+'>'+t+'</'+kind+'>').join('');
 el(id).innerHTML='<table><thead><tr>'+line(header,'th')+'</tr></thead><tbody>'+
 rows.map(row=>'<tr class="'+(row[0]===hot?'highlight':'')+'">'+line(row,'td')+'</tr>').join('')+'</tbody></table>';
}
let scenario='Base', benchmark=matched, week=Math.max(0,data.forecasts.findLastIndex(x=>Object.keys(x.weights).length)), depth='100';
function buttons(id,options,initial,change){
 for(const [value,name] of options){
  const btn=document.createElement('button');
  btn.textContent=name;btn.setAttribute('aria-pressed',value===initial);
  btn.onclick=()=>{for(const x of el(id).children)x.setAttribute('aria-pressed',x===btn);change(value)};
  el(id).append(btn)
 }
}
function choose(i){
 week=Math.max(0,Math.min(N-1,i));el('slider').value=week;
 el('prev').disabled=week===0;el('next').disabled=week===N-1;
 const s=data.forecasts[week],scenarioInfo=data.scenarios[scenario],w=scenarioInfo.weeks[week];
 const picked=Object.keys(s.weights).length>0;
 const label=w.veto?'Risk veto':!s.usable?'Liquidity filter failed':!picked?'No majority':'Simulated target';
 text('week','Week '+(week+1)+' of '+N);
 text('weekTime',date(s.t));
 text('vote',s.down.length+' of '+s.eligible.length+' markets falling');
 el('coins').innerHTML=data.assets.map(c=>tag(c,!s.eligible.includes(c)?'off':s.down.includes(c)?'down':'')).join('');
 let shorts=0;for(const [c,v] of Object.entries(s.weights))if(c!=='BTC')shorts-=v;
 el('decision').innerHTML=facts('Fitted ratio',s.beta==null?'Unavailable':number(s.beta,3)+'×')+
   facts('Target short / long BTC',pct(shorts)+' / '+pct(s.weights.BTC||0))+
   facts('Week’s net profit',cell(w.total.net))+facts('Running profit',usd(scenarioInfo.data[main].pnl[(week+1)*7]));
 text('note',label+' · '+(scenario==='Later entry'?'08':'04')+':00 UTC rebalance. Targets precede the 99.5% sizing adjustment and lot rounding.');
 text('asof','Week ending '+date(s.t+6*day));
 text('selected',date(s.t)+' – '+date(s.t+6*day));
 costTable('portion',w);
 text('weekly','The matched short earned '+usd(w.matched)+'. The fitted portfolio finished '+usd(Math.abs(w.difference))+
   (Math.abs(w.difference)<.005?' apart.':w.difference<0?' behind.':' ahead.'));
 draw()
}
function draw(){
 const canvas=el('plot'),ctx=canvas.getContext('2d'),W=canvas.clientWidth,H=canvas.clientHeight,dpr=devicePixelRatio||1;
 if(!W||!H)return;
 canvas.width=W*dpr;canvas.height=H*dpr;ctx.scale(dpr,dpr);
 const s=data.scenarios[scenario].data, a=s[main].pnl,b=s[benchmark].pnl;
 const peak=Math.max(...a,...b,1),bottom=Math.min(...a,...b,0);
 const approx=(peak-bottom)/4,unit=10**Math.floor(Math.log10(approx));
 const step=unit*[1,2,2.5,5,10].find(x=>x>=approx/unit);
 const hi=Math.ceil(peak/step)*step,lo=Math.floor(bottom/step)*step;
 const x=i=>50+(W-60)*i/(N*7), y=n=>10+(H-25)*(hi-n)/(hi-lo);
 ctx.fillStyle='#e3edda';ctx.fillRect(x(week*7),7,Math.max(3,x(7)-x(0)),H-20);
 ctx.font='11px -apple-system, system-ui';ctx.textAlign='right';ctx.textBaseline='middle';
 for(let z=lo;z<hi+step/2;z+=step){
  ctx.strokeStyle=Math.abs(z)<1e-6?'#8b9e94':'#e6e9e3';ctx.lineWidth=1;
  ctx.beginPath();ctx.moveTo(50,y(z));ctx.lineTo(W-10,y(z));ctx.stroke();
  ctx.fillStyle='#52665d';ctx.fillText(number(z,step<1?1:0),42,y(z))
 }
 const at=(week+1)*7;
 ctx.strokeStyle='#6f8378';ctx.beginPath();ctx.setLineDash([3,4]);
 ctx.moveTo(x(at),6);ctx.lineTo(x(at),H-12);ctx.stroke();ctx.setLineDash([]);
 for(const [series,color] of [[b,'#ae4d28'],[a,'#006751']]){
  ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=2;ctx.lineJoin='round';
  series.forEach((v,i)=>i?ctx.lineTo(x(i),y(v)):ctx.moveTo(x(i),y(v)));ctx.stroke();
  ctx.beginPath();ctx.arc(x(at),y(series[at]),4.6,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();
  ctx.strokeStyle='#fffefa';ctx.lineWidth=1.5;ctx.stroke()
 }
 const point=usd(a[at])+' versus '+usd(b[at]);
 text('fitted','Fitted hedge · '+usd(a[at]));text('contrast',benchmark+' · '+usd(b[at]));
 el('plot').setAttribute('aria-label','Cumulative profit through '+date(start+day*(at-1))+'. '+point+' for '+benchmark+'.');
}
function costTable(id,s){
 table(id,['Profit source','Shorts','BTC','Combined'],[['price','Price change'],['funding','Funding'],['fees','Fees'],['slippage','Slippage'],['net','Net profit']].map(([k,t])=>[t,...['short','btc','total'].map(c=>cell(s[c][k]))]),'Net profit')
}
function update(){
 const current=data.scenarios[scenario],rows=current.data,c=rows[main],b=rows[benchmark];
 el('metrics').innerHTML=[['Net return','net',pct],['Daily Sharpe','sharpe',number],['Max drawdown','drawdown',pct],['BTC sensitivity','btc_beta',x=>number(x,3)]].map(
  ([label,key,fmt])=>'<div><div class="eyebrow">'+label+'</div><b>'+fmt(c[key])+'</b><small>vs '+fmt(b[key])+'</small></div>').join('');
 costTable('all',current.totals);const h=current.totals;
 const detail=current.risk[main], buckets=detail.by_btc;
 text('riskNote',scenario+' · '+buckets.up.days+' BTC up days · '+buckets.down.days+' down · '+buckets.unchanged.days+' flat');
 table('risk',['Strategy','Annual volatility','Worst day','Worst 5% mean','BTC up days','BTC down days','BTC flat days'],
  [main,'Dollar hedge',matched].map(k=>{const r=current.risk[k];return [k,pct(r.volatility),pct(r.worst),pct(r.tail_mean),...['up','down','unchanged'].map(s=>cell(r.by_btc[s].net))]}),main);
 text('tails','The worst 5% mean averages each account’s '+detail.tail_days+' lowest daily returns. The final columns split total dollar profit by the direction of Bitcoin that day, including days spent in cash. These are descriptive comparisons.');
 text('interaction','The matched short earned '+usd(h.matched)+'. Differences in short quantities and account paths contributed '+usd(h.interaction)+'. Adding the Bitcoin result gives a total gap of '+usd(h.difference)+'.');
 const eligible=scenario==='Base'&&data.phase==='scored';
 const ordered=Object.entries(rows).sort((a,b)=>b[1].sharpe-a[1].sharpe);
 text('rankNote',scenario+' · Annualized daily Sharpe · Rank '+(ordered.findIndex(x=>x[0]===main)+1)+' of '+ordered.length);
 const heads=['Strategy','Return','Sharpe','Drawdown','BTC slope','Closed','Net per close'];
 if(eligible)heads.push('Lower bound');
 table('ranking',heads,ordered.map(([name,v])=>{
   const values=[name,pct(v.net),number(v.sharpe,3),pct(v.drawdown),number(v.btc_beta,3),v.trades,usd(v.expectancy)];
   if(eligible)values.push(name===main?'—':number(10000*data.tests[name].lower,3)+' bp');
   return values
 }),main);
 text('inference',eligible?'The lower bound measures the fitted strategy’s average daily excess return over each row, in basis points. It uses 28-day resampling blocks and adjusts for all 14 comparisons.':
   data.phase==='scored'?'Statistical comparisons apply to the base scenario only.':'Incomplete or conflicting inputs disqualify statistical comparisons. All returns are diagnostic.');
 choose(week)
}
function displayBook(i){
 const group=data.paths[depth],r=group[i];if(!r)return;
 const veto=Object.entries(r.blocked).map(([c,v])=>c+' · '+v).join(', ');
 const s=data.forecasts[r.week],book=data.quotes[r.window];
 const levels=Object.keys(s.weights).sort((a,b)=>Number(!!r.blocked[b])-Number(!!r.blocked[a])||a.localeCompare(b));
 table('spreads',['Leg','Target','Best bid','Best ask','Spread','Initial check'],levels.map(c=>{
   const [bid,ask]=book[c]||[null,null], gap=bid?20000*(ask-bid)/(bid+ask):null;
   return [c,pct(s.weights[c]),bid??'—',ask??'—',gap==null?'—':number(gap,4)+' bp',
           r.blocked[c]?'<span class="neg">'+r.blocked[c]+'</span>':'Passed']
 }));
 text('outcome',veto?'Basket blocked. '+veto:
   (r.entry==='none'?'No entry':r.entry[0].toUpperCase()+r.entry.slice(1)+' entry')+' · '+(r.flat?'Flat at end':'Unresolved')+' · Signed BTC mismatch '+usd(r.mismatch)+' · Round-trip result '+usd(r.cash));
 if(r.orders.length)table('receipts',['Step','Market','Order size','Limit','Filled','Canceled','Result','Fee'],r.orders.map(
  ([i,c,q,l,f,x,y,a])=>[['Open','Close','Retry'][i],c,q,l,f??'—',x??'—',y,usd(a,4)]));
 else el('receipts').replaceChildren();
 const residual=Object.entries(r.positions).filter(([c,x])=>x===null||+x!==0).map(([c,x])=>c+' '+(x??'unknown')).join(', ');
 text('residual',date(data.forecasts[r.week].t)+' target · Public books at '+stamp(data.windows[r.window])+
  (residual?' · Remaining quantities '+residual:'')+(veto?'. The maximum opening spread is 5 basis points. No orders followed this veto.':'. Signed quantities are in native units. Positive mismatch means excess Bitcoin.'));
}
function showDepth(value){
 depth=value;
 const r=data.books[depth],group=data.paths[depth],x=r.states;
 table('depthStats',['Depth','Paths','Blocked','Full','Partial','No fill','Unknown','Needed retry','Unresolved','Largest mismatch'],
  [depth].map(k=>[k+'%',r.paths,r.blocked,x.full,x.partial,x.none-r.blocked,x.unknown,r.first_exit_residual,r.unresolved,usd(r.absolute_mismatch.maximum)]));
 const select=el('path');select.replaceChildren();
 let index=0,maximum=-1;
 group.forEach((v,i)=>{
  const label=(Object.keys(v.blocked).length?'Blocked':v.entry)+(v.flat?'':' · unresolved');
  const item=new Option('W'+(v.week+1)+' / Book '+(v.window+1)+' / '+label,i);
  select.add(item);
  const priority=(v.flat?0:1e6)+(v.entry==='partial'?1e5:0)+(v.orders.length?5000:0)+Math.abs(+v.mismatch||0);
  if(priority>maximum){maximum=priority;index=i}
 });
 select.value=index;displayBook(index)
}
const gateKeys=['data','expectancy','episodes','concentration','stress','risk','stability','omissions','beta','sharpe','inference'];
const passed=Object.values(data.checks).filter(Boolean).length,base=data.scenarios.Base.data;
const ref=el('reference');
for(const name of data.comparisons)ref.add(new Option(name,name));
ref.value=matched;ref.onchange=()=>{benchmark=ref.value;update()};
buttons('cases',Object.keys(data.scenarios).map(v=>[v,v]),scenario,v=>{scenario=v;update()});
buttons('depths',['100','10','1'].map(v=>[v,v+'% depth']),depth,showDepth);
el('axis').innerHTML=[0,N*7-1].map(i=>'<span>'+date(start+day*i)+'</span>').join('');
text('verdict',data.passed?'Research only':'No promotion');
text('dates',N+' weeks · '+date(start)+' – '+date(start+(N*7-1)*day)+' · UTC');
text('summary','In the base simulation on eight new markets, the fitted hedge returned '+pct(base[main].net)+' after costs. The same short targets without Bitcoin returned '+pct(base[matched].net)+'. '+(data.phase==='diagnostic'?'Data checks limit this comparison to a diagnostic.':'The test used dates already seen in development.'));
text('count',passed+' of '+gateKeys.length+' passed');
text('gateNote','Checks use the original study across all scenarios. The historical file contains '+data.conflicts+' out-of-range funding records. Passing this screen cannot authorize trading.');
el('gates').innerHTML=gateKeys.map((k,i)=>'<li><b class="'+(data.checks[k]?'pos':'neg')+'">'+(data.checks[k]?'PASS':k==='inference'&&data.phase!=='scored'?'WITHHELD':'FAIL')+'</b><span>'+data.gates[i]+'</span></li>').join('');
el('blocks').innerHTML=data.blocks.map((x,i)=>tag((i+1)+' · '+pct(x),x<=0?'down':'')).join('');
el('omits').innerHTML=Object.entries(data.omissions).map(([c,x])=>tag(c+' · '+pct(x),x<=0?'down':'')).join('');
text('depthNote','Separate simulation on '+data.windows.length+' public book windows from '+date(data.windows[0])+'. Each nonzero weekly target reuses the same windows. Results are dependent and supply no historical fill evidence.');
if(data.books['100'].blocked===data.books['100'].paths){
 const common=data.assets.filter(c=>data.paths['100'].every(r=>r.blocked[c]==='wide spread'));
 text('depthNote','All '+data.books['100'].paths+' combinations of weekly targets and public book windows failed before entry.'+
   (common.length?' The spread on '+common.join(', ')+' exceeded 5 basis points in every window.':'')+
   ' With no orders to fill, changing later depth has no effect. These '+data.windows.length+' windows from '+date(data.windows[0])+' cannot establish past fill rates.');
}
text('seal','Decision archive · SHA-256 · '+data.source);
el('slider').max=N-1;el('slider').oninput=e=>choose(+e.target.value);
el('prev').onclick=()=>choose(week-1);el('next').onclick=()=>choose(week+1);
el('path').onchange=e=>displayBook(+e.target.value);
el('plot').onclick=e=>choose(Math.floor((e.offsetX-50)/(el('plot').clientWidth-60)*N));
window.addEventListener('resize',draw);update();showDepth('100');
</script></body></html>"""


if __name__=='__main__':
    html=render(snapshot())
    if sys.argv[1:]==['check'] or PAGE.exists():
        check(PAGE.read_text()==html,'presentation diverged from evidence')
    elif len(sys.argv)==1:
        PAGE.write_text(html)
    else:
        raise SystemExit('usage: python3 research/factor/factor_view.py [check]')
    print('Verified',PAGE.name)
