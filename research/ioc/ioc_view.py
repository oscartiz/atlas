"""Standalone interactive execution receipts built from the two checked replays."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D, ROUND_DOWN
import sys

from history import ROOT, canonical, write
from ioc_depth import require
import ioc_samples as src
import ioc_score as score

PAGE=ROOT/'reports'/'Execution.html'


def breakdown(o,frames,pct):
    if o['filled'] is None:
        return []
    c=o['coin']
    side='asks' if o['reduce_only'] else 'bids'
    digits=src.LOTS[c]
    lot=D(1).scaleb(-digits)
    remaining=abs(D(o['qty']))
    taken=value=D(0)
    rows=[]
    for p,q in frames[o['frame']+1]['books'][c][side]:
        px=D(str(p))
        within=(px-D(o['limit']))*D(o['qty'])<=0
        units=(D(str(q))*pct/100).quantize(lot,rounding=ROUND_DOWN)
        fill=min(units,remaining) if within else D(0)
        rows.append([str(px),str(q),str(units),str(fill),within])
        taken+=fill
        value+=px*fill
        remaining-=fill
        if remaining==0 or not within:
            break
    require(taken==abs(D(o['filled'])) and value==D(o['notional']) and
            remaining==D(o['canceled']),'ladder does not explain order')
    return rows


def render(tape,summary,traces):
    sizes=src.sizing()
    ladders={}
    for pct,policies in traces.items():
        for paths in policies.values():
            require(len(paths)==len(sizes)*len(summary['timing']), 'missing path')
            for i,row in enumerate(paths):
                stamp=summary['timing'][i//len(sizes)]
                require(row['t']==sizes[i%len(sizes)]['t'] and row['window']==stamp['index'],
                        'misaligned path')
                frames=tape['windows'][row['window']]
                for o in row['orders']:
                    key='/'.join(map(str,[pct,row['window'],o['frame'],o['coin'],o['qty']]))
                    levels=breakdown(o,frames,int(pct))
                    require(ladders.setdefault(key,levels)==levels,'conflicting fill evidence')
    payload=dict(sizes=sizes,summary=summary,traces=traces,ladders=ladders)
    return HTML.replace('/*payload*/null',canonical(payload).replace('<',r'\u003c'))


def main():
    summary,traces=score.main()
    html=render(src.checked(),summary,traces)
    if sys.argv[1:]==['build'] and not PAGE.exists():
        write(PAGE,html.encode())
    require(PAGE.read_text()==html,'execution report differs')
    print('Verified execution report and price ladders')


HTML=r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Atlas · Basket execution</title>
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
.bars{display:grid;gap:17px;margin:25px 0}
.key,.bars button,.slot,.order{border:0;background:none;padding:0}
.bars button{display:grid;align-items:center;grid-template-columns:155px auto 135px;gap:18px;text-align:left}
.bars strong{text-align:right;font-size:14px}
.bars em{font-size:14px;font-style:normal;font-weight:620}
.bars button[aria-pressed=true] em{color:var(--green);text-decoration:underline;text-underline-offset:5px}
.bar{display:flex;height:23px;gap:1px;overflow:hidden;border-radius:5px}
.bar i{background:var(--color);display:block}
h2+p,.intro{color:var(--quiet);margin-top:5px;font-size:14px}
#map{display:grid;grid-template-columns:repeat(var(--columns),1fr);gap:3px;margin-top:13px}
.slot{height:20px;background:var(--color);border-radius:2px}
.slot:hover,.slot:focus-visible{outline:2px solid #1c4954;z-index:1}
.slot[aria-pressed=true]{box-shadow:inset 0 0 0 2px #1a303b,inset 0 0 0 4px white}
.filters{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.legend{margin-top:16px}
.stats{display:grid;grid-template-columns:1fr 1fr;gap:22px}
.stats>div{min-width:0}
.note{padding:15px 22px;background:#edf4f3}
.note b{font-size:18px}
#review .note b{font-size:15px}
.order{text-decoration:underline;color:#194880;text-underline-offset:3px;font-weight:600}
#path{margin:0 0 2px;color:var(--quiet)}
#route{margin:8px 0 0}
h3{font-size:16px}
#depth table td:last-child{font-weight:620}
#details table{margin-top:10px}
#ruleNote{min-height:21px}
#depth{border-top:1px solid var(--line)}
#depth:empty{display:none}
@media(max-width:740px){
 .bars button{grid-template-columns:auto 1fr;gap:6px}
 .bar{grid-row:2;grid-column:1/-1;height:17px}
 .stats{grid-template-columns:1fr;gap:15px}
 .slot{height:15px}
 #map{gap:2px}
 .note{padding:13px 17px}
 .step b{min-width:107px}
}
</style>
</head><body>
<nav><div><strong><i></i> Atlas <span>/ Execution</span></strong><a href="Breadth.html">Strategy study ↗</a></div></nav>
<main>
<header>
 <div class="between"><h1>Can the full basket trade?</h1><span class="tone">Simulation only</span></div>
 <p>Each order uses the price limit set before the next quote arrived. Follow the filled quantities through up to three attempts to close the short.</p>
 <p class="small" id="dates"></p>
</header>
<section class="panel">
 <div class="pad">
  <div class="between"><h2>Entry results by rule</h2>
   <div class="tabs" id="scope"><button data-mode="100">Displayed depth</button><button data-mode="10">10% available</button></div>
  </div>
  <p class="intro" id="context"></p>
  <div class="bars" id="bars"></div>
  <div class="legend" id="legend"></div>
 </div>
 <div class="note"><b id="ruleName"></b><p id="ruleNote"></p><p id="multi" class="intro"></p></div>
 <div class="pad">
  <div class="kpis" style="margin:0" id="totals"></div>
 </div>
 <div class="foot" id="pair"></div>
</section>
<section class="panel">
 <div class="pad">
  <div class="between"><h2>Inspect a basket</h2>
   <div class="filters">
    <label class="small">Window <select id="window"></select></label>
    <label class="small">Basket <select id="basket"></select></label>
   </div>
  </div>
  <p>Each row uses one set of five quotes. Columns use different requested dollar amounts from 25 historical rebalances. Select a cell to see its orders.</p>
  <div id="map"></div>
  <div class="legend" id="key"></div>
 </div>
 <div class="note" aria-live="polite"><p class="small" id="path"></p><b id="result"></b><p id="route"></p></div>
 <div class="scroll" id="legs"></div>
</section>
<section class="panel" id="review">
 <div class="pad"><h2>Order receipts</h2><p>Choose an order to examine its price levels. The exchange timestamps and local decision times are in UTC. Each unfilled remainder expires.</p></div>
 <div class="scroll" id="orders"></div><div id="depth"></div>
</section>
<section class="panel" id="details">
 <div class="pad"><h2>Cost of an immediate reversal</h2><p>Only confirmed round trips enter this calculation. Cost in basis points uses total filled sale proceeds. A negative cost is a gain. Dollar totals combine alternative simulations on the same books.</p></div>
 <div class="scroll" id="cost"></div>
 <div class="foot">Shortfall measures execution against each order’s own decision midpoint. Midpoint movement between the sale and the buyback is reported separately. The fee assumption is 4.5 basis points per fill. Each window stays within one funding hour.</div>
</section>
<div class="panel pad stats">
 <div><h3>What the screen sees</h3><p class="intro">New shorts need a spread within 5 basis points, at least $12 at the limit and enough depth on both sides inside a 10 basis point price band. Later prices cannot change an earlier instruction.</p></div>
 <div><h3>What can go wrong</h3><p class="intro">The next snapshot approximates execution. Orders can lose depth, miss a price or leave inventory. A missing confirmation freezes the affected leg. Reductions in other markets continue. Reused books cannot establish real fill probabilities or trading returns.</p></div>
</div>
<footer><a href="../docs/EXECUTION.md">Method and findings</a><a href="../evidence/ioc-results.json">Audit results</a><a href="../evidence/ioc-design.json">Recorded design</a></footer>
</main>
<script>
"use strict";
const data=/*payload*/null;
const report=data.summary, rows=data.sizes, n=rows.length, times=report.timing;
const el=id=>document.getElementById(id);
const rules=['Separate','Together','Reserve'];
const titles={Separate:'Per leg',Together:'All legs required',Reserve:'Double depth'};
const reasons={Separate:'Attempt every leg that passes its own checks, even when another leg is blocked.',
 Together:'Require enough depth for every leg before attempting any of them.',
 Reserve:'Require double the requested depth on both sides of every leg. Order sizes stay the same.'};
const cats=['full','partial','none','unknown'],colors={full:'#047960',partial:'#e59748',none:'#dae4e7',unknown:'#985a99'};
const labels={full:'Full basket',partial:'Incomplete basket',none:'No entry',unknown:'Unconfirmed'};
const esc=x=>String(x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const cash=(x,d=2)=>x==null?'Unknown':(Number(x)<0?'−$':'$')+Math.abs(x).toFixed(d);
const iso=t=>new Date(t).toISOString();
const time=t=>iso(t).slice(11,23);
const num=x=>x==null?'Unknown':String(+x);
function table(id,head,body){
 el(id).innerHTML='<table><thead><tr>'+head.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+body.map(r=>'<tr>'+r.map((c,k)=>'<td data-col="'+head[k]+'">'+c+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
}
let mode='100', policy='Together', pos=0, selected=0;
const paths=()=>data.traces[mode][policy];
const current=()=>paths()[pos];
const summary=()=>report.policies[mode][policy];
const block=(v,k)=>'<span><i class="dot" style="--color:'+colors[k]+'"></i>'+labels[k]+(v==null?'':' <b>'+v+'</b>')+'</span>';
function overview(){
 const q=summary();
 for(const b of el('scope').children)b.setAttribute('aria-pressed',String(b.dataset.mode===mode));
 el('context').textContent=mode==='100'?'Each bar includes all '+q.paths+' attempts and abstentions. Choose a rule for details.':
 'Only one tenth of each later price level remains available, rounded down to whole lots. Initial decisions stay fixed.';
 el('bars').innerHTML=rules.map(k=>{
   const a=report.policies[mode][k],r=a.outcomes;
   return '<button data-rule="'+k+'" aria-pressed="'+(policy===k)+'"><em>'+titles[k]+'</em><span class="bar">'+
      cats.filter(c=>r[c]).map(c=>'<i style="--color:'+colors[c]+';flex:'+r[c]+'" title="'+labels[c]+' · '+r[c]+'"></i>').join('')+
      '</span><strong>'+(r.full||0)+' / '+a.paths+' full</strong></button>';
 }).join('');
 el('legend').innerHTML=cats.map(k=>block(q.outcomes[k]||0,k)).join('');
 el('ruleName').textContent=titles[policy];
 el('ruleNote').textContent=reasons[policy];
 el('multi').textContent='Among '+q.multileg.paths+' requests for two or more markets, '+q.multileg.full_closed+' filled completely and closed. '+q.multileg.unresolved+' ended with unresolved inventory.';
 el('totals').innerHTML=[['Full and closed',q.full_closed],['Closed on first try',q.first_cover],['Closed after retry',q.later_cover],['Unresolved',q.unresolved]].map(([k,v])=>'<div><small>'+k+'</small><b>'+v+'</b></div>').join('');
 const c=report.paired[mode].together_vs_separate,b=report.paired[mode].reserve_vs_together;
 el('pair').textContent='Requiring all legs avoided '+(c.partial_skipped||0)+' incomplete entries compared with per-leg orders. Double depth skipped '+(b.full_skipped||0)+' additional baskets that would have filled completely. The closing counts include incomplete entries.';
 table('cost',['Rule','Closed','Sales','Sell shortfall','Buy shortfall','Midpoint move','Fees','Total cost','Cost in bp'],rules.map(k=>{
  const r=report.policies[mode][k],m=r.closed_cost;
  return [titles[k],r.closed,cash(m.sold),cash(m.entry_shortfall),cash(m.exit_shortfall),cash(m.drift),cash(m.fees),cash(m.roundtrip),m.bp==null?'—':m.bp.toFixed(2)];
 }));
 el('map').style.setProperty('--columns',n);
 el('map').innerHTML=paths().map((t,i)=>{
  const title='Window '+(t.window+1)+', basket '+(i%n+1)+' · '+labels[t.entry]+(t.flat?'':' · unresolved');
  return '<button class="slot" data-index="'+i+'" aria-label="'+title+'" title="'+title+'" style="--color:'+colors[t.entry]+'"></button>';
 }).join('');
 el('key').innerHTML=cats.map(k=>block(null,k)).join('');
 show(pos);
}

function show(i){
 pos=i;selected=0;
 const t=current(), w=Math.floor(i/n), j=i%n, basket=rows[j];
 el('window').value=w;el('basket').value=j;
 el('map').querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed','false');
 el('map').children[i].setAttribute('aria-pressed','true');
 el('path').textContent='Book window '+(t.window+1)+' · '+time(times[w].start)+' to '+time(times[w].end)+' UTC · Sizes from '+iso(basket.t).slice(0,10);
 el('result').textContent=labels[t.entry]+' · '+(t.flat?(t.orders.length?'Flat at end':'No orders'):'Unresolved inventory');
 el('route').textContent='Requested '+cash(Object.values(basket.amounts).reduce((a,b)=>a+b,0))+' · Known fees '+cash(t.fees,4)+' · Net '+cash(t.net,4);
 table('legs',['Market','Target sale','Initial check','Sold units','Bought back','Final position'],Object.entries(basket.amounts).map(([c,amount])=>{
  const a=t.orders.filter(o=>o.coin===c);
  const filled=xs=>xs.some(o=>o.filled==null)?'Unknown':String(+xs.reduce((v,o)=>v+Math.abs(+o.filled),0).toFixed(5));
  return [esc(c),cash(amount),esc(t.blocked[c]||'Passed'),filled(a.filter(o=>!o.frame)),filled(a.filter(o=>o.frame)),num(t.positions[c])];
 }));
 if(t.orders.length){
  table('orders',['Order','Decision','Limit','Later book','Requested','Filled','Canceled','Outcome'],t.orders.map((o,k)=>[
   '<button class="order" data-o="'+k+'">'+esc(o.coin)+' · '+(o.reduce_only?'Buy '+o.frame:'Sell')+'</button>',
   time(o.decided),num(o.limit),o.observed==null?'—':time(o.observed),Math.abs(+o.qty),o.filled==null?'Unknown':Math.abs(+o.filled),num(o.canceled),esc(o.result)]));
  depth(0);
 }else{
  el('orders').innerHTML='<div class="foot">No order passed the initial checks under this rule.</div>';
  el('depth').innerHTML='';
 }
}
function depth(index){
 selected=index;
 const t=current(), o=t.orders[index];
 [...el('orders').querySelectorAll('tbody tr')].forEach((r,i)=>r.classList.toggle('highlight',i===index));
 const k=[mode,t.window,o.frame,o.coin,o.qty].join('/'), levels=data.ladders[k];
 el('depth').innerHTML='<div class="note"><b>'+esc(o.coin)+' · '+(o.reduce_only?'Buyback':'Short sale')+' · '+esc(o.result)+'</b>'+
   '<p>First midpoint '+num(o.mid)+' · '+(o.reduce_only?'Buy at or below ':'Sell at or above ')+num(o.limit)+
   ' · Filled value '+cash(o.notional,4)+' · Fee '+cash(o.fee,4)+'</p></div><div class="scroll" id="ladder"></div>';
 if(!levels.length){el('ladder').innerHTML='<div class="foot">No usable confirmation. This leg stays unresolved.</div>';return}
 table('ladder',['Later price','Displayed units','Units available','Units filled','Price check'],levels.map(([p,q,a,x,inside])=>[num(p),num(q),num(a),num(x),inside?'Within limit':'Beyond limit']));
}
function choose(r,m){policy=r;mode=m;overview()}
el('dates').textContent=iso(times[0].start).slice(0,10)+' · '+time(times[0].start).slice(0,8)+' to '+time(times.at(-1).end).slice(0,8)+' UTC · '+times.length+' windows · '+report.audit.paths.toLocaleString('en-US')+' simulated paths · No exchange orders';
el('scope').onclick=e=>{if(e.target.dataset.mode)choose(policy,e.target.dataset.mode)};
el('bars').onclick=e=>{const b=e.target.closest('button');if(b)choose(b.dataset.rule,mode)};
el('map').onclick=e=>{if(e.target.matches('button'))show(+e.target.dataset.index)};
el('map').onkeydown=e=>{
 const change={ArrowRight:1,ArrowLeft:-1,ArrowUp:-n,ArrowDown:n}[e.key];
 if(change){e.preventDefault();show(Math.min(Math.max(+e.target.dataset.index+change,0),paths().length-1));el('map').children[pos].focus()}
};
el('orders').onclick=e=>{if(e.target.matches('button'))depth(+e.target.dataset.o)};
el('window').innerHTML=times.map((t,i)=>'<option value="'+i+'">'+(t.index+1)+'</option>').join('');
el('basket').innerHTML=rows.map((t,i)=>'<option value="'+i+'">'+(i+1)+'</option>').join('');
for(const id of ['window','basket'])el(id).onchange=()=>show(+el('window').value*n+(+el('basket').value));
pos=Math.max(0,paths().findIndex(t=>t.entry==='full'&&t.flat&&t.orders.length>2));
overview();
</script>
</body></html>
"""


if __name__=='__main__':
    if sys.argv[1:] not in ([],['build']):
        raise SystemExit('Usage: python3 research/ioc/ioc_view.py [build]')
    main()

