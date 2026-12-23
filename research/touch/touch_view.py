"""Loopback-only portfolio risk display and an independent offline incident viewer."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import time

import touch_analysis as analysis
import touch_feed as f
import touch_tape as tape

PORT=8783
PAGE=f.ROOT/'reports'/'Quotes.html'


def compact(view):
    """Do not expose the rest of the ledger or any execution controls."""
    points=[]
    for p in view['points']:
        x=p['metrics']
        points.append([p['t'],p['session'][:12],p['seq'],p['t']-min(p['times']),
                       p['books']['BTC'],p['books']['ETH'],x and x['equity'],x and x['exit_equity'],
                       x and x['cost'],x and x['thin'],x and x['alerts'],x and x['gross']])
    refs={k:[v['through'],v['equity'],v['account']['pos']['BTC']['qty'],v['account']['pos']['ETH']['qty']]
          for k,v in view['accounts'].items()}
    return dict(stats=view['stats'],points=points,accounts=refs,interruptions=view['interruptions'])


def data(checked,t):
    view=analysis.summary(checked)
    return dict(**compact(view),status=analysis.current(view,t))


def render(initial=None):
    raw=f.canonical(initial).replace('<',r'\u003c')
    return HTML.replace('%%PAYLOAD%%',raw).encode()


class Local(HTTPServer):
    allow_reuse_address=True
    def get_request(self):
        client,addr=super().get_request()
        client.settimeout(3)
        return client,addr

    def handle_error(self,request,client_address):
        # A disconnected viewer cannot stop collection.
        pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        expected='127.0.0.1:'+str(self.server.server_port)
        if self.headers.get_all('Host')!=[expected] or self.headers.get('Sec-Fetch-Site')=='cross-site':
            return self.send_error(403)
        if self.path=='/':
            raw,typ=render(),'text/html'
        elif self.path=='/data':
            raw,typ=f.canonical(self.server.publish()).encode(),'application/json'
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header('Content-Type',typ+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class Live:
    """Serve the last 60 verified batches from memory. Never query the trading ledger from HTTP."""
    def __init__(self):
        self.batches=deque(maxlen=60)
        self.lock=threading.Lock()
        self.server=None
        self.retry=0
        if f.ARCHIVE.is_file():
            rows=tape.tail(f.ARCHIVE,59)
            if rows:
                self.batches.extend(analysis.audit(rows))

    def publish(self):
        with self.lock:
            recent=list(self.batches)
        return data(recent,f.now()) if recent else None

    def __call__(self,row,paths):
        with self.lock:
            self.batches.append((row,paths))
        if self.server is None and time.monotonic()>=self.retry:
            self.retry=time.monotonic()+60
            try:
                server=Local(('127.0.0.1',PORT),Handler)
                server.publish=self.publish
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                self.server=server
            except OSError:
                self.server=None


HTML=r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Atlas · Exit liquidity</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<style>
:root{--ink:#162f37;--sub:#52686c;--navy:#143a47;--sea:#006c63;--coral:#b04523;--line:#d8e2df;--white:#fff}
*{box-sizing:border-box}body{margin:0;background:#f1f5f2;color:var(--ink);font:15px/1.5 -apple-system,system-ui,sans-serif;font-variant-numeric:tabular-nums}
main,header{width:min(1190px,93vw);margin:auto}
header,.row,.legend,.title,.scale{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
header{padding:18px 0;border-bottom:1px solid #b8cbc9}
header b{font-size:22px;letter-spacing:-1px}
.icon{display:inline-block;background:var(--navy);width:24px;height:24px;margin:0 9px -3px 0;clip-path:polygon(50% 0%,100% 100%,75% 100%,50% 46%,34% 79%,52% 79%,62% 100%,0 100%)}
small,.label,#flag{font:600 11px/1.45 ui-monospace,Menlo,monospace;letter-spacing:1px;text-transform:uppercase;color:var(--sub)}
#flag{padding:7px 12px;border-radius:30px;color:var(--white);background:var(--navy)}
#flag.problem{background:#973c19}
main{padding:33px 0 48px}h1,h2,h3,p{margin:0}h1{font:normal clamp(40px,5vw,63px)/1.1 Georgia,serif;letter-spacing:-.045em;margin:6px 0 11px}
h2{font-size:21px;letter-spacing:-.5px}p{color:var(--sub);max-width:82ch}.hero{font-size:17px}
.summary{background:var(--navy);color:#f4fffc;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border-radius:15px;padding:22px 0;margin:25px 0 16px}
.summary>div{padding:0 22px;border-left:1px solid #486875}.summary>div:first-child{border:none}
.summary strong{display:block;font:normal 36px/1.35 Georgia,serif;letter-spacing:-.6px;margin:4px 0}
.summary small,.summary span{color:#c1d8de}.summary span{font-size:13px;display:block}
.summary>div:nth-child(2) strong{color:#f8c799}
.grid{display:grid;grid-template-columns:minmax(0,1.75fr) minmax(0,1fr);gap:16px}
.card{padding:22px;border:1px solid var(--line);background:var(--white);border-radius:15px;min-width:0}
.below{margin-top:16px}
.legend{justify-content:flex-start;margin:10px 0 3px;color:var(--sub);font-size:13px}
.legend span:before{content:'';display:inline-block;width:17px;height:3px;margin:0 5px 4px 0;background:var(--sea)}
.legend span:nth-child(2):before{background:#476fb7}
.legend span:nth-child(3):before{background:#c45626;height:7px;border-radius:2px;margin-bottom:1px}
#plot{width:100%;height:247px;display:block;cursor:crosshair;touch-action:pan-y}
.scale{font-size:11px;color:var(--sub);margin-left:48px}
.slide{display:grid;grid-template-columns:auto 1fr auto;align-items:center;gap:14px;margin-top:12px}
button{border:1px solid #b4cac6;background:white;border-radius:7px;padding:6px 12px;font:inherit;color:var(--ink);cursor:pointer}
button:disabled{opacity:.42;cursor:default}button:hover{background:#f2f8f5}
:focus-visible{outline:3px solid #288d83;outline-offset:2px}
input{width:100%;margin:0;accent-color:var(--sea)}
.clock{font:normal 29px/1.4 ui-monospace,Menlo,monospace;margin:6px 0}
.row{padding:10px 0;gap:6px;font-size:14px;border-bottom:1px solid var(--line)}.row b{text-align:right}
.message{padding:11px 13px;background:#e5f3ef;color:#164e43;border-radius:9px;font-size:14px;margin-top:15px}
.warn{background:#ffecdc;color:#913715}.muted,footer{font-size:13px;color:var(--sub)}
#jump{font-size:13px}.scroller{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px;white-space:nowrap}
th,td{padding:10px 8px;border-bottom:1px solid var(--line);text-align:right}
td:first-child,th:first-child{padding-left:0;text-align:left}td:last-child,th:last-child{padding-right:0}
th{font-weight:550;font-size:12px;color:var(--sub)}td.bad{font-weight:600;color:var(--coral)}
footer{margin-top:22px;overflow-wrap:anywhere}footer p+p{margin-top:9px}
@media(max-width:900px){.grid{grid-template-columns:1fr}.summary>div{padding:0 12px}.summary strong{font-size:30px}}
@media(max-width:670px){.summary{grid-template-columns:1fr 1fr;row-gap:17px}.summary>div:nth-child(3){border:none}
.summary small{letter-spacing:0;font-size:10px}.summary span{font-size:12px}.summary strong{font-size:27px}
main{padding-top:23px}.card{padding:15px}.hero{font-size:15px}.legend{font-size:12px;gap:8px}
h2{font-size:19px}#plot{height:210px}header{padding:12px 0}.scale{font-size:10px}#flag{font-size:10px}
}
</style></head>
<body><header><div><b><i class="icon"></i>Atlas</b> &nbsp; <small>Paper risk</small></div><span id="flag" role="status">Loading</span></header>
<main><small id="range">BTC and ETH · Public quotes</small>
<h1>Could both positions close?</h1>
<p class="hero" id="lead">Waiting for paired best bids and offers.</p>
<div id="metrics" class="summary"></div>
<div class="grid">
<section class="card"><div class="title"><h2>Account value in USD</h2><button id="jump">Next thin quote</button></div>
<div class="legend"><span>At midpoint</span><span>Estimated exit</span><span>Insufficient size</span></div>
<canvas id="plot" role="img" aria-label="Simulated two-market equity. Gaps in both series mark interruptions."></canvas>
<div class="scale"><span id="start"></span><span id="end"></span></div>
<div class="slide"><button id="prev" aria-label="Earlier quote">←</button><input type="range" min="0" id="slider" aria-label="Quote pair" step="1"><button id="next" aria-label="Later quote">→</button></div>
</section>
<section class="card"><small id="point"></small><h2 id="when" class="clock"></h2>
<div id="stats"></div><div class="message" id="availability" aria-live="polite"></div></section>
</div>
<section class="card below"><div class="title"><h2>Best prices and displayed size</h2><span class="muted" id="account"></span></div>
<div class="scroller"><table><thead><tr><th>Asset</th><th>Position</th><th>To close</th><th>Bid</th><th>Bid size</th><th>Ask</th><th>Ask size</th><th>Size available</th></tr></thead><tbody id="legs"></tbody></table></div>
<p class="muted below">A short requires buying at the ask. A long requires selling at the bid. The estimate charges 4.5 basis points in fees and one additional basis point for slippage. It excludes deeper book levels, future funding and network delay.</p>
</section>
<section class="card below"><h2>Connection history</h2>
<p id="health" class="below"></p>
<div class="scroller"><table><thead><tr><th>Interruption</th><th>Last pair</th><th>First new pair</th><th>Observed gap</th></tr></thead><tbody id="interrupts"></tbody></table></div>
<p id="gapNote" class="muted below"></p>
</section>
<footer><p id="foot"></p><p>Paper positions are held fixed within each batch. Midpoint estimates can differ from the venue mark. No account controls, trade requests or paper time credits.</p><p id="id"></p></footer></main>
<script>
const saved=%%PAYLOAD%%;
const $=id=>document.getElementById(id), say=(id,text)=>$(id).textContent=text;
const fmt=(v,d=2)=>v==null?'—':Number(v).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
const money=v=>v==null?'—':(v<0?'−':'')+'$'+fmt(Math.abs(v));
const utc=t=>t==null?'—':new Date(t).toISOString().slice(11,23);
const day=t=>new Date(t).toLocaleDateString('en-GB',{timeZone:'UTC',month:'short',year:'numeric',day:'numeric'});
const fact=(a,b)=>'<div class="row"><span>'+a+'</span><b>'+b+'</b></div>';
const cells=(arr,bad=false)=>'<tr>'+arr.map((v,i)=>'<td class="'+(bad&&i===arr.length-1?'bad':'')+'">'+v+'</td>').join('')+'</tr>';
let payload=null,pts=[],idx=0,follow=true;
function flag(title,problem){
 say('flag',title);$('flag').classList.toggle('problem',problem)
}
function check(){
 if(saved||!payload)return;
 const s=payload.stats,last=pts[pts.length-1],t=Date.now();
 if(!last||!s.connected||t<last[0]||t-last[0]>12000){
  flag('Stale · last sample shown',true);return
 }
 const ref=payload.accounts[last[2]];
 if(!ref||t-ref[0]>90000||Math.floor(t/3600000)!==Math.floor(ref[0]/3600000)){
  flag('Account unavailable',true);return
 }
 flag(payload.status,payload.status!=='Observing')
}
function display(data){
 const old=pts[idx];payload=data;pts=data.points;
 const s=data.stats;
 if(saved)flag('Recorded recovery drill',false);else check();
 say('range',day(s.start)+' · '+utc(s.start).slice(0,8)+' – '+utc(s.end).slice(0,8)+' UTC');
 say('lead',s.valuations?'The best prices showed enough size in '+fmt(s.costed,0)+' of '+fmt(s.valuations,0)+' valued observations. The monitor withheld '+s.thin+' exit estimates for insufficient size.':''+s.pairs+' pairs collected. No current paper positions available for this sample.');
 $('metrics').innerHTML=[
  ['Paired quotes',fmt(s.pairs,0),s.sessions+' sessions · '+s.unpriced+' without account'],
  ['Insufficient size',s.valuations?fmt(s.thin*100/s.valuations,1)+'%':'—', (s.thin_by_coin.BTC||0)+' BTC · '+(s.thin_by_coin.ETH||0)+' ETH'],
  ['Median exit cost',money(s.median_cost),'On '+s.costed+' fully covered pairs'],
  ['Median delay',s.median_latency==null?'—':fmt(s.median_latency,0)+' ms','95th percentile '+fmt(s.latency_p95,0)+' ms']
 ].map(([k,n,d])=>'<div><small>'+k+'</small><strong>'+n+'</strong><span>'+d+'</span></div>').join('');
 $('slider').max=Math.max(pts.length-1,0);
 $('jump').disabled=!s.thin;
 say('start',utc(s.start).slice(0,8));say('end',utc(s.end).slice(0,8));
 say('health',fmt(s.quotes.BTC||0,0)+' BTC and '+fmt(s.quotes.ETH||0,0)+' ETH quote updates. '+(s.events.pong||0)+' heartbeat replies. '+s.alerts+' paired observations triggered midpoint risk warnings.');
 const breaks=data.interruptions.filter(r=>r.reason!=='stop');
 const labels={planned:'Planned disconnect',restart:'Process restart',timeout:'Quote timeout',transport:'Connection error',heartbeat:'Heartbeat timeout',invalid:'Invalid update',clock:'Clock change',connect:'Connection failed'};
 $('interrupts').innerHTML=breaks.length?breaks.map(r=>cells([labels[r.reason]||r.reason,utc(r.before),utc(r.next),r.next&&r.before?fmt((r.next-r.before)/1000,3)+' s':'—'])).join(''):cells(['No interruptions recorded','—','—','—']);
 say('gapNote','An observed gap runs from the last paired quote to the next fresh pair. The chart leaves separate sessions disconnected. A missing price cannot be interpreted as a fill.');
 say('id','Last batch '+s.last+' · '+s.head);
 say('foot',saved?'Archived public WebSocket drill. The observer resumed after a display error, then tested an intentional disconnection.':'Local public quote monitor. The view covers up to 60 recent batches and refreshes about every five seconds.');
 if(!pts.length){
   ['legs','stats','availability','point','when'].forEach(id=>say(id,''));
   $('plot').width=$('plot').width;
   ['prev','next','slider'].forEach(id=>$(id).disabled=true);
   return
 }
 $('slider').disabled=false;
 const firstThin=pts.findIndex(x=>x[9]&&x[9].length);
 const target=old&&!follow?pts.findIndex(x=>x[0]>=old[0]):-1;
 select(saved&&firstThin>=0?firstThin:target>=0?target:pts.length-1,false)
}
function select(i,clicked=true){
 if(!pts.length)return;
 idx=Math.max(0,Math.min(pts.length-1,i));
 if(clicked)follow=idx===pts.length-1;
 const [t,sid,key,lag,b,e,eq,exit,cost,thin,alerts,gross]=pts[idx],a=payload.accounts[key];
 $('slider').value=idx;$('prev').disabled=idx===0;$('next').disabled=idx===pts.length-1;
 say('point','Pair '+(idx+1)+' / '+pts.length+' · UTC');
 say('when',utc(t));
 $('stats').innerHTML=fact('Midpoint equity',money(eq))+fact('Gross exposure',money(gross))+fact('Exit cost',money(cost))+fact('Estimated exit equity',money(exit))+fact('Older quote age',lag+' ms');
 const warning=!a||thin.length||alerts.length;
 $('availability').className='message'+(warning?' warn':'');
 say('availability',!a?'Current account unavailable. Market prices only.':
  (alerts.length?alerts.join(', ')+'. ':'')+(thin.length?'Insufficient '+thin.join(' and ')+' size. Full exit unknown.':'Both best prices cover the recorded sizes.'));
 say('account',a?'Paper mark '+utc(a[0])+' UTC · '+money(a[1]):'No linked mark');
 $('legs').innerHTML=[b,e].map(([bid,bq,ask,aq],i)=>{
  const c=i?'ETH':'BTC',q=a?a[2+i]:null,low=thin&&thin.includes(c);
  return cells([c,q==null?'—':fmt(q,i?4:5),q==null?'—':q>0?'Sell':q<0?'Buy':'Flat',bid,bq,ask,aq,q==null||!q?'—':low?'Insufficient':'Enough'],low)
 }).join('');
 draw()
}
function draw(){
 if(!pts.length)return;
 const can=$('plot'),ctx=can.getContext('2d'),W=can.clientWidth,H=can.clientHeight,dpr=window.devicePixelRatio||1;
 can.width=W*dpr;can.height=H*dpr;ctx.scale(dpr,dpr);
 const s=payload.stats,all=pts.flatMap(r=>[r[6],r[7]]).filter(v=>v!=null);
 if(!all.length){ctx.fillStyle='#556e70';ctx.fillText('Market prices only',10,50);return}
 const low=Math.min(...all)-.1,high=Math.max(...all)+.1;
 const x=t=>64+(W-74)*(t-s.start)/Math.max(1,s.end-s.start),y=v=>10+(H-43)*(high-v)/(high-low);
 ctx.font='11px system-ui';ctx.textAlign='right';ctx.textBaseline='middle';
 for(const r of payload.interruptions){
  if(!r.before||!r.next)continue;
  ctx.fillStyle='#f1f3f0';ctx.fillRect(x(r.before),5,x(r.next)-x(r.before),H-15)
 }
 for(let i=0;i<=4;i++){
  const v=low+i*(high-low)/4;
  ctx.fillStyle='#54696e';ctx.fillText(fmt(v),58,y(v));ctx.strokeStyle='#dfe9e7';ctx.lineWidth=1;
  ctx.beginPath();ctx.moveTo(64,y(v));ctx.lineTo(W-10,y(v));ctx.stroke()
 }
 for(const [k,color] of [[7,'#476fb7'],[6,'#006c63']]){
  ctx.beginPath();ctx.strokeStyle=color;ctx.lineJoin='round';ctx.lineWidth=1.7;
  pts.forEach((p,i)=>{
   if(p[k]==null)return;
   const prior=pts[i-1];
   if(!prior||prior[k]==null||p[1]!==prior[1]||p[2]!==prior[2]||p[0]-prior[0]>2000){
    ctx.moveTo(x(p[0]),y(p[k]));ctx.lineTo(x(p[0])+.7,y(p[k]))
   }else ctx.lineTo(x(p[0]),y(p[k]))
  });ctx.stroke()
 }
 ctx.fillStyle='#c45626';
 for(const p of pts)if(p[9]&&p[9].length)ctx.fillRect(x(p[0])-1,H-19,2,9);
 const p=pts[idx],now=x(p[0]);ctx.strokeStyle='#213947';ctx.lineWidth=1;ctx.setLineDash([3,3]);
 ctx.beginPath();ctx.moveTo(now,4);ctx.lineTo(now,H-5);ctx.stroke();ctx.setLineDash([]);
 for(let k of [6,7])if(p[k]!=null){ctx.fillStyle=k===6?'#006c63':'#476fb7';ctx.beginPath();ctx.arc(now,y(p[k]),4,0,Math.PI*2);ctx.fill()}
}
$('slider').oninput=e=>select(+e.target.value);
$('prev').onclick=()=>select(idx-1);$('next').onclick=()=>select(idx+1);
$('jump').onclick=()=>{for(let i=1;i<=pts.length;i++){let k=(idx+i)%pts.length;if(pts[k][9]&&pts[k][9].length){select(k);return}}};
$('plot').onclick=e=>{
 if(!pts.length)return;
 const s=payload.stats,t=s.start+(s.end-s.start)*(e.offsetX-64)/($('plot').clientWidth-74);
 select(pts.reduce((a,p,i)=>Math.abs(p[0]-t)<Math.abs(pts[a][0]-t)?i:a,0))
};
window.addEventListener('resize',draw);
let failed=false;
async function refresh(){
 try{const r=await fetch('/data',{cache:'no-store',signal:AbortSignal.timeout(3500)});
 if(!r.ok)throw Error();
 const data=await r.json();if(!data)throw Error();failed=false;display(data)}
 catch{failed=true;flag('Feed unavailable · last sample',true)}
 setTimeout(refresh,5000)
}
if(saved)display(saved);else{refresh();setInterval(()=>{if(!failed)check()},1000)}
</script></body></html>"""


if __name__=='__main__':
    import touch_proof
    summary,view=touch_proof.run()
    expected=render(compact(view))
    if sys.argv[1:]==['check'] or PAGE.exists():
        f.require(PAGE.read_bytes()==expected,'changed dashboard')
    elif len(sys.argv)==1:
        with PAGE.open('xb') as out:
            out.write(expected)
    else:
        raise SystemExit('usage: python3 research/touch/touch_view.py [check]')
    print('Verified',len(view['points']),'quote pairs')

