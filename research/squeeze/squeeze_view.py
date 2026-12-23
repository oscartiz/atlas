"""Offline study viewer. The generated file embeds summaries and every weekly forecast."""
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
import sys
from history import ROOT, canonical
import squeeze_data as d
from residual_model import check

PAGE=ROOT/'reports'/'Squeeze.html'


def payload():
    import squeeze_diagnostic as diag
    receipt=json.loads(diag.OUT.read_text())
    check(receipt==diag.diagnostic(),'changed diagnostic')
    checks=json.loads(d.SCORE.read_text())['result']['checks']
    return dict(**{k:v for k,v in receipt.items() if k!='predictions'},
                checks=checks,labels=d.registered()['study']['gates'])


HTML="""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Atlas · Short risk study</title>
<style>
:root{--bg:#f6f6f0;--paper:#fffffc;--ink:#153434;--muted:#526a68;--line:#d8e1db;--a:#007766;--b:#5653a8;--gold:#9c4b17;--pale:#d7efe6}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:var(--bg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
main,header{width:min(1200px,93%);margin:auto}
header,.row,.tags,.controls,.split,.legend,#actions,.top{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
header{padding:18px 0;border-bottom:1px solid #bdcfc6}
.brand,.cap,label,#gates b,.status{font:600 11px/1.4 ui-monospace,monospace;letter-spacing:1.15px;text-transform:uppercase}
.brand{font-size:13px;display:flex;gap:12px;align-items:center}
.brand i{display:inline-block;width:25px;height:22px;background:linear-gradient(135deg,transparent 32%,#017b68 32% 48%,transparent 48% 56%,#017b68 56% 72%,transparent 72%)}
h1,h2,h3,p{margin:0}h1{font-size:clamp(30px,4vw,49px);line-height:1.1;letter-spacing:-.045em;font-weight:650;margin:9px 0 12px}
h2{font-size:20px;line-height:1.32;letter-spacing:-.025em}h3{font-size:16px}
p,.sub,small,footer{color:var(--muted)}small{font-size:13px}.hero{padding:28px 0 23px}.hero p{max-width:810px;font-size:16px}.cap{color:var(--muted)}
.status{background:#fae8d5;color:#8d4518;border-radius:4px;padding:5px 9px}.tags{gap:16px;font-size:13px}
.box{background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:22px;min-width:0;margin-bottom:16px}
.grid{display:grid;gap:16px;grid-template-columns:minmax(0,1.65fr) minmax(0,1fr)}
#panel{display:grid;grid-template-columns:repeat(4,1fr);border-top:1px solid var(--line);padding:18px 0 5px;gap:12px;margin-top:19px}
#panel div{min-width:0}#panel strong{display:block;font-weight:600;font-size:clamp(20px,2.25vw,31px);letter-spacing:-.04em}
select,button{line-height:1.4;font-family:inherit;font-weight:500;font-size:14px;color:var(--ink);min-height:39px;max-width:100%;border:1px solid #bacbc4;border-radius:7px;padding:7px 10px;background:#fff;cursor:pointer}
button:hover,select:hover{background:#eef5f0}
.controls{gap:14px;align-items:flex-end;justify-content:flex-start}label{display:flex;flex-direction:column;align-items:flex-start;gap:5px;min-width:0;color:var(--muted)}
select{width:100%}.legend{font-size:13px;justify-content:flex-start;gap:20px;margin:12px 0 2px}.legend span{display:flex;align-items:center;gap:8px}
.legend i{height:3px;width:20px;background:var(--a)}.legend span+span i{background:var(--b)}
#curve{display:block;width:100%;height:257px;cursor:crosshair;touch-action:pan-y}
#strip{border-top:1px solid var(--line);padding-top:13px;gap:10px;display:grid;grid-template-columns:1fr auto;align-items:center}
#inspect{font-size:14px;margin:4px 0;color:var(--muted)}
#rail{display:flex;align-items:center;gap:7px;flex:1;min-width:0}
input{width:100%;min-width:0;accent-color:var(--a);cursor:pointer}
#actions{justify-content:flex-start}#actions button{min-width:42px;font-size:18px;padding:2px 8px}
.gain{color:var(--a)}.loss{color:var(--gold)}.section{padding-bottom:12px;border-bottom:1px solid var(--line);margin-bottom:12px}
table{border-collapse:collapse;width:100%;text-align:right;font-size:14px}td,th{padding:9px 2px;border-bottom:1px solid var(--line)}td:first-child,th:first-child{text-align:left}th{color:var(--muted);font-weight:500;font-size:12px}
tr:last-child td{border:0}.chip{font-size:12px;letter-spacing:.02em;border-radius:4px;padding:4px 7px;background:var(--pale);color:var(--a)}
.skip{background:#fae8d5;color:var(--gold)}.omit{background:#eef0ef;color:#465756}.sub{font-size:13px;line-height:1.6;margin-top:6px}
.prob{display:flex;align-items:center;gap:9px;justify-content:flex-end}.track{display:inline-block;width:clamp(40px,9vw,130px);height:8px;position:relative;background:#e9eeeb;border-radius:2px}
.track::after{position:absolute;content:"";width:1px;left:33.333%;background:#51635f;inset-block:-3px}
.track b{display:block;height:100%;background:#2d9886;border-radius:2px}.track.warn b{background:#c77b3b}
#bridge div,#fees div,#gates div{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 0;border-bottom:1px solid var(--line);font-size:14px}
#bridge div:last-child,#fees div:last-child{font-weight:650}#gates div:last-child{border:none}
#bridge b,#fees b{white-space:nowrap}.summary{padding:14px 16px;background:#edf6f2;border-radius:8px;margin-top:16px;font-size:14px}
#filters{font-size:14px}.separate{margin-top:19px}details summary{cursor:pointer;font-weight:600;font-size:17px}#gates div{align-items:baseline}#gates b{flex-shrink:0}
footer{display:block;padding:5px 0 35px;font-size:13px}#stamp{color:var(--muted)}button:focus-visible,input:focus-visible,summary:focus-visible,select:focus-visible{outline:3px solid #008676;outline-offset:3px}
@media(max-width:820px){.grid{grid-template-columns:1fr;gap:0}.box{padding:17px}#panel{grid-template-columns:repeat(2,minmax(0,1fr))}.top{align-items:flex-start}#curve{height:226px}#strip{grid-template-columns:1fr}#actions{display:grid;grid-template-columns:41px minmax(0,1fr) 41px}#rail{width:100%}}
@media(max-width:540px){body{font-size:14px}.hero{padding:18px 0}.hero p{font-size:14px}.box{padding:13px}#panel small{font-size:11px}#panel strong{font-size:22px}.controls{width:100%;gap:9px}.controls label{width:100%}.cap,label{font-size:10px}header{gap:7px;padding:12px 0}.tags{gap:9px;font-size:12px}h2{font-size:18px}td,th{font-size:12px;padding-inline:0}.track{display:none}.chip{font-size:11px;padding:3px 5px}.legend{gap:11px}#curve{height:205px}.brand{font-size:11px}.legend i{width:11px}.status{font-size:10px}.sub{font-size:12px}}
.fourth{background:#ebf4ef}.progress{width:44%;height:7px;border-radius:5px;background:#e8eeec}.progress i{display:block;height:100%;background:#378776;border-radius:5px}#bridge div span:first-child{width:65px}#bridge div:last-child{font-weight:400}#bridge div b{min-width:50px;text-align:right}@media(max-width:370px){td,th{font-size:10px}.chip{font-size:10px}}
</style></head>
<body><header><div class="brand"><i></i>Atlas &nbsp;/&nbsp; Research</div><div class="tags"><span>21 Dec 2025 – 20 Dec 2026</span><span class="status">Offline · No orders</span></div></header>
<main><div class="hero"><div class="cap">Weekly short portfolio &nbsp; / &nbsp; Eight perpetuals</div>
<h1>Why the strategy stayed in cash</h1>
<p>The basket needed four contracts with at least $2 million in average daily turnover. At most three met that requirement in any week. The model made 416 forecasts and the simulator opened no positions.</p></div>
<section class="box">
<div class="top"><div><h2>How close was the fourth contract?</h2><p class="sub">Seven-day average turnover in US dollars, ranked at each Sunday cutoff.</p></div>
<button id="nearest">Go to closest week</button></div>
<div id="panel"></div>
<div class="legend"><span><i></i>Fourth contract</span><span><i></i>Required turnover</span></div>
<svg id="curve" role="img" aria-label="Weekly turnover of the fourth most liquid contract, below the two million dollar threshold in all 52 weeks"></svg>
<div id="strip"><div><b id="when"></b><p id="inspect"></p></div>
<div id="actions"><button id="prev" aria-label="Previous week">←</button><div id="rail"><input id="week" min="0" max="51" value="0" type="range" aria-label="Decision week"></div><button id="next" aria-label="Next week">→</button></div></div>
</section>
<div class="grid"><section class="box">
<div class="section"><div class="row"><h2>Contract eligibility</h2><span class="cap" id="weekdate"></span></div>
<p class="sub">The model estimates the chance of a price rise of at least 5% in a week. Actual moves use Sunday opens at 04 UTC. Shading marks the fourth contract.</p></div>
<table><thead><tr><th>Market</th><th>Daily turnover</th><th>Rise chance</th><th>Actual move</th></tr></thead><tbody id="tape"></tbody></table>
<p id="stamp" class="sub"></p>
</section>
<section class="box"><div class="section"><h2>How often markets qualified</h2>
<p class="sub">Number of weeks above the individual minimum. At least four contracts needed to qualify in the same week.</p></div>
<div id="bridge"></div><div id="freq" class="summary"></div></section></div>
<div class="grid"><section class="box"><div class="row"><h2>Did the model recognize rallies?</h2><span class="status">Post hoc</span></div>
<p class="sub">The registered forecast sample was empty. This separate check compares the saved forecasts with later prices, including weeks that could never trade.</p>
<div class="row separate"><label>Forecast sample<select id="pool"><option value="all">All eight markets</option><option value="liquid">Above turnover minimum</option></select></label></div>
<div id="filters"></div><table><thead><tr><th>Forecast</th><th>Count</th><th>Predicted</th><th>Observed</th></tr></thead><tbody id="groups"></tbody></table>
<p class="sub" id="scope"></p></section>
<section class="box"><h2>What the test established</h2><p class="sub">The model and all 12 comparisons stayed at $10,000. Transaction fees, funding and slippage were zero because no position opened. The average profit per trade is undefined. A flat account cannot show an advantage over a benchmark.</p>
<p class="sub">All 71,232 hourly funding events were present. Daily prices matched the separate downloads. All 671 volume discrepancies vanished at contract precision.</p>
<p class="sub">The markets were new to the comparison. The dates overlap earlier research and the screen excludes delisted contracts.</p>
<div class="summary">No promotion. The running paper accounts keep their original strategies. This replay earns zero paper hours.</div></section></div>
<details class="box"><summary id="pass"></summary><div id="gates"></div></details>
<footer>Atlas · Historical simulation. Turnover is the sum of four-hour closing prices times traded units, averaged over seven days. It does not measure executable book depth.</footer></main>
<script>
const study=__PAYLOAD__;
const el=id=>document.getElementById(id),
money=n=>'$'+Math.round(n).toLocaleString('en-US'),pct=n=>(n*100).toFixed(1)+'%',
day=t=>new Date(t).toLocaleDateString('en-GB',{timeZone:'UTC',day:'numeric',month:'short',year:'numeric'}),
den=study.checks,nearest=study.weeks[study.closest],limit=study.threshold;
const keys=['data','expectancy','episodes','concentration','stress','risk','stability','omissions','prediction','sharpe','inference'];
el('pass').textContent=Object.values(den).filter(Boolean).length+' of 11 registered checks passed';
el('gates').innerHTML=keys.map((k,i)=>'<div><span>'+study.labels[i].replace(/^./,v=>v.toUpperCase())+'</span><b class="'+(den[k]?'gain':'loss')+'">'+(den[k]?(k==='risk'?'No exposure':'Passed'):'Unmet')+'</b></div>').join('');
el('panel').innerHTML=[['Ready weeks','0 / 52','Four markets required'],['Most eligible','3 of 8',study.histogram[3]+' weeks with three'],['Smallest gap',money(nearest.gap),day(nearest.t)],['Positions','0','All 13 strategies']].map(([k,v,t])=>'<div><span class="cap">'+k+'</span><strong>'+v+'</strong><small>'+t+'</small></div>').join('');
el('bridge').innerHTML=Object.entries(study.contracts).sort((a,b)=>b[1].weeks-a[1].weeks||b[1].peak-a[1].peak).map(([c,v])=>'<div><span>'+c+'</span><span class="progress"><i style="width:'+pct(v.weeks/52)+'"></i></span><b>'+v.weeks+' / 52</b></div>').join('');
el('freq').textContent='One market qualified in '+study.histogram[1]+' weeks, two in '+study.histogram[2]+' weeks and three in '+study.histogram[3]+' weeks.';
function calibration(){
 const f=study[el('pool').value];
 el('filters').innerHTML='<div class="summary">Brier scores &nbsp;·&nbsp; Model <b>'+f.loss.toFixed(4)+'</b> &nbsp;·&nbsp; Rolling rate <b>'+f.reference.toFixed(4)+'</b></div>';
 el('groups').innerHTML=[['Below ⅓',f.low],['At least ⅓',f.high],['Total',f]].map(([label,g])=>'<tr><td>'+label+'</td><td>'+g.n+'</td><td>'+pct(g.mean)+'</td><td>'+pct(g.rate)+'</td></tr>').join('');
 el('scope').textContent='Lower Brier scores are better. The rolling rally rate beat the model. Only '+f.high.rallies+' of '+f.high.n+' higher-risk calls saw a rally. The final week lacks a full price interval.';
}
function render(){
 const i=+el('week').value,w=study.weeks[i],order=Object.keys(w.volume).sort((a,b)=>w.volume[b]-w.volume[a]||a.localeCompare(b));
 el('when').textContent='Week '+(i+1)+' of 52 · '+day(w.t);
 el('weekdate').textContent=day(w.t);
 el('inspect').textContent=order[3]+' ranked fourth at '+money(w.fourth)+', short by '+money(w.gap)+'.';
 el('stamp').textContent=w.train+' training examples · '+pct(w.base)+' pooled rate · '+w.count+' of 4 required contracts met the minimum.'+(i===51?' The price interval ends after the study.':'');
 el('tape').innerHTML=order.map((c,j)=>{
   const p=w.p[c],v=w.volume[c],y=w.moves[c];
   return '<tr class="'+(j===3?'fourth':'')+'"><td><b>'+c+'</b></td><td><span class="chip '+(v>=limit?'':'omit')+'">'+money(v)+'</span></td><td>'+pct(p)+'</td><td>'+(y!=null?(y>0?'+':'')+pct(y):'—')+'</td></tr>';
 }).join('');
 const svg=el('curve'),W=svg.clientWidth,H=svg.clientHeight,l=51,r=10,top=13,bot=27,
 X=j=>l+(W-l-r)*j/52,Y=n=>top+(H-top-bot)*(2.15e6-n)/2.15e6;
 let g='';
 for(let v=0;v<=limit;v+=500000)g+='<line stroke="'+(v===limit?'#5653a8':'#e2e8e3')+'" stroke-width="'+(v===limit?2:1)+'" x1="'+l+'" x2="'+(W-r)+'" y1="'+Y(v)+'" y2="'+Y(v)+'"/><text x="'+(l-6)+'" y="'+(Y(v)+4)+'" fill="#506762" text-anchor="end" font-size="11">$'+(v/1e6).toFixed(1)+'m</text>';
 const ticks=W<460?[0,12,25,38,51]:[0,6,12,19,25,32,38,45,51];
 ticks.forEach(j=>{g+='<text x="'+X(j+.5)+'" y="'+(H-4)+'" text-anchor="'+(j===51?'end':j?'middle':'start')+'" fill="#506762" font-size="11">W'+(j+1)+'</text>'});
 study.weeks.forEach((s,j)=>{
   const x=X(j+.12),y=Y(s.fourth);
   g+='<rect x="'+x+'" y="'+y+'" width="'+(X(j+.88)-x)+'" height="'+(Y(0)-y)+'" fill="'+(j===i?'#07483e':'#4b9c8b')+'" rx="1"/>';
   if(j===i)g+='<line x1="'+X(j+.5)+'" x2="'+X(j+.5)+'" y1="'+Y(limit)+'" y2="'+y+'" stroke="#b76324" stroke-width="2" stroke-dasharray="3 2"/><circle cx="'+X(j+.5)+'" cy="'+y+'" r="3.8" fill="#b76324"/>';
 });
 svg.innerHTML=g;
}
function jump(i){el('week').value=(i+52)%52;render()}
el('pool').onchange=calibration;
el('nearest').onclick=()=>jump(study.closest);
el('prev').onclick=()=>jump(+el('week').value-1);
el('next').onclick=()=>jump(+el('week').value+1);
el('week').oninput=render;
el('curve').onclick=e=>{let rect=el('curve').getBoundingClientRect();jump(Math.max(0,Math.min(51,Math.floor(52*(e.clientX-rect.left-51)/(rect.width-61)))))};
window.addEventListener('resize',render);
calibration();jump(study.closest);
</script></body></html>
"""


def generate(check_only=False):
    body=HTML.replace('__PAYLOAD__',canonical(payload()).replace('<',r'\u003c'))
    if check_only:
        check(PAGE.read_text()==body,'view differs')
    else:
        PAGE.write_text(body)
    print('Verified',PAGE.name,len(body),'characters')


if __name__=='__main__':
    if sys.argv[1:] not in ([],['check']):
        raise SystemExit('usage: python3 research/squeeze/squeeze_view.py [check]')
    generate(bool(sys.argv[1:]))
