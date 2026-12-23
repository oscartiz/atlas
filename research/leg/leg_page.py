"""Reconcile each loss trigger with the closed ledger and render a network-free review."""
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
from math import isclose
from history import canonical,ROOT,digest,load,write
from basket_diagnostics import attribution
import leg_data as d
import leg_study as study
from residual_model import check
import spread_page

PAGE=ROOT/'reports'/'LegRisk.html'
FIELDS=('net','drawdown','worst_episode','tail_loss','sharpe','trades','fees','slippage',
        'price_pnl','funding','loss_exits','gross_mean_usd','halt','expectancy')


def details(r,events):
    check(digest(events)==r['trace'],'trace changed')
    episodes,assets=attribution(events,r)
    check(episodes==r['episodes'] and assets==r['assets'],'episode mismatch')
    marks=[[x['t'],round((x['equity']/10000-1)*100,6),round(-x['drawdown']*100,6)]
           for x in events if x['kind']=='mark']
    check(abs(marks[-1][1]-r['net']*100)<1e-6 and
          abs(min(x[2] for x in marks)+100*r['drawdown'])<1e-6,'chart disagrees with evidence')
    exits=[]
    for x in events:
        if x['kind']!='control' or x['reason']!='Position loss':
            continue
        t=x['t']
        held=[p for p in episodes if p['opened']<t<=p['closed']]
        legs={p['coin']:p for p in held}
        check(len(legs)==len(held) and len({p['closed'] for p in held})==1 and
              set(x['losses'])<=legs.keys() and all(p['reason'] in
              ('Risk exit','Terminal liquidation') and p['closed']<=x['exit_due'] for p in held),
              'position exit missing or ambiguous')
        exits.append(dict(t=t,closed=held[0]['closed'],until=x['blocked_until'],
                          legs=[dict(coin=p['coin'],side=p['side'],opened=p['opened'],
                                     trigger=x['losses'].get(p['coin']),net=p['net'])
                                for p in held]))
    check(len(exits)==r['loss_exits'],'wrong number of stops')
    return dict(**{k:r[k] for k in FIELDS},marks=marks,exits=exits)


def past():
    check(study.verify_development(),'comparator history changed')
    tab=json.loads(d.DEVELOPMENT.read_text())['result']['known']
    prior,original,earlier=study.prior,study.original,study.earlier
    sources={'Earlier DOGE group':(study.earlier_panel(earlier.read()[0],0),earlier.LOTS),
             'Later DOGE group':(original.aggregate(prior.read()),earlier.LOTS),
             'Later ATOM group':(original.aggregate(study.search.development()),d.LOTS)}
    output={}
    for label,(panel,lots) in sources.items():
        if label.startswith('Later'):
            panel={c:v[(prior.FIRST-60)*3:] for c,v in panel.items()}
        points=study.signals(panel)
        expected=tab[label]
        check(digest(panel)==expected['panel'] and digest(list(points.values()))==expected['signals'],
              'comparison inputs changed')
        output[label]={}
        for k in (d.CANDIDATE,d.SMALL,d.PLAIN):
            r,events=study.run_path(panel,points,lots,k)
            check(original.brief(r)==expected['paths'][k],'comparison changed')
            output[label][k]=details(r,events)
    return output


def build():
    _,meta=d.read()
    record=json.loads(d.REPORT.read_text())
    r=record['result']
    trace=load(d.EVENTS)
    check(record['id']==digest([record['time'],r]) and record['time']>=meta['frozen']
          and r['lock']==meta['lock'] and r['coverage']==digest(meta) and r['history']==meta['source']
          and digest(trace)==r['trace'] and not r['approved_for_trading'] and r['credited_paper_hours']==0,
          'invalid transfer evidence')
    checks=study.assess(r['paths'],r['stress'],r['omissions'],meta['coverage']['complete'])
    check(all(r[k]==v for k,v in checks.items()),'qualification changed')
    source={**r['paths'],**r['stress']}
    test={k:details(source[k],v) for k,v in trace['events'].items()}
    check(all(isclose(x['marks'][0][0],r['start'],abs_tol=0,rel_tol=0) and x['marks'][-1][0]==r['end']
              for x in test.values()),'missing dates')
    panels={'Earlier ATOM group':test,**past()}
    return dict(panels=panels,checks=checks,scenarios=[d.CANDIDATE,*r['stress'].keys()],
                references={k:[r['paths'][k]['net'],r['paths'][k]['sharpe'],
                               r['paths'][k]['drawdown'],v['lower']] for k,v in r['comparisons'].items()})


def run():
    data=build()
    css=spread_page.TEMPLATE.split('<style>')[1].split('</style>')[0]
    html=TEMPLATE.replace('/*CSS*/',css).replace('/*DATA*/null',canonical(data).replace('<','\\u003c'))
    write(PAGE,html.encode())
    print(PAGE.name,len(data['panels']),'verified comparisons')


TEMPLATE=r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>Atlas · Position losses</title>
<style>
/*CSS*/
select{font:inherit;font-weight:500;padding:8px 10px;border:1px solid #bdccd8;border-radius:7px;background:white;color:var(--ink)}
label{display:flex;align-items:center;gap:9px;color:var(--soft)}
#group .actions{gap:12px}#group{margin-top:23px}
#event select{width:100%;margin:11px 0}
#event .line{align-items:center;font-size:13px}
#event .line span:last-child{font-weight:550;text-align:right}
#event h3{margin-top:12px}
#event small{margin-top:5px}
#inspect{margin-top:10px}
#event .bad{padding-left:9px;border-left:3px solid var(--red);background:#fff4ef}
#plot{margin:16px 0 4px}
#equity .strip{justify-content:space-between}
#screen{display:grid;grid-template-columns:1fr 1fr;gap:22px;margin-top:18px}
#screen .line{font-size:13px}
@media(max-width:700px){#screen{grid-template-columns:1fr}#group .actions,label{width:100%;justify-content:space-between}select{max-width:100%}}
</style>
</head>
<body>
<header><div><b>Atlas</b><span>Portfolio research</span><strong>Offline replay · No orders</strong></div></header>
<main>
<div id="period">Weekly funding spread · 8-hour observations</div>
<h1>What happens after a $50 loss?</h1>
<p>When a position loses $50 or more at a candle close, exit the whole spread at the next open and wait a week. Compare this rule with the original position sizes and with half the original targets.</p>
<div class="banner" id="decision"></div>
<div class="pair" id="group"><div class="actions">
<label>Market sample <select id="panel" aria-label="Market sample"></select></label>
<label>Exit strategy <select id="scenario" aria-label="Exit strategy"></select></label>
</div><small id="dates"></small></div>
<section class="tiles" id="tiles" aria-label="Selected strategy"></section>
<div class="grid">
<section id="equity">
<div class="pair"><h2>Account history</h2><div class="actions"><button id="profit" aria-pressed="true">Return</button><button id="dd" aria-pressed="false">Drawdown</button></div></div>
<div class="legend" id="legend"></div>
<canvas class="chart" id="plot" role="img" aria-label="Performance of the three selected strategies across all portfolio marks"></canvas>
<div id="readout" class="strip"></div>
<input type="range" id="inspect" min="0" step="1" aria-label="Inspect a portfolio observation">
<small>Choose a time on the chart or move the slider. Orange marks show position stops. Values include fills at the selected timestamp.</small>
</section>
<section id="event"><h2>From trigger to exit</h2>
<select id="which" aria-label="Inspect a loss event"></select>
<div id="legs"></div>
</section>
</div>
<section><h2>Risk and return</h2><p id="context"></p>
<div id="scores" class="scroll" tabindex="0"></div>
<small>Tail loss averages the worst 5% of daily returns, rounding the number of days up. Exposure is average absolute notional at eight-hour opens. All accounts start with $10,000.</small>
<div id="cash" class="strip"></div>
</section>
<section><h2>Registered transfer test</h2>
<p>These checks always refer to the earlier ATOM group. The strategy had to meet all 16 requirements. Stress cases change one assumption at a time.</p>
<div id="screen"></div>
<div id="bench" class="scroll" tabindex="0"></div>
<small>The last column is the adjusted lower bound on the stop strategy’s daily excess return versus each reference. A positive value favors the stop strategy. The ten comparisons use 24,000 paired block resamples and a 5% family error allowance.</small>
</section>
<details><summary>Market groups, costs and limits</summary>
<p>ATOM group · ATOM, DYDX, AVAX, BNB, APE, OP, LTC and ARB. DOGE group · DOGE, INJ, SUI, kPEPE, CRV, LDO, LINK and STX. BTC is a liquidity filter. Each Sunday the spread buys the two lowest and sells the two highest seven-day funding totals among eligible contracts.</p>
<p>Each position targets 3% of equity before rounding. The smaller strategy targets 1.5%. Each fill costs 4.5 basis points plus 10 basis points of modeled slippage. The simulator values hourly funding at the enclosing candle close. The $50 trigger includes costs and realized reductions. Daily and peak loss limits continue to apply.</p>
<p>The earlier ATOM histories were fetched after the plan was fixed. The other three samples were previously examined. The time period and BTC observations overlap prior work, and these are surviving markets. The simulation has no historical depth or queue data. A stop cannot guarantee its exit price.</p>
</details></main>
<script>
const data=/*DATA*/null;
const $=id=>document.getElementById(id), options=(id,values)=>$(id).replaceChildren(...values.map(v=>new Option(v,v)));
const number=x=>Math.abs(x).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const sign=x=>x<0?'−':'', money=x=>x==null?'—':sign(x)+'$'+number(x), pct=x=>sign(x)+number(x*100)+'%';
const date=(t,h=false)=>new Date(t).toISOString().slice(0,h?16:10).replace('T',' ');
const colored=(n,f=money)=>'<b class="'+(n<0?'down':n>0?'up':'')+'">'+f(n)+'</b>';
const refs=['Half size','Original spread'],first='Earlier ATOM group',colors=['#00765d','#4b67bc','#86577c'];
const line=(a,v,c='')=>'<div class="line '+c+'"><span>'+a+'</span><span>'+v+'</span></div>';
const table=(titles,rows)=>'<table><thead><tr>'+titles.map(v=>'<th>'+v+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
let panel,choice,x,series,dates,field=1,selected=0;
function selectGroup(){
 panel=data.panels[$('panel').value];
 options('scenario',$('panel').value===first?data.scenarios:['Position stop']);
 $('scenario').disabled=$('panel').value!==first;
 change();
}
function change(){
 choice=$('scenario').value;x=panel[choice];
 const names=[choice,...refs];series=names.map(k=>panel[k].marks);
 dates=[...new Set(series[0].map(r=>r[0]))];
 $('dates').textContent=date(dates[0])+' to '+date(dates.at(-1))+' UTC';
 $('tiles').innerHTML=[['Net return',colored(x.net,pct),'After costs and funding'],['Peak drawdown',pct(x.drawdown),'All observed marks'],['Loss triggers',x.loss_exits,'Across the portfolio'],['Worst position',money(x.worst_episode),'From opening fill to flat']].map(([t,v,n])=>'<div><span>'+t+'</span><strong>'+v+'</strong><small>'+n+'</small></div>').join('');
 $('legend').innerHTML=names.map((n,i)=>'<span><i style="background:'+colors[i]+'"></i>'+n+'</span>').join('');
 $('context').textContent=($('panel').value===first?'New instrument dates. ':'Previously studied sample. ')+({'Position stop':'All three use the base execution assumptions.','Delayed exit':'Only the additional position exit waits eight extra hours.','Double costs':'The stop strategy pays twice the trading costs. Both references retain base costs.','Later entry':'The stop strategy rebalances at 16:00 UTC. Both references keep the 08:00 schedule.'})[choice];
 $('scores').innerHTML=table(['Strategy','Net','Sharpe','Drawdown','Tail loss','Exposure','Positions','Mean P&L','Worst P&L','Halt'],names.map(k=>{const v=panel[k];return [k,colored(v.net,pct),v.sharpe.toFixed(2),pct(v.drawdown),pct(v.tail_loss),money(v.gross_mean_usd),v.trades,money(v.expectancy),money(v.worst_episode),v.halt?'Yes':'No']}));
 $('cash').innerHTML='<b>'+choice+'</b> Price P&amp;L '+money(x.price_pnl)+' · Funding '+money(x.funding)+' · Fees '+money(-x.fees)+' · Slippage '+money(-x.slippage)+' · Net '+colored(x.net*10000);
 $('inspect').max=dates.length-1;
 options('which',x.exits.map((e,i)=>(i+1)+' · '+date(e.t,true)+' · '+e.legs.filter(l=>l.trigger!=null).map(l=>l.coin).join(' / ')));
 $('which').disabled=!x.exits.length;
 const loss=e=>Math.min(...e.legs.filter(l=>l.trigger!=null).map(l=>l.net));
 if(x.exits.length)$('which').selectedIndex=x.exits.map(loss).indexOf(Math.min(...x.exits.map(loss)));
 eventView();
}
function eventView(){
 const e=x.exits[$('which').selectedIndex];
 if(!e){$('legs').textContent='No position stops on this path.';inspect(dates.length-1);return}
 $('legs').innerHTML='<small>Trigger at '+date(e.t,true)+' UTC</small>'+
 e.legs.filter(l=>l.trigger!=null).map(l=>line(l.coin+' at signal',money(l.trigger),'bad')).join('')+
 '<h3>At exit · '+date(e.closed,true)+' UTC</h3>'+
 e.legs.map(l=>line(l.coin+' '+l.side+'<small>From '+date(l.opened)+'</small>',colored(l.net),l.trigger==null?'':'bad')).join('')+
 '<small>Each row includes the full position history. The close and the next opening fill can share a timestamp. Re-entry is blocked until '+date(e.until,true)+' UTC at the earliest.</small>';
 inspect(dates.indexOf(e.t));
}
function inspect(i){selected=Math.min(dates.length-1,Math.max(0,i));$('inspect').value=selected;draw()}
function draw(){
 const c=$('plot'),w=c.clientWidth,h=c.clientHeight,p=window.devicePixelRatio||1;
 c.width=w*p;c.height=h*p;const k=c.getContext('2d');k.scale(p,p);
 const nums=series.flatMap(a=>a.map(r=>r[field])),lo=Math.floor(Math.min(...nums,0)),hi=Math.max(Math.ceil(Math.max(...nums)),lo+1);
 const X=t=>51+(w-63)*(t-dates[0])/(dates.at(-1)-dates[0]),Y=v=>12+(hi-v)/(hi-lo)*(h-40);
 const stroke=(a,b,u,v,color,weight=1)=>{k.beginPath();k.moveTo(a,b);k.lineTo(u,v);k.strokeStyle=color;k.lineWidth=weight;k.stroke()};
 k.font='11px system-ui';k.fillStyle='#53677b';k.textAlign='right';
 for(let j=0;j<=4;j++){
  let val=lo+(hi-lo)*j/4;
  stroke(51,Y(val),w-12,Y(val),'#dfe7ec');
  k.fillText(Number(val.toFixed(2))+'%',45,Y(val)+3);
 }
 stroke(51,Y(0),w-12,Y(0),'#98a8ba');
 for(const e of x.exits)stroke(X(e.t),h-32,X(e.t),h-25,'#ac651d',2);
 const ticks=w<400?2:4;
 for(let j=0;j<=ticks;j++){
   let t=dates[Math.round((dates.length-1)*j/ticks)];
   k.textAlign=!j?'left':j===ticks?'right':'center';
   k.fillText(date(t).slice(0,7),X(t),h-6);
 }
 const t=dates[selected];
 stroke(X(t),8,X(t),h-28,'#899aad');
 const values=[];
 for(let i=2;i>=0;i--){
  k.beginPath();let v;
  for(const r of series[i]){k.lineTo(X(r[0]),Y(r[field]));if(r[0]===t)v=r[field]}
  k.strokeStyle=colors[i];k.lineWidth=i?1.45:2.2;k.stroke();
  k.beginPath();k.arc(X(t),Y(v),3.7,0,Math.PI*2);k.fillStyle=colors[i];k.fill();
  values[i]='<b style="color:'+colors[i]+'">'+[choice,...refs][i]+' '+pct(v/100)+'</b>';
 }
 $('readout').innerHTML='<span>'+date(t,true)+' UTC</span>'+values.join('');
 $('inspect').setAttribute('aria-valuetext',$('readout').innerText);
}
function checks(){
 const labels={risk:{coverage:'Complete sample',intervention:'At least one position stop',limits:'All four paths within limits',drawdown:'Lower drawdown than original',tail:'Smaller tail loss than original',net:'Return at least as high as original',smaller_drawdown:'Drawdown no worse than half size',smaller_net:'Return at least as high as half size'},
 strategy:{expectancy:'Positive net and mean P&L',count:'At least 20 closed positions',stress:'Profit in all three stresses',concentration:'Profit without the best position',omissions:'Profit in every market exclusion',periods:'Two profitable 13-week blocks',sharpe:'Higher Sharpe than all references',inference:'All adjusted lower bounds positive'}};
 $('screen').innerHTML=['risk','strategy'].map(k=>{const m=data.checks[k];return '<div><h3>'+(k==='risk'?'Risk':'Strategy')+' · '+Object.values(m).filter(Boolean).length+' of 8 passed</h3>'+Object.entries(labels[k]).map(([name,title])=>line(title,m[name]?'<b class="up">Pass</b>':'<b class="down">Fail</b>')).join('')+'</div>'}).join('');
 $('decision').textContent='Earlier ATOM group · '+(data.checks.passes_screen?'All checks passed. Further validation required.':'The proposed rule failed its registered test.')+' No change to the paper accounts.';
 $('bench').innerHTML=table(['Reference','Net','Sharpe','Drawdown','Lower bound · bp/day'],Object.entries(data.references).sort((a,b)=>b[1][1]-a[1][1]).map(([n,[r,s,dd,b]])=>[n,colored(r,pct),s.toFixed(2),pct(dd),colored(b*1e4,v=>v.toFixed(2))]));
}
options('panel',[first,'Earlier DOGE group','Later ATOM group','Later DOGE group']);
$('panel').onchange=selectGroup;$('scenario').onchange=change;$('which').onchange=eventView;
$('inspect').oninput=e=>inspect(+e.target.value);
$('plot').onclick=e=>inspect(Math.round((e.offsetX-51)/($('plot').clientWidth-63)*(dates.length-1)));
for(const name of ['profit','dd'])$(name).onclick=()=>{field=name==='profit'?1:2;
 $('profit').setAttribute('aria-pressed',field===1);$('dd').setAttribute('aria-pressed',field===2);draw()};
checks();selectGroup();window.addEventListener('resize',draw);
</script></body></html>'''


if __name__=='__main__':
    run()
