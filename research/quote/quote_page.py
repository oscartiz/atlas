"""Generate the offline viewer only from the verified, fixed public testnet study."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from history import ROOT, canonical, load, write
import quote_study as study


PAGE = ROOT/"reports"/"Testnet.html"


def render():
    result = study.run()
    samples = load(study.DATA)["sample"]["samples"]
    rows = result["observations"]
    for row in rows:
        event = samples[row["index"]]
        coin = row["coin"]
        gates = [event[k]["state"]["last_gate"][coin] for k in ("initial","final")]
        row["guard"] = next((g for g in gates if g),None)
        row["bids"] = [event[k][coin]["response"]["levels"][0][0] for k in ("quote","1","5")]
        row["second"] = [event[k][coin]["response"]["levels"][0][1]["px"] for k in ("quote","5")]
    # The explanatory text describes this one archived sample only.
    assert len(rows)==24 and sum(r["passed"] for r in rows)==16
    assert all(r["side"]=="short" and r["depth"]["requested"]["full"] and
               r["depth"]["reverse"]["full"] and r["later"]["1"]["depth"]["full"] and
               (r["passed"] or r["guard"]=="Adverse order book") for r in rows)
    assert [(r["coin"],r["index"]) for r in rows if not r["later"]["5"]["depth"]["full"]]==[("ETH",2)]
    return HTML.replace("/*ROWS*/[]",canonical(rows).replace("<",r"\u003c"))


HTML=r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Atlas · Testnet liquidity</title>
<style>
:root{--ink:#13283b;--dim:#506373;--blue:#2454a1;--hair:#d7e1e5;--teal:#08745f;--warm:#a24611}
*{box-sizing:border-box}body{margin:0;background:#f5f7f8;color:var(--ink);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
main,header{width:min(1060px,93%);margin:auto}header{padding:22px 0 16px;display:flex;justify-content:space-between;border-bottom:1px solid #cbd6dc;align-items:center;gap:10px}
.brand{display:flex;align-items:center;gap:8px}.brand strong{font-size:19px;letter-spacing:-.5px}.brand span{margin-left:5px;padding-left:14px;border-left:1px solid #cbd6dc;color:var(--dim)}
.label,small,dt{font-size:11px;font-weight:650;letter-spacing:1.15px;text-transform:uppercase;color:var(--dim)}
.flag{background:#e1e9f6;padding:6px 10px;border-radius:5px;color:#23477b}
h1{font-size:clamp(28px,4vw,42px);letter-spacing:-1.2px;line-height:1.13;margin:7px 0 12px}
h2{font-size:20px;line-height:1.22;letter-spacing:-.4px;margin:0}p{margin:0;color:var(--dim)}.lead{margin:30px 0 24px}.lead p{max-width:815px;font-size:16px}
section{background:white;border:1px solid var(--hair);border-radius:14px;margin:16px 0;padding:24px}
.line{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.key{display:flex;gap:13px;font-size:13px;color:var(--dim);flex-wrap:wrap}
.key span:before{display:inline-block;content:"";width:10px;height:10px;margin-right:6px;border-radius:3px;background:#95d3c0}
.key .block:before{background:#bcc7d1}.key .part:before{background:#efa461}
#matrix{display:grid;gap:9px;margin:19px 0 12px}
.strip{display:grid;grid-template-columns:50px 1fr;gap:12px;align-items:center}
.strip b{font-size:15px}.cells{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:6px}
button{font:inherit;cursor:pointer;transition:box-shadow .12s ease;color:inherit}button:focus-visible{outline:3px solid var(--blue);outline-offset:3px}
.slot{font-size:14px;font-weight:650;background:#d8f1e8;color:#075643;border:0;border-radius:6px;height:46px;padding:0}
.veto{background:#e6ebf0;color:#52616e}.partial{background:#ffe2c2;color:#9d3c00}
.slot:hover{box-shadow:0 0 0 2px #91a9bc inset}.slot[aria-pressed=true]{box-shadow:0 0 0 2px var(--ink) inset}
.note{font-size:13px}.jump{padding:0;background:none;border:0;font-weight:600;color:var(--blue);font-size:13px}
.split{display:grid;grid-template-columns:1.55fr 1fr;gap:0;padding:0}.left,.right{min-width:0;padding:24px}
.right{border-left:1px solid var(--hair)}.sub{font-size:14px;margin:7px 0 16px}.status{font-size:12px;font-weight:650;background:#edf3fa;color:var(--blue);padding:4px 9px;border-radius:4px}
.bands{display:grid;grid-template-columns:86px minmax(74px,1fr) 139px;gap:16px 12px;align-items:center;font-size:14px}
.bands .qty{text-align:right;white-space:nowrap;font-weight:600}
.track{background:#e8eef2;height:14px;border-radius:4px;overflow:hidden}.track div{background:var(--teal);height:100%;border-radius:3px}.track .short{background:#e28b39}
#reason{margin-top:22px;border-left:3px solid var(--blue);padding:1px 0 1px 14px;color:var(--ink);font-size:14px}
#reason[data-gap=true]{border-left-color:#e28b39}dl{margin:12px 0 0}dl div{display:flex;align-items:baseline;justify-content:space-between;gap:10px;border-top:1px solid #e7ecef;padding:6px 0}dt{font:inherit;text-transform:none;letter-spacing:0;font-size:14px}dd{font-weight:600;margin:0;text-align:right}
footer{display:grid;grid-template-columns:1fr 1fr;gap:30px;font-size:13px;margin:22px 0 40px}footer b{display:block;margin-bottom:6px}a{color:var(--blue)}
@media(max-width:860px){.split{grid-template-columns:1fr}.right{border:0;border-top:1px solid var(--hair)}.cells{grid-template-columns:repeat(6,minmax(0,1fr))}.slot{height:38px}.strip{gap:5px;grid-template-columns:43px 1fr}#matrix{gap:15px}}
@media(max-width:600px){main,header{width:92%}.brand span{display:none}header{padding:16px 0 13px}.lead{margin:22px 0 17px}.lead p{font-size:15px}.label,small{font-size:10px}section,.left,.right{padding:16px}.slot{font-size:12px}.bands{grid-template-columns:61px minmax(30px,1fr) 101px;font-size:12px;gap:14px 6px}.track{height:11px}.line{gap:8px}footer{grid-template-columns:1fr;gap:14px}.key{font-size:12px;gap:9px}.strip b{font-size:13px}.cells{gap:5px}.lead h1{letter-spacing:-.8px}h2{font-size:18px}}
</style></head>
<body>
<header><div class="brand"><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><path d="M2 20 10 4H15L7 20Z" fill="#096b64"/><path d="m12 20 5-10 5 10Z" fill="#193756"/></svg><strong>Atlas</strong><span>Execution research</span></div><div class="label flag">Testnet · No orders sent</div></header>
<main>
<div class="lead"><small>20 December 2026 &nbsp; / &nbsp; 21:51–21:54 UTC</small>
<h1>How long did the quote hold?</h1>
<p>All 16 quotes that passed the paper and liquidity checks still showed the full size at the first follow-up. At the second, one ETH quote covered only 68% of the proposed sale.</p></div>
<section>
<div class="line"><h2>12 observations per market</h2><div class="key"><span>Full size</span><span class="part">Partial</span><span class="block">Paper veto</span></div></div>
<div id="matrix"></div>
<div class="line"><p class="note">Choose a window to inspect coverage about five seconds later. Windows are 15 seconds apart.</p><button class="jump" id="reset">Show ETH shortfall ↗</button></div>
</section>
<section class="split" aria-live="polite">
<div class="left">
<div class="line"><h2 id="selected"></h2><div class="status" id="status"></div></div>
<p class="sub" id="order"></p>
<div id="bars" class="bands"></div><p id="reason"></p>
</div>
<div class="right"><h2>At the decision</h2><dl id="fields"></dl></div>
</section>
<footer>
<div><b>What the bars measure</b><p>Each bar shows the quantity available at the original sell limit or better, capped at the proposed size. Later books are snapshots. They cannot establish whether an immediate-or-cancel order would have filled. The new two-second entry deadline would have expired before the last check.</p></div>
<div><b>How to read the costs</b><p>Each scenario assumes $500 of simulated equity. Round-trip cost uses both sides of one book and 4.5 basis points per fill, with no holding period or funding. Repeated windows share paper signals. <a href="../evidence/testnet-quotes.json">Inspect the saved data</a>.</p></div>
</footer>
</main>
<script>
const rows=/*ROWS*/[];
const el=id=>document.getElementById(id),fmt=(x,n)=>Number(x).toFixed(n),money=x=>'$'+Number(x).toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1});
const stamp=t=>new Date(t).toISOString().slice(11,19)+' UTC';
const make=(type,txt,cls)=>{let e=document.createElement(type);e.textContent=txt;if(cls)e.className=cls;return e};
function select(i){
 const r=rows[i],d=r.depth,unit=r.coin==='BTC'?5:4,n=Math.abs(+r.qty),size=x=>fmt(x,unit),late=r.later['5'],gap=!late.depth.full;
 document.querySelectorAll('.slot').forEach((b,j)=>b.setAttribute('aria-pressed',String(+b.dataset.row===i)));
 el('selected').textContent=r.coin+'  ·  '+stamp(d.book_ms);
 el('status').textContent=r.passed?'Passed public checks':'Paper veto';
 el('order').textContent='Simulated sale of '+size(n)+' '+r.coin+' · Limit '+money(d.price);
 let bars=el('bars');bars.replaceChildren();
 for(const [when,s] of [['At quote',d.requested],...['1','5'].map(k=>['+'+fmt(r.later[k].elapsed_ms/1000,2)+' s',r.later[k].depth])]){
  const f=Number(s.covered)/n;
  let track=make('div','','track'),fill=make('div','',s.full?'':'short');
  fill.style.width=(100*f)+'%';track.append(fill);track.title=s.levels+' price levels used';
  bars.append(make('span',when),track,make('span',size(s.covered)+' · '+fmt(100*f,0)+'%','qty'))
 }
 const why=el('reason');why.dataset.gap=String(gap);
 why.textContent=!r.passed?'An adverse order book on the paper feed blocked this signal. The displayed quantities show what the separate testnet book contained.':gap?
 'The best bid stayed at '+money(r.bids[2].px)+'. The second bid fell from '+money(r.second[0])+' to '+money(r.second[1])+', below the limit. That left '+size(n-Number(late.depth.covered))+' '+r.coin+' uncovered.':'The requested size was visible at all three checks. Liquidity between snapshots is unknown.';
 const list=el('fields');list.replaceChildren();
 const cost=r.immediate_return_cost;
 for(const [name,value] of [['Paper mark','$'+Number(r.paper_mark).toLocaleString('en-US')],['Testnet bid / ask',money(d.bid)+' / '+money(d.ask)],['Bid levels needed',d.requested.levels],['Ask levels to reverse',d.reverse.levels],['Round-trip cost','$'+fmt(cost.combined,4)+' · '+fmt(cost.bps_of_entry,2)+' bp'],['Paper record',r.paper_tip]]){
  const line=make('div','');line.append(make('dt',name),make('dd',value));list.append(line)
 }
}
for(const c of ['BTC','ETH']){
 const strip=make('div','','strip'),cells=make('div','','cells');strip.append(make('b',c),cells);
 rows.forEach((r,i)=>{if(r.coin!==c)return;
  const pct=Math.round(Number(r.later['5'].depth.covered)/Math.abs(+r.qty)*100);
  const b=make('button',r.passed?pct+'%':'Veto','slot '+(!r.passed?'veto':pct<100?'partial':''));
  b.dataset.row=i;b.title=c+' '+stamp(r.depth.book_ms)+' · '+b.textContent;
  b.setAttribute('aria-label',b.title);b.onclick=()=>select(i);cells.append(b)
 });el('matrix').append(strip)
}
el('reset').onclick=()=>select(rows.findIndex(r=>!r.later['5'].depth.full));el('reset').click();
</script></body></html>
'''


if __name__=="__main__":
    write(PAGE,render().encode())
    print("Rebuilt",PAGE.name)
