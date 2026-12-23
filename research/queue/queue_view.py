"""Build or verify the offline passive execution viewer from audited public observations."""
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

from history import ROOT,canonical
from queue_capture import PROOF
from queue_score import report
from touch_feed import require

PAGE=ROOT/'reports'/'Queue.html'


HTML="""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Atlas · Passive execution study</title>
<style>
:root{--bg:#f5f6f1;--paper:#fffffc;--ink:#153434;--muted:#516969;--line:#d8e2dc;--teal:#066958;--win:#17836d;--loss:#ab4e2c;--accent:#66539d}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
main,header{width:min(1170px,94%);margin:auto}
header,.row,.tags,.controls,.legend,.step{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
header{padding:18px 0;border-bottom:1px solid #bdcfc6}
.brand,.cap,label,.badge,.mini{font:600 11px/1.4 ui-monospace,monospace;letter-spacing:1.15px;text-transform:uppercase}
.brand{font-size:13px;display:flex;gap:12px;align-items:center}.brand i{display:inline-block;width:25px;height:22px;background:linear-gradient(135deg,transparent 32%,#017b68 32% 48%,transparent 48% 56%,#017b68 56% 72%,transparent 72%)}
h1,h2,h3,p{margin:0}h1{font-size:clamp(31px,3.7vw,49px);line-height:1.1;letter-spacing:-.046em;font-weight:650;margin:10px 0 12px}
h2{font-size:20px;line-height:1.32;letter-spacing:-.025em}h3{font-size:16px}
p,.caption,small,footer,.cap,.mini{color:var(--muted)}small{font-size:13px}
.hero{padding:27px 0 23px}.hero p{max-width:910px;font-size:16px}
.badge{background:#e6e2f2;color:#594582;border-radius:4px;padding:5px 9px}.tags{gap:15px;font-size:13px}
.box{background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:22px;min-width:0;margin-bottom:16px}
.grid{display:grid;gap:16px;grid-template-columns:minmax(0,1.44fr) minmax(0,1fr)}
#stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border-top:1px solid var(--line);padding:16px 0;gap:10px;margin-top:17px}
#stats strong{display:block;font-weight:600;font-size:clamp(22px,2.4vw,31px);letter-spacing:-.04em}
select,button{line-height:1.3;font-family:inherit;font-weight:500;font-size:14px;color:var(--ink);min-height:39px;max-width:100%;border:1px solid #bacbc4;border-radius:7px;padding:7px 10px;background:white;cursor:pointer}
button:hover,select:hover{background:#eef5f0}button:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #6947b7;outline-offset:3px}
.controls{gap:6px;align-items:center;justify-content:flex-start}label{display:flex;align-items:center;gap:10px;color:var(--muted)}
.legend{font-size:13px;justify-content:flex-start;gap:16px;margin:15px 0 4px}.legend span{display:flex;align-items:center;gap:6px}
.legend i{height:12px;width:12px;border-radius:3px}
.win{background:var(--win)}.loss{background:#ce7145}.same{background:#cddeda}.missing{background:#f2f2ed}.part{background:repeating-linear-gradient(130deg,#8175ad,#8175ad 3px,#d2cde3 3px,#d2cde3 6px)}
#map{display:grid;grid-template-columns:78px minmax(0,1fr);gap:5px 8px;align-items:center}
#map b{font-size:13px;font-weight:500}
.cells,.axis{display:grid;grid-template-columns:repeat(48,minmax(0,1fr));gap:3px}
.cells button{display:block;border:0;padding:0;width:100%;height:29px;min-height:0;border-radius:3px}
.cells button:hover{filter:brightness(.82)}.cells button[aria-pressed=true]{box-shadow:inset 0 0 0 2px white;outline:2px solid #142c2c;outline-offset:0}
.axis{font-size:11px;color:var(--muted);margin-bottom:1px}.axis span{text-align:left;grid-column:span 6}
.step{border-top:1px solid var(--line);padding-top:14px;margin-top:15px}
#label{font-size:17px}.caption{font-size:13px;line-height:1.5;margin-top:6px}
table{border-collapse:collapse;width:100%;text-align:right;font-size:14px;margin-top:10px}td,th{padding:9px 2px;border-bottom:1px solid var(--line)}td:first-child,th:first-child{text-align:left}th{color:var(--muted);font-weight:500;font-size:12px}
tr:last-child td{border:0}tr.active{background:#e8f5ef}
.note{padding:12px 14px;background:#edf6f2;border-radius:8px;margin-top:14px;font-size:14px}
#pricing div,#checks div{display:flex;justify-content:space-between;align-items:baseline;gap:12px;padding:9px 0;border-bottom:1px solid var(--line);font-size:14px}
#pricing b,#checks b{white-space:nowrap}.good{color:var(--teal)}.bad{color:var(--loss)}
#pricing div:last-child,#checks div:last-child{border:none}#pricing div:last-child{font-weight:650}
.spacer{margin-top:15px}summary{font-weight:600;font-size:16px;cursor:pointer}
footer{padding:4px 0 28px;font-size:13px}#slot{font-family:ui-monospace,monospace}#back,#forward{font-size:18px;width:41px}
@media(max-width:840px){.grid{grid-template-columns:1fr;gap:0}.box{padding:17px}#stats{grid-template-columns:repeat(2,minmax(0,1fr))}.cells,.axis{gap:2px}.hero{padding:18px 0}#map{grid-template-columns:64px minmax(0,1fr)}}
@media(max-width:560px){body{font-size:14px}.hero p{font-size:14px}.cap,label,.mini,.badge{font-size:10px}.box{padding:13px}.brand{font-size:11px}.tags{font-size:12px}header{gap:9px;padding:13px 0}.legend{font-size:11px;gap:10px}.legend i{height:10px;width:10px}.axis{font-size:10px}#map b{font-size:11px}.cells,.axis{gap:1px}.cells button{border-radius:1px}td,th{font-size:12px;padding-inline:0}#map{grid-template-columns:50px minmax(0,1fr);gap:5px}.caption,small{font-size:12px}.controls{width:100%}.controls select{flex:1}#choice{width:100%}#choice select{flex:1;min-width:0}.step{align-items:flex-start}#stats small{font-size:11px}h2{font-size:18px}}
@media(max-width:380px){td,th{font-size:10.5px}#label{font-size:15px}.box{padding:10px}.controls button{padding:5px}#stats strong{font-size:20px}.axis{font-size:9px}.legend{gap:7px}}
</style></head><body>
<header><div class="brand"><i></i>Atlas &nbsp;/&nbsp; Execution research</div><div class="tags"><span id="range"></span><span class="badge">Public feed · No orders</span></div></header>
<main>
<div class="hero"><div class="cap">BTC and ETH perpetuals &nbsp; / &nbsp; Eight minutes</div>
<h1>Is it worth waiting for a passive fill?</h1><p id="answer"></p></div>
<section class="box"><div class="row"><div><h2>Waiting versus crossing immediately</h2>
<p class="caption">Each column represents one ten-second decision time. Choose a cell to inspect the evidence.</p></div>
<label id="choice">Fill assumption<select id="policy"><option value="Queue">Displayed queue</option><option value="Through">Beyond the limit only</option><option value="Front">First in line</option></select></label></div>
<div id="stats"></div><div id="map"></div>
<div class="legend"><span><i class="win"></i>Cheaper</span><span><i class="loss"></i>Costlier</span><span><i class="same"></i>Equal</span><span><i class="part"></i>Incomplete</span><span><i class="missing"></i>Missing data</span></div>
<div class="step"><div><b id="label"></b><p class="caption" id="status"></p></div>
<div class="controls"><button id="back" aria-label="Previous time">←</button><select id="slot" aria-label="Decision time"></select><button id="forward" aria-label="Next time">→</button><select id="leg" aria-label="Instrument and direction"></select></div></div></section>
<div class="grid">
<section class="box"><h2>Execution receipt</h2><p id="details" class="caption"></p><div id="receipt"></div><div class="note" id="print"></div></section>
<section class="box"><h2>Where savings came from</h2>
<p class="caption" id="subset"></p><div id="pricing"></div><p class="caption" id="post"></p>
<div class="note" id="assumption"></div></section></div>
<section class="box"><h2>Compare all four assumptions</h2>
<p class="caption" id="sample"></p><table><thead><tr><th>Route</th><th>Any passive</th><th>Complete</th><th>Missed</th><th>Fees, bp</th><th>Cost, bp</th></tr></thead><tbody id="routes"></tbody></table>
<p class="caption">A miss means immediate crossing completed and the delayed route did not. An incomplete quantity is left unpriced. Costs and fees use only cases where every route completed.</p></section>
<details class="box"><summary id="verdict"></summary><div id="checks"></div><p class="caption">Passing would justify further study only. These are hypothetical orders in the same markets at the same times. The sample cannot establish profitability or a live probability of filling.</p></details>
<footer>Atlas · A basis point (bp) is 0.01%. Costs include simulated fees plus the signed price difference from the decision midpoint. Size, price, and time come from public quotes and trade reports. No account was accessed by the recorder.</footer>
</main>
<script>
const sample=__SAMPLE__;
const el=id=>document.getElementById(id), M=sample.metrics,T=M.total,R=sample.rows,groups=['BTC buy','BTC sell','ETH buy','ETH sell'],
names={Cross:'Immediate',Queue:'Displayed queue',Through:'Beyond only',Front:'First in line'},
how={Queue:'Trades at the passive price must first consume the displayed size ahead. Trades beyond it count toward a fill.',Through:'Only trades beyond the passive price count toward a fill. Prints at the same price are ignored.',Front:'Every qualifying trade at or beyond the passive price counts. This assumes an optimistic place at the front of the queue.'},
fixed=(x,n=2)=>x==null?'—':Number(x).toFixed(n).replace(/^-0[.]0+$/,s=>s.slice(1)),
sign=x=>x==null?'—':(x>=.005?'+':'')+fixed(x),
clock=t=>new Date(t).toISOString().slice(11,19),stamp=t=>new Date(t).toISOString().slice(11,23),
policy=()=>el('policy').value;
function size(r){return r.coin==='BTC'?.002:.06}
function qty(r,n){return fixed(n,r.coin==='BTC'?5:4)}
function bp(r,k){
 const z=r.paths[k];if(+z.left)return null;
 return +z.cost*10000/(size(r)*((+r.initial[4]+ +r.initial[6])/2));
}
function delta(r,k){
 if(r.reason||+r.paths.Cross.left||+r.paths[k].left)return null;
 return bp(r,'Cross')-bp(r,k);
}
function color(r,k){
 if(r.reason)return 'missing';
 const x=delta(r,k);
 return x==null?'part':x>1e-9?'win':x< -1e-9?'loss':'same';
}
function reason(r){return ({session:'Connection gap',initial:'Missing decision quote',arrival:'No timely arrival quote',fallback:'No timely fallback quote'})[r.reason]}
function explain(r,k){
 if(r.reason)return reason(r);
 const x=delta(r,k);
 if(x==null)return 'Incomplete fill on at least one route';
 if(Math.abs(x)<1e-9)return 'Same total cost';
 return fixed(Math.abs(x))+' bp '+(x>0?'cheaper':'costlier')+' than immediate crossing';
}
el('range').textContent=new Date(sample.start).toLocaleDateString('en-GB',{timeZone:'UTC',day:'numeric',month:'short',year:'numeric'})+' · '+clock(sample.start)+'–'+clock(sample.start+480000)+' UTC';
const q=T.paths.Queue;
el('answer').textContent='The displayed queue model assigned passive fills to '+q.maker+' of '+T.usable+' usable cases. Waiting missed '+q.misses+' orders that immediate crossing could finish. These estimates depend on the assumed queue position and cancellation time.';
for(let i=0;i<48;i++)el('slot').add(new Option(clock(R[i*4].t),i));
groups.forEach((k,j)=>el('leg').add(new Option(k,j)));
const labels={coverage:'At least 90% of opportunities usable',comparisons:'At least 80% complete on every route',no_new_misses:'No new missed completions with the displayed queue',savings:'Positive average savings with the displayed queue',strict:'Positive average savings using only trades beyond the limit',consistency:'Displayed queue saves money in all four groups'};
el('checks').innerHTML=Object.entries(labels).map(([k,t])=>'<div><span>'+t+'</span><b class="'+(M.checks[k]?'good':'bad')+'">'+(M.checks[k]?'Passed':'Unmet')+'</b></div>').join('');
el('verdict').textContent=Object.values(M.checks).filter(Boolean).length+' of 6 conditions for a longer trial passed';
el('sample').textContent=T.usable+' of '+T.scheduled+' cases had all required quotes. '+T.matched+' completed on all four routes. '+T.late+' had relevant trades in the final 400 ms before assumed cancellation.';
function receipt(){
 const k=policy(),slot=+el('slot').value,leg=+el('leg').value,pos=4*slot+leg,r=R[pos];
 document.querySelectorAll('.cells button').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.position===pos)));
 el('label').textContent=groups[leg]+' · '+clock(r.t)+' UTC';
 el('status').textContent=explain(r,k);
 el('details').textContent='Requested '+qty(r,size(r))+' '+r.coin+'. Quote times below use the venue clock.';
 if(r.reason){
   el('receipt').innerHTML='';
   el('print').textContent='Excluded from every route. '+reason(r)+'. No fill or price was inferred.';
   return;
 }
 const own=r.side==='buy'?4:6;
 const stages=[['Decision',r.initial],['Arrival',r.arrival],['Fallback',r.fallback]];
 let tape='<table><thead><tr><th>Quote</th><th>Time</th><th>Bid</th><th>Ask</th></tr></thead><tbody>'+stages.map(([t,e])=>'<tr><td>'+t+'</td><td>'+stamp(e[3])+'</td><td>'+e[4]+'</td><td>'+e[6]+'</td></tr>').join('')+'</tbody></table>';
 tape+='<table class="spacer"><thead><tr><th>Route</th><th>Maker</th><th>Taker</th><th>Left</th><th>Cost, bp</th></tr></thead><tbody>'+['Cross',k].map(z=>{
   const x=r.paths[z];return '<tr><td>'+names[z]+'</td><td>'+qty(r,x.maker)+'</td><td>'+qty(r,x.taker)+'</td><td>'+qty(r,x.left)+'</td><td>'+fixed(bp(r,z))+'</td></tr>';
 }).join('')+'</tbody></table>';
 el('receipt').innerHTML=tape;
 el('print').textContent=r.joined?'The post at $'+r.initial[own]+' faced '+qty(r,r.arrival[own+1])+' '+r.coin+' ahead. Opposing trades totaled '+qty(r,r.at)+' at that price and '+qty(r,r.through)+' beyond it. The cancellation interval included '+qty(r,r.late)+' of the total.':'The best price changed before arrival. All waiting routes assign zero passive quantity and try to cross later.';
}
function paint(){
 const k=policy(),d=T.paths[k],a=sample.diagnostics[k],v=a.attribution_bp;
 el('stats').innerHTML=[['Avg. saving',sign(d.savings_bp)+' bp',d.comparable+' matched cases'],['Passive fills',d.maker+' / '+T.usable,d.all_passive+' fully passive'],['Complete fills',d.full+' / '+T.usable,T.paths.Cross.full+' immediate'],['Missed fills',d.misses,d.recovered+' completed only by waiting']].map(([t,y,z])=>'<div><span class="cap">'+t+'</span><strong>'+y+'</strong><small>'+z+'</small></div>').join('');
 el('map').innerHTML='<span></span><div class="axis">'+Array.from({length:8},(_,i)=>'<span>+'+i+'m</span>').join('')+'</div>'+groups.map((name,j)=>'<b>'+name+'</b><div class="cells">'+Array.from({length:48},(_,i)=>{
  const n=4*i+j,r=R[n],title=name+' '+clock(r.t)+' · '+explain(r,k);
  return '<button data-position="'+n+'" title="'+title+'" aria-label="'+title+'" class="'+color(r,k)+'"></button>';
 }).join('')+'</div>').join('');
 el('subset').textContent='Average across '+d.comparable+' cases where both routes finished. Positive values favor waiting.';
 el('pricing').innerHTML=[['Fee savings',v.fees],['Passive price improvement',v.passive_price],['Price change on delayed fills',v.delayed_price],['Total savings',v.net]].map(([name,z])=>'<div><span>'+name+'</span><b class="'+(z<0?'bad':'good')+'">'+sign(z)+' bp</b></div>').join('');
 el('post').textContent=a.post_fill_bp==null?'No passive quantity was assigned.':'At the fallback quote, the midpoint had moved against '+a.adverse+' of '+d.maker+' passive fills. The mean signed change from the posted price was '+sign(a.post_fill_bp)+' bp before fees.';
 el('assumption').textContent=how[k];
 el('routes').innerHTML=['Cross','Through','Queue','Front'].map(z=>{
  const u=T.paths[z];
  return '<tr class="'+(z===k?'active':'')+'"><td>'+names[z]+'</td><td>'+u.maker+'</td><td>'+u.full+'</td><td>'+u.misses+'</td><td>'+fixed(u.common_fees_bp)+'</td><td>'+fixed(u.common_cost_bp)+'</td></tr>';
 }).join('');
 receipt();
}
function choose(pos){
 el('leg').value=pos%4;el('slot').value=Math.floor(pos/4);receipt();
}
el('map').onclick=e=>{if(e.target.dataset.position!=null)choose(+e.target.dataset.position)};
el('slot').onchange=el('leg').onchange=receipt;
el('policy').onchange=paint;
el('back').onclick=()=>{el('slot').value=(+el('slot').value+47)%48;receipt()};
el('forward').onclick=()=>{el('slot').value=(+el('slot').value+1)%48;receipt()};
paint();
const first=R.findIndex(x=>!x.reason&&x.joined&&+x.paths.Queue.maker>0);
choose(first>=0?first:Math.max(0,R.findIndex(x=>!x.reason)));
</script></body></html>
"""


def page(doc):
    return HTML.replace('__SAMPLE__',canonical(doc).replace('<',r'\u003c'))


def run(check=False):
    current=report()
    require(json.loads(PROOF.read_text())==current,'unverified execution record')
    rendered=page(current)
    if check:
        require(PAGE.read_text()==rendered,'changed execution viewer')
    else:
        PAGE.write_text(rendered)
    print('Verified',len(current['rows']),'scheduled route comparisons')


if __name__=='__main__':
    if sys.argv[1:] not in ([],['check']):
        raise SystemExit('Use check or no arguments')
    run(bool(sys.argv[1:]))
