"""Rebuild the offline comparison of the registered BTC and ETH exit scenarios."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import sys

import touch_delay as study
import touch_view

PAGE = study.ROOT / 'reports' / 'Delay.html'

CONTENT = r"""
#slots{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:7px;margin-top:16px}
#slots button{padding:8px 0;font:600 12px/1.4 ui-monospace,Menlo,monospace}
#slots button span{display:block;color:var(--sub);font:11px/1.65 system-ui,sans-serif}
#slots button.open{background:#ffecdc;color:#973c19;border-color:#eeaf89}
#slots button.open span{color:#973c19;font-weight:650}
#slots button.again{background:#e9effb;border-color:#bccbea}
#slots button[aria-pressed=true]{outline:3px solid var(--navy);outline-offset:1px}
#slots button:focus-visible{box-shadow:inset 0 0 0 3px #229b8d}
.choose{display:flex;gap:5px;flex-wrap:wrap}
.choose button[aria-pressed=true]{color:white;background:var(--navy);border-color:var(--navy)}
.grid{grid-template-columns:1fr 1fr}
td,th{padding:8px 5px}
td{font-size:13px}
.ledger{margin:13px 0}
#totals strong{font-size:clamp(22px,2.55vw,32px)}
#totals{grid-template-columns:repeat(3,minmax(0,1fr)) minmax(0,1.45fr)}
footer p{max-width:100ch}
footer a{color:var(--sea)}
@media(max-width:760px){#totals{grid-template-columns:1fr 1fr;row-gap:14px}#totals>div:nth-child(3){border:none}#totals>div{padding:0 9px}#totals strong{font-size:clamp(16px,4.9vw,24px)}}
#case{margin:26px 0 12px}
#slots+div{margin-top:13px}
.message{margin-top:9px;font-weight:600}
#selected{font:normal 26px Georgia,serif}
.intro{max-width:68ch}
@media(max-width:1050px){.grid{grid-template-columns:1fr}#slots{grid-template-columns:repeat(8,minmax(0,1fr))}}
@media(max-width:720px){#slots{grid-template-columns:repeat(6,minmax(0,1fr))}#slots button{font-size:11px}}
@media(max-width:485px){#slots{grid-template-columns:repeat(4,minmax(0,1fr))}.choose button{font-size:14px}#case{margin-top:18px}}
</style></head><body>
<header><div><b><i class="icon"></i>Atlas</b> &nbsp; <small>Execution</small></div><span id="flag">Paper replay</span></header>
<main><small>21 Dec 2026 · 00:56–01:00 UTC · BTC &amp; ETH</small>
<h1>Closing two shorts under delay</h1>
<p class="hero intro">Compare the original best ask with a buy limit up to 0.10% higher. Both use the same 24 decisions, displayed quantities and one chance to retry.</p>
<section class="card below">
<div class="title"><h2>Delay before each attempt</h2>
<div class="choose" aria-label="Delay" role="group"><button data-delay="250">250 ms</button><button data-delay="1000">1 second</button><button data-delay="2000">2 seconds</button></div></div>
<div id="totals" class="summary" aria-live="polite"></div>
<div class="title"><h2>Outcomes by decision</h2><button id="residual">Next open position →</button></div>
<p class="muted">Select a time to inspect fills. Each tile shows the outcome at the best ask first, then at the wider limit. Times are minutes and seconds past midnight.</p>
<div id="slots" role="group" aria-label="Decisions"></div>
<div class="muted">1 means both positions closed on the first attempt. 2 means the second attempt finished the exit. Open means a position remained.</div>
</section>
<div id="case" class="title"><h2 id="selected"></h2><p id="inventory"></p></div>
<div class="grid" aria-live="polite"><section id="best" class="card"></section><section id="wider" class="card"></section></div>
<footer><p><strong>Reading the orders.</strong> The ask is the first qualifying observed price after the delay. Elapsed time includes delivery to the recorder and is measured from each attempt’s reference quote. Only displayed size at or below the limit can fill. Unfilled amounts expire. Any retry uses a fresh limit up to 0.10% above the ask.</p>
<p>Cost compares the starting midpoint value with final cash and includes fees of 4.5 basis points. Positions still open have no full exit cost. This short simulation ignores competing orders, deeper liquidity and further market impact. No orders were submitted. The six scenarios per time are dependent.</p>
<p><a href="Quotes.html">View the earlier reconnect drill</a> · <a href="../evidence/touch-delay-result.json">Inspect the recorded calculations</a></p></footer>
</main>
<script>
'use strict';
const study=%%DATA%%;
const $=id=>document.getElementById(id);
const clock=t=>new Date(t).toISOString().slice(11,23);
const cash=x=>'$'+Number(x).toFixed(3);
const mark=x=>x.status==='residual'?'Open':x.first?'1':'2';
const label=x=>x.status==='residual'?'Still exposed':x.first?'Flat on first attempt':'Flat after retry';
let delay=2000, i=0, rows;
function panel(name,x){
 const flat=x.status==='flat';
 const rest=Object.entries(x.remaining).filter(([c,q])=>+q).map(([c,q])=>q.replace('-','')+' '+c+' short').join(', ');
 const lines=x.orders.map(o=>'<tr><td>'+o.attempt+' · '+o.coin+'</td><td>'+o.limit+'</td><td>'+o.price+
 '</td><td>'+o.requested+'</td><td class="'+(+o.expired?'bad':'')+'">'+o.filled+
 '</td><td>'+(o.observed-o.reference)+' ms</td></tr>').join('');
 $(name).innerHTML='<small>Starting limit</small><h2>'+(name==='best'?'Best ask':'Ten basis points higher')+'</h2>'+
 '<div class="message '+(flat?'':'warn')+'">'+label(x)+(flat?'':' · '+rest)+'</div>'+
 '<div class="row"><span>Full exit cost</span><b>'+(flat?cash(x.cost):'Unresolved')+'</b></div>'+
 '<div class="row"><span>Fees on fills</span><b>'+cash(x.fees)+'</b></div>'+
 '<div class="scroller ledger"><table><thead><tr><th>Attempt</th><th>Limit</th><th>Ask</th><th>Wanted</th><th>Filled</th><th>Elapsed</th></tr></thead><tbody>'+
 lines+'</tbody></table></div><p class="muted">'+x.orders.filter(o=>+o.expired).map(o=>'Attempt '+o.attempt+' left '+o.expired+' '+o.coin+' unfilled.').join(' ')+'</p>';
}
function select(j){
 i=j;
 document.querySelectorAll('[data-index]').forEach((btn,k)=>btn.setAttribute('aria-pressed',String(k===i)));
 const [a,b]=rows[i];
 $('selected').textContent='Decision '+(i+1)+' · '+clock(a.decision)+' UTC';
 $('inventory').textContent='Short '+(-a.initial.BTC)+' BTC and '+(-a.initial.ETH)+' ETH';
 panel('best',a);panel('wider',b);
}
function show(ms,first=false){
 delay=ms;
 rows=study.schedule.map(s=>study.paths.filter(x=>x.slot===s.slot&&x.delay===delay));
 document.querySelectorAll('[data-delay]').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.delay===delay)));
 const [a,b]=study.summary.filter(s=>s.delay===delay);
 const cents=n=>(100*n).toFixed(1);
 $('totals').innerHTML=[['Closed on first try',a.immediate,b.immediate],['Needed retry',a.retries,b.retries],
 ['Still open',a.residual,b.residual],['Median cost in cents',cents(a.median_cost),cents(b.median_cost)]].map(([k,v,w])=>
 '<div><small>'+k+'</small><strong>'+v+' / '+w+'</strong><span>Best / Wider</span></div>').join('');
 $('slots').replaceChildren();
 rows.forEach(([x,y],k)=>{
  const t=clock(x.decision).slice(3,8),btn=document.createElement('button');
  btn.dataset.index=k;
  btn.className=x.status==='residual'||y.status==='residual'?'open':(!x.first||!y.first)?'again':'';
  btn.innerHTML=t+'<span>'+mark(x)+' / '+mark(y)+'</span>';
  btn.setAttribute('aria-label',t+' · Best · '+label(x)+' · Wider · '+label(y));
  btn.onclick=()=>select(k);$('slots').appendChild(btn);
 });
 select(first?rows.findIndex(r=>r.some(x=>x.status==='residual')):i);
}
document.querySelectorAll('[data-delay]').forEach(b=>b.onclick=()=>show(+b.dataset.delay));
$('residual').onclick=()=>{
 for(let k=1;k<=rows.length;k++){
  const j=(i+k)%rows.length;
  if(rows[j].some(x=>x.status==='residual')){select(j);$('case').scrollIntoView({block:'start'});break;}
 }
};
show(delay,true);
</script></body></html>
"""


def render():
    doc = study.run()
    # This receipt is a specific complete experiment of two short positions.
    expected = [(s['slot'], delay, rule) for s in doc['schedule']
                for delay in study.DELAYS for rule in study.RULES]
    paths = doc['paths']
    study.f.require(len(paths) == 144 and
                    expected == [(x['slot'], x['delay'], x['policy']) for x in paths] and
                    all(x['status'] in ('flat', 'residual') and
                        all(float(x['initial'][c]) < 0 for c in ('BTC', 'ETH')) for x in paths) and
                    all(any(x['delay'] == delay and x['status'] == 'residual' for x in paths)
                        for delay in study.DELAYS), 'unrecognized records')
    css = touch_view.HTML.split('</style>', 1)[0]
    css = css.replace('Exit liquidity', 'Delayed exits').replace("connect-src 'self'", "connect-src 'none'")
    return (css + CONTENT.replace('%%DATA%%', study.canonical(doc).replace('<', r'\u003c'))).encode()


if __name__ == '__main__':
    if sys.argv[1:] == ['build']:
        PAGE.write_bytes(render())
    elif not sys.argv[1:]:
        study.f.require(render() == PAGE.read_bytes(), 'exit comparison changed')
        print('Verified all 24 decisions and 144 simulated exits in the comparison')
    else:
        raise SystemExit('usage: python3 research/other/delay_view.py [build]')

