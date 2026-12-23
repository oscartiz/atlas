"""Build a stand-alone view of the rejected historical allocation study."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from itertools import product
import json
from math import isclose

from history import ROOT, DAY, canonical, digest, load, write
import mix_inputs as plan
import mix_quarantine as source
import mix_score as score
import mix_feedback as online
import policy_mix as mix
from residual_model import check


MODES = ('bounded','zero','opposite','reported')
DISPLAY = ('net','expectancy','sharpe','drawdown','trades','fees','slippage','funding','halt')


def slim(row):
    return {key:row[key] for key in DISPLAY}


def scenario(label,report,trace):
    """Recompute allocations and tie every endpoint back to the simulated ledgers."""
    rows=report['paths'][label]
    evidence=trace['scenarios'][label]
    chosen=evidence['decisions']
    tape=evidence['observed']
    anchor=report['feedback'][label]
    check(len(chosen)==78 and digest(chosen)==anchor['weekly'] and digest(tape)==anchor['history'],
          'decision evidence changed')
    online.check_attribution({plan.FIRST+7*i:x for i,x in enumerate(chosen)},tape)
    check(set(rows)==set(evidence['accounts'])==set(score.NAMES),'missing comparison')
    out={}
    for name in score.NAMES:
        r=rows[name]
        series=evidence['accounts'][name]['curve']
        check([x['t'] for x in series]==[plan.STUDY+i*DAY for i in range(547)] and
              series[0]['equity']==10000 and
              isclose(series[-1]['equity'],10000*(1+r['net']),abs_tol=1e-6,rel_tol=0) and
              isclose(r['ledger']['net_usd'],10000*r['net'],abs_tol=1e-6,rel_tol=0),
              'inconsistent equity')
        assets=evidence['accounts'][name]['assets']
        check(set(assets)<=set(plan.LOTS) and
              abs(sum(x['net'] for x in assets.values())-r['ledger']['net_usd'])<1e-6 and
              abs(r['price_pnl']+r['funding']-r['fees']-r['slippage']-r['ledger']['net_usd'])<1e-6,
              'market totals do not reconcile')
        out[name]=dict(**slim(r),values=[x['equity']-10000 for x in series[::7]],
                       price=r['price_pnl'],pnl={c:assets.get(c,{}).get('net',0.) for c in plan.LOTS})
    weekly=[]
    for i,d in enumerate(chosen):
        weights=d['policies'][mix.NAME]
        check(d['asof']==d['last_label']==plan.STUDY+i*7*DAY,'weekly cutoff changed')
        reference=trace['underlying'][i+mix.WEEKS]
        eligible=sorted(reference['inputs'])
        check(d['model']==reference['id'] and reference['asof']==d['asof'] and
              (bool(eligible) or not any(weights.values())),'different market screen')
        weekly.append(dict(t=d['asof'],id=d['id'],halted=d['halted'],scores=d['scores'],
            shares=d['allocation'],cash=d['cash'],target=weights,eligible=eligible,
            returns={n:tape[i+26]['equity'][n]/tape[i]['equity'][n]-1 for n in mix.EXPERTS}))
    return dict(rows=out,weekly=weekly)


def guard(result,trace,coverage):
    b=result['bounded']
    check(result['exceptions']==coverage['exceptions'] and len(result['exceptions'])==2 and
          result['source_record']==digest(coverage) and result['evidence']==digest(trace) and
          b['evidence']==digest(trace['bounded']) and trace['clean'] is result['clean'] is None,
          'source or decisions changed')
    check(result['original_qualified'] is False and result['approved_for_trading'] is False and
          result['paper_hours']==0 and b['approved_for_trading'] is b['passes_screen'] is False and
          b['checks']['complete'] is b['checks']['inference'] is False and
          not any(x is not None for x in b['bounds'].values()) and not b['sharpe_differences'],
          'research screen changed')
    check(b['paths']['Base'][mix.NAME]['trace']==digest(trace['bounded']['scenarios']['Base']['events']),
          'incorrect base ledger')
    grid=result['grid']
    hours=sorted([[x['reported']['coin'],x['t'],float(x['reported']['fundingRate'])]
                  for x in coverage['exceptions']],key=lambda x:x[1])
    check(grid['hours']==hours and [x[0] for x in hours]==['COMP','SNX'] and
          len(grid['paths'])==16 and
          {tuple(x['mode']) for x in grid['paths']}==set(product(MODES,repeat=2)),
          'funding sensitivities incomplete')
    for row in grid['paths']:
        a,bmode=row['mode']
        if a==bmode:
            ref=(b['paths']['Base'][mix.NAME] if a=='bounded'
                 else result['alternatives'][a]['Base']['summary'])
            check(all(row['summary'][k]==ref[k] or
                      (type(ref[k]) is float and abs(row['summary'][k]-ref[k])<1e-12)
                      for k in DISPLAY),'mixed funding paths differ')
        virtual=row['feedback']['virtual']
        student=row['feedback']['candidate']
        check(set(virtual)==set(mix.EXPERTS) and list(student)==[mix.NAME] and
              all(x['peak_error']<1e-6 for x in [*virtual.values(),*student.values()]),
              'unverified holdings')


def liquidity(raw,scenarios):
    """Count liquid markets even when the policy withholds every signal."""
    for i in range(78):
        end=6*(plan.FIRST+i*7)
        active=sorted(c for c,bars in raw.items()
                      if sum(b['v']*b['c'] for b in bars[end-42:end])/7>=2e6)
        alts=[c for c in active if c!='BTC']
        passed='BTC' in active and len(alts)>=4
        for sample in scenarios.values():
            d=sample['weekly'][i]
            check(d['eligible']==(alts if passed else []),'weekly liquidity filter disagrees')
            d.update(liquid=alts,btc='BTC' in active)


def snapshot():
    version=score.locked()
    previous=score.earlier(version)
    raw=source.read()
    coverage=json.loads(source.RECEIPT.read_text())
    check(plan.RESULT.is_file(),'missing report')
    result=json.loads(plan.RESULT.read_text())['payload']
    report=score.seal(plan.RESULT,result,max(previous['t'],coverage['frozen']))
    check(result['lock']==version['id'] and result['selection']==previous['id'],'unknown score version')
    trace=load(plan.EVENTS)
    guard(result,trace,coverage)
    b=result['bounded']
    scenarios={label:scenario(label,b,trace['bounded']) for label,_,_ in plan.SCENARIOS}
    liquidity(raw,scenarios)
    return dict(names=score.NAMES,experts=mix.EXPERTS,scenarios=scenarios,grid=result['grid'],
                groups={k:{n:slim(a) for n,a in x['paths']['Base'].items()}
                        for k,x in previous['payload']['groups'].items()},
                omissions={n:x['net'] for n,x in b['omissions'].items()},
                checks=b['checks'],id=report['id'])


def render():
    return HTML.replace('/*DATA*/null',canonical(snapshot()).replace('<',r'\u003c'))


HTML=r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Atlas · Learning the weights</title>

<style>
*{box-sizing:border-box}body{margin:0;background:#f5f6f2;color:#18332f;font:15px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums;--ink:#18332f;--quiet:#546861;--line:#dce3df;--red:#a34032;--green:#006957}
main{max-width:1140px;margin:auto;padding:0 30px}nav,header,.flex,.legend,.meta{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
nav{padding:22px 0;border-bottom:1px solid #c7d1cb}nav b{letter-spacing:2px}nav small,label,h3,.tag{font-weight:660;letter-spacing:1.4px;text-transform:uppercase;font-size:11px}.tag{background:#fae8dc;color:#8e381c;padding:5px 11px;border-radius:5px}
header{padding:32px 0 24px;align-items:flex-end}h1,h2,h3,p{margin:0}h1{font:normal clamp(32px,5vw,56px)/1.12 Georgia,serif;letter-spacing:-1.6px}h2{font-size:21px;letter-spacing:-.5px}h3,small,.quiet,p,.meta{color:var(--quiet)}
p{max-width:735px;margin-top:7px}p,small,.legend,.meta{font-size:13px}header p{font-size:15px;max-width:680px}
select,button{background:white;color:var(--ink);font:inherit;cursor:pointer;border:1px solid #b7c8c1;padding:8px 14px;border-radius:7px}select{display:block;font-size:14px;max-width:100%;margin-top:5px}button:hover,button[aria-pressed=true]{background:#e1eeeb}button:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #228080;outline-offset:3px}
.kpis{display:grid;grid-template-columns:1.25fr 1fr 1fr 1fr;background:#143b36;color:white;border-radius:13px;padding:23px 0;margin-bottom:18px}.kpis>div{padding:0 24px;border-right:1px solid #41625b}.kpis>div:last-child{border:0}.kpis strong{display:block;font-size:clamp(23px,3vw,34px);font-weight:530;letter-spacing:-1.1px}.kpis small,.kpis h3{color:#c1dcd3}.kpis h3{letter-spacing:1px}
section{background:white;border:1px solid var(--line);border-radius:13px;padding:24px;min-width:0;margin-bottom:18px}
.panels{display:grid;grid-template-columns:1.52fr 1fr;gap:18px}svg{width:100%;display:block;overflow:visible}.legend{justify-content:start;gap:6px 18px;margin:12px 0}.dot{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px}
.meta{margin-top:14px}input{width:100%;accent-color:#116c62;margin:12px 0 0;cursor:pointer}.stack{display:flex;gap:1px;height:90px;cursor:crosshair;margin:15px 0 6px}.bar{height:100%;flex:1;display:flex;flex-direction:column-reverse;min-width:0}.bar.on{outline:2px solid #152e2a;outline-offset:1px}.bar:hover{opacity:.7}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:14px}th,td{text-align:right;padding:9px 6px 9px 0;border-bottom:1px solid #e4ebe7}td:first-child,th:first-child{text-align:left;padding-left:5px}
th{font-weight:550;color:var(--quiet)}td{white-space:nowrap}td:first-child{white-space:normal}tr.sel{background:#e5f4f0;font-weight:630}.loss{color:var(--red)}.gain{color:var(--green)}
#targets{margin:8px 0;display:flex;flex-wrap:wrap;gap:5px}#targets span{font-size:12px;background:#f2f5f3;border-radius:4px;padding:4px 7px}hr{border:0;border-top:1px solid var(--line);margin:18px 0}
#grid td{padding:3px}#grid button{width:100%;padding:8px 5px;font-size:13px}#grid button[aria-pressed=true]{background:#184d44;color:white;border-color:#184d44}#impact{margin-top:14px}
#date{font-size:17px;font-weight:600}.readout{background:#f3f6f4;padding:11px 14px;border-radius:7px;font-size:13px;line-height:1.75;margin-top:12px}.readout b{font-weight:630}
#bench tbody tr{cursor:pointer}#bench button{border:none;padding:0;background:none;font-size:inherit;text-align:left}#bench tbody tr:hover{background:#f2f6f4}#bench button:hover{text-decoration:underline}
#flow{font-size:14px;line-height:1.7;margin-top:15px}footer{color:var(--quiet);font-size:12px;padding:7px 0 45px;overflow-wrap:anywhere}a{color:var(--green)}
@media(max-width:925px){.panels{grid-template-columns:1fr;gap:0}.kpis>div{padding:0 14px}main{padding:0 16px}.kpis h3{font-size:10px}.kpis small{font-size:12px}section{padding:18px}}
@media(max-width:680px){.kpis{grid-template-columns:1fr 1fr;gap:18px 0;padding:18px 0}.kpis>div:nth-child(2){border:none}#bench .minor{display:none}header{padding:20px 0;gap:16px}nav{padding:15px 0}label{width:100%}select{width:100%}#grid button{font-size:11px;padding:7px 1px}#grid td{padding:2px}table{font-size:12px}th,td{padding:8px 3px}#grid th{font-size:11px}.stack{gap:0}#compare{margin-top:4px}}
@media(max-width:410px){main{padding:0 9px}section{padding:14px 11px}.kpis>div{padding:0 10px}nav small{display:none}.kpis h3{font-size:9px;letter-spacing:.7px}.kpis small{font-size:11px}.tag{font-size:10px}.legend{font-size:11px;gap:6px 10px}#grid button{font-size:10px}#bench,#grid{font-size:11px}#grid th{font-size:10px}.meta{font-size:12px}h2{font-size:19px}}
</style></head>
<body><main>
<nav><div><b>△ ATLAS</b> &nbsp; <small>Research &nbsp; / &nbsp; 08 markets + BTC</small></div><span class="tag">Rejected · Research only</span></nav>
<header><div><h1>Learning the weights</h1><p>Can a weekly choice among four strategies improve on equal weights? Two funding records failed validation. All returns below are simulations, with both disputed rates set to −0.50% unless varied in the funding table.</p></div>
<label>Execution assumptions<select id="scenario"><option>Base</option><option>Double costs</option><option>Late rebalance</option></select></label></header>
<div class="kpis" id="kpi" aria-live="polite"></div>
<div class="panels"><section><div class="flex"><h2>Net profit on $10,000</h2><select id="compare" aria-label="Comparison strategy"></select></div>
<div class="legend" id="legend"></div><svg role="img" aria-label="Cumulative profit at successive weekly closes" id="chart"></svg>
<div class="meta"><span>22 Jun 2025</span><span>78 weeks · UTC</span><span>20 Dec 2026</span></div>
<hr><h3>Weekly allocation</h3><div id="stack" class="stack" aria-hidden="true"></div>
<input id="week" aria-label="Week of the decision" type="range" min="0" max="77" value="3">
<div class="meta"><span>Week 1</span><b id="selected"></b><span>Week 78</span></div>
<p>Move the slider to inspect any Sunday. The line marks the week’s start. Gray shows the reserve. Colored shares can be idle when too few contracts qualify.</p><p id="activity"></p></section>
<section><div class="flex"><h3>00:00 UTC cutoff</h3><span id="date"></span></div>
<div id="weights"></div>
<p>Prior return covers 26 weeks. The score uses weekly returns and their volatility. Cash gets a score of one.</p>
<hr><div class="flex"><h3>Net targets</h3><b id="gross"></b></div><div id="targets"></div><small id="market"></small>
<p id="explain"></p><div id="outcome" class="readout"></div></section></div>
<section><div class="flex"><h2>Same dates, eleven benchmarks</h2><small id="clock"></small></div>
<p>Choose a row to compare it in the chart. Net returns include fees, funding and slippage. A stop leaves the account in cash. Drawdown uses simulated marks.</p>
<table id="bench"><thead><tr><th>Strategy</th><th>Net</th><th>Sharpe</th><th>Drawdown</th><th class="minor">Positions</th><th class="minor">Fees</th><th class="minor">Slippage</th><th class="minor">Funding</th></tr></thead><tbody></tbody></table>
<p id="flow"></p><p id="omissions"></p><hr>
<div class="flex"><h2>Where the difference came from</h2><small>Change in simulated net profit</small></div>
<p>The first step keeps equal weights and adds the weekly reserve. The second step redistributes the remaining budget using the scores. Each portfolio trades independently.</p>
<div id="bridge"></div><p id="drivers"></p></section>
<div class="panels">
<section><div class="flex"><h2>Two disputed funding hours</h2><span class="tag">Base costs only</span></div>
<p>Each cell shows net dollars after retraining. Rows change COMP on 1 April 2025 at 08:00 UTC. Columns change SNX on 10 October 2025 at 22:00 UTC. Select a cell to trace direct payments.</p>
<table id="grid" aria-label="Profit by simulated funding rates"></table><div id="impact" class="readout"></div>
<p>The API reported −0.85144476% for COMP and −0.68863039% for SNX. Both exceed the documented cap in magnitude. Actual settlement remains unverified.</p></section>
<section><h2>Previously studied markets</h2><p>Base execution on the same dates. Each sample contains eight different contracts plus BTC. Both samples were used in earlier research.</p>
<div id="known"></div><hr><h3>Validation status</h3><p id="reason"></p></section></div>
<footer>Atlas &nbsp; / &nbsp; Offline historical replay · No orders or paper time · <a href="../docs/MIX.md">Method and sources</a><br>Result record &nbsp; <span id="hash"></span></footer>
</main><script>
"use strict";
const data=/*DATA*/null;

const el=id=>document.getElementById(id), each=(items,fn)=>items.map(fn).join(''),
  names=data.names, model=names[0], modes=['bounded','zero','opposite','reported'],
  labels=['−0.50%','0%','+0.50%','API'], colors=['#106c63','#d58939','#4268ae','#8a639c','#dce4e1'];
const pct=(x,n=2)=>(x*100).toFixed(n)+'%',money=(x,n=2)=>x.toLocaleString('en-US',{style:'currency',currency:'USD',minimumFractionDigits:n,maximumFractionDigits:n}),
  color=x=>x<0?'loss':x>0?'gain':'', dot=i=>'<i class="dot" style="background:'+colors[i]+'"></i>',
  tr=items=>'<tr>'+each(items,x=>'<td>'+x+'</td>')+'</tr>',
  table=(headers,rows)=>'<table><thead><tr>'+each(headers,x=>'<th>'+x+'</th>')+'</tr></thead><tbody>'+rows+'</tbody></table>';
const sample=()=>data.scenarios[el('scenario').value],week=()=>Number(el('week').value);
function curve(){
  const rows=sample().rows, other=el('compare').value, svg=el('chart'), w=svg.getBoundingClientRect().width, h=210;
  const a=rows[model].values,b=rows[other].values,lo=Math.min(...a,...b,0),hi=Math.max(...a,...b,0);
  const step=[1,2,5,10,20,25,50,100,200,250,500,1000,2000,5000].find(n=>(hi-lo)/n<=4)||10000;
  const start=Math.floor(lo/step)*step,end=Math.ceil(hi/step)*step||step,
    X=i=>54+(w-60)*i/78,Y=y=>12+(end-y)*(h-24)/(end-start||1);
  svg.setAttribute('viewBox','0 0 '+w+' '+h);
  let grid='';
  for(let y=start;y<=end;y+=step){
     grid+='<path d="M52 '+Y(y)+'H'+w+'" stroke="'+(y===0?'#acbbb8':'#e7edeb')+'"/><text x="45" y="'+(4+Y(y))+'" text-anchor="end" fill="#536662" font-size="11">'+money(y,0)+'</text>';
  }
  function path(line,c){return '<polyline points="'+each(line,(v,i)=>X(i)+','+Y(v)+' ')+'" stroke="'+c+'" stroke-linejoin="round" stroke-width="2.4" fill="none"/>'}
  const x=X(week());
  svg.innerHTML=grid+path(b,colors[1])+path(a,colors[0])+'<path d="M'+x+' 4V'+h+'" stroke="#3d5953" stroke-dasharray="3 4"/>'+
    '<circle r="4.5" fill="'+colors[0]+'" cx="'+x+'" cy="'+Y(a[week()])+'" stroke="white"/>';
  el('legend').innerHTML=each([model,other],(n,i)=>'<span>'+dot(i)+n+' &nbsp; <b>'+money(rows[n].net*1e4)+'</b></span>');
}
function details(){
  const j=week(),s=sample(),d=s.weekly[j],eq=s.rows[model].values;
  el('date').textContent=new Date(d.t).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'});
  el('selected').textContent='Week '+(j+1)+' / 78';
  el('week').setAttribute('aria-valuetext','Week '+(j+1)+', '+el('date').textContent);
  [...el('stack').children].forEach((b,i)=>b.classList.toggle('on',i===j));
  el('weights').innerHTML=table(['Strategy','Prior return','Score','Share'],
    each(data.experts,(n,i)=>tr([dot(i)+n,pct(d.returns[n]),d.scores[n].toFixed(2),pct(d.shares[n],1)]))+
    tr([dot(4)+'Cash reserve','—','1.00',pct(d.cash,1)]));
  const targets=Object.entries(d.target).filter(([n,x])=>Math.abs(x)>1e-10).sort((a,b)=>Math.abs(b[1])-Math.abs(a[1]));
  const gross=targets.reduce((v,[n,x])=>v+Math.abs(x),0);
  el('gross').textContent=pct(gross)+' gross';
  el('market').textContent='Above the $2m daily volume floor · '+[...(d.btc?['BTC']:[]),...d.liquid].join(', ');
  el('targets').innerHTML=each(targets,([n,x])=>'<span class="'+color(x)+'">'+n+' '+(x>0?'+':'')+pct(x)+'</span>')||'<span>No target exposure</span>';
  el('explain').textContent=(!d.eligible.length?'The volume filter requires BTC and at least four alternatives. Too few qualified this week.':d.cash===1?'The volume filter passed, but no strategy earned a positive score.':'The reserve leaves up to '+pct(.12*(1-d.cash))+' of equity for targets. Inactive signals and opposing trades can reduce this further. Targets precede order limits and lot rounding.')+
    (d.halted.length?' Stopped strategies have zero targets. '+d.halted.join(', ')+'.':'');
  el('outcome').innerHTML='Following week &nbsp; <b>'+money(eq[j+1]-eq[j])+'</b> · '+money(10000+eq[j+1])+' equity<br><small>Decision &nbsp; '+d.id+'</small>';
  curve();
}
function refresh(){
  const scenario=el('scenario').value,s=sample(),rows=s.rows,r=rows[model],fixed=rows['Fixed quarters'];
  const passed=s.weekly.filter(d=>d.eligible.length);
  const lastDate=new Date(passed.at(-1).t).toLocaleDateString('en-GB',{day:'numeric',month:'long',year:'numeric',timeZone:'UTC'});
  el('activity').textContent='The volume filter passed in '+passed.length+' of 78 weeks. The model targeted positions in '+s.weekly.filter(d=>Object.values(d.target).some(x=>x!==0)).length+'. No week passed the filter after '+lastDate+'.';
  el('kpi').innerHTML=each([['Adaptive mix',pct(r.net),money(r.net*1e4)+' net'],['Fixed quarters',pct(fixed.net),money(fixed.net*1e4)+' net'],['Daily Sharpe',r.sharpe.toFixed(2),'Annualized · 365 days'],['Peak drawdown',pct(r.drawdown),r.trades+' closed positions']],([title,value,note])=>'<div><h3>'+title+'</h3><strong>'+value+'</strong><small>'+note+'</small></div>');
  el('stack').innerHTML=each(s.weekly,(d,i)=>'<div class="bar" data-i="'+i+'" title="Week '+(i+1)+'">'+each([...data.experts.map(n=>d.shares[n]),d.cash],(x,k)=>'<i style="height:'+pct(x,6)+';background:'+colors[k]+'"></i>')+'</div>');
  el('clock').textContent=({'Base':'04:00 UTC · 14.5 bp per side','Double costs':'04:00 UTC · 29 bp per side','Late rebalance':'08:00 UTC · 14.5 bp per side'})[scenario];
  el('bench').tBodies[0].innerHTML=each([model,...names.slice(1).sort((a,b)=>rows[b].sharpe-rows[a].sharpe)],n=>{
    const v=rows[n];
    const label=n===model?n:'<button>'+n+(v.halt?' · stop':'')+'</button>';
    return '<tr data-name="'+n+'" class="'+(n===model?'sel':'')+'"><td>'+label+'</td><td class="'+color(v.net)+'">'+pct(v.net)+'</td><td>'+v.sharpe.toFixed(2)+'</td><td>'+pct(v.drawdown)+'</td>'+each([v.trades,money(v.fees),money(v.slippage),money(v.funding)],x=>'<td class="minor">'+x+'</td>')+'</tr>';
  });
  el('flow').textContent='Adaptive mix averaged '+(r.expectancy==null?'no closed positions':money(r.expectancy)+' per closed position')+'. Fees cost '+money(r.fees)+', slippage cost '+money(r.slippage)+' and net funding was '+money(r.funding)+'.';
  const matched=rows['Same cash, equal weights'];
  const delta=(n,x,y)=>tr([n,money(x.price-y.price),money(x.funding-y.funding),money((y.fees+y.slippage)-(x.fees+x.slippage)),money((x.net-y.net)*1e4)]);
  el('bridge').innerHTML=table(['Change','Price','Funding','Cost saved','Net'],delta('Add reserve',matched,fixed)+delta('Use scores',r,matched)+delta('Both',r,fixed));
  const gap=Object.keys(r.pnl).map(n=>[n,r.pnl[n]-matched.pnl[n]]).sort((a,b)=>b[1]-a[1]);
  el('drivers').textContent='With the same reserve, the largest gain from scoring was '+gap[0][0]+' ('+money(gap[0][1])+') and the largest drag was '+gap.at(-1)[0]+' ('+money(gap.at(-1)[1])+'). Changing allocations also changes how positions offset each other.';
  const omission=Object.values(data.omissions);
  el('omissions').textContent=scenario==='Base'?'Leaving out one new market at a time produced returns from '+pct(Math.min(...omission))+' to '+pct(Math.max(...omission))+'. Each run learned its own weights.':'The four virtual accounts and their allocations were recomputed for this execution schedule.';
  details();
}
function inspect(a,b){
  const row=data.grid.paths.find(v=>v.mode[0]===modes[a]&&v.mode[1]===modes[b]);
  document.querySelectorAll('#grid button').forEach(x=>x.setAttribute('aria-pressed',x.dataset.cell===String(a)+b));
  const f=row.feedback;
  const accounts={...f.candidate,...f.virtual};
  el('impact').innerHTML='<b>Adaptive mix &nbsp; '+money(row.summary.net*1e4)+'</b> · Sharpe '+row.summary.sharpe.toFixed(3)+'<br>'+
   each(data.grid.hours,([c,t,r],i)=>{
     const list=Object.entries(accounts).flatMap(([k,s])=>s.exceptions.filter(x=>x.coin===c).map(x=>k+' '+money(x.usd)));
     return '<b>'+c+'</b> '+(row.mode[i]==='reported'?pct(r,6):labels[[a,b][i]])+' &nbsp; '+(list.join(' · ')||'No position held')+'<br>';
   })+'<small>Each strategy above holds a separate simulated account. The COMP hour precedes the adaptive account. Funding targets changed at '+f.shifted_ranks.length+' weekly cutoffs relative to the capped case.</small>';
}
function init(){
  el('compare').innerHTML=each(names.slice(1),x=>'<option>'+x+'</option>');
  el('compare').value='Fixed quarters';
  el('scenario').onchange=refresh;
  el('week').oninput=details;
  el('compare').onchange=curve;
  el('stack').onclick=e=>{const b=e.target.closest('.bar');if(b){el('week').value=b.dataset.i;details()}};
  el('bench').tBodies[0].onclick=e=>{const n=e.target.closest('tr')?.dataset.name;if(n&&n!==model){el('compare').value=n;curve();el('compare').scrollIntoView({block:'center'})}};
  el('known').innerHTML=table(['Strategy','ATOM group','DOGE group'],each([model,'Fixed quarters','Same cash, equal weights'],n=>tr([n,...['ATOM group','DOGE group'].map(g=>pct(data.groups[g][n].net))])));
  el('reason').textContent='The first conflict invalidated the 78-week comparison. The second also affected the shorter study’s training period. Statistical inference was withheld. No strategy was promoted.';
  el('hash').textContent=data.id;
  el('grid').innerHTML='<thead><tr><th>COMP ↓<br>SNX →</th>'+each(labels,x=>'<th>'+x+'</th>')+'</tr></thead><tbody>'+
     each(labels,(x,i)=>'<tr><th>'+x+'</th>'+each(labels,(y,j)=>{const r=data.grid.paths.find(z=>z.mode.join()===modes[i]+','+modes[j]);return '<td><button data-cell="'+i+j+'" aria-label="COMP '+x+', SNX '+y+', net '+money(r.summary.net*1e4)+'">'+money(r.summary.net*1e4)+'</button></td>'})+'</tr>')+'</tbody>';
  el('grid').onclick=e=>{if(e.target.dataset.cell)inspect(...[...e.target.dataset.cell].map(Number))};
  inspect(0,0);refresh();
  window.addEventListener('resize',curve);
}
init();
</script></body></html>"""


if __name__=='__main__':
    view=ROOT/'reports'/'Mix.html'
    content=render().encode()
    if view.exists():
        check(content==view.read_bytes(),'offline comparison changed')
        print('Verified 3 scenarios, 234 decisions and 16 funding cases')
    else:
        write(view,content)
        print('Created',view.name)

