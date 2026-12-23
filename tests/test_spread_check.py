"""Eight-hour execution audit on invented prices, funding and forecast weights."""
from copy import deepcopy
from unittest import TestCase

from history import DAY,HOUR
from spread_check import verify
from spread_engine import NAME,simulate

START=1699747200000
LOTS={'BTC':5,'A':2,'B':1,'C':1,'D':2}
TARGET={'A':.03,'B':.03,'C':-.03,'D':-.03}


def bars(days=2):
    return {c:[dict(t=START+i*8*HOUR,o=100.,h=100.,l=100.,c=100.,v=1e5,
                    rates=[0.]*8) for i in range(days*3)] for c in LOTS}


def run(data,*,first=0,delay=0,stress=1,weights=TARGET):
    signals={d:dict(asof=START+d*DAY,last_label=START+d*DAY,id=str(d),
                    policies={NAME:dict(weights)}) for d in range(first,len(data['BTC'])//3,7)}
    summary,trace=simulate(data,signals,NAME,LOTS,first,stress,delay)
    return data,signals,summary,deepcopy(trace),LOTS,first


class SpreadAudit(TestCase):
    def test_both_slots_include_every_hour_through_terminal_close(self):
        data=bars(3)
        for series in data.values():
            for row in series[:3]:
                row['rates']=[]
        data['A'][-1]['rates'][-1]=.0001
        for delay in (0,1):
            args=run(data,first=1,delay=delay,stress=2)
            before=deepcopy(args)
            self.assertEqual(verify(*args,delay=delay),dict(
                days=2,bars=6,marks=20,fills=8,settlements=4*(40-8*delay),signals=1,
                vetoes=0,controls=0,traded_bars=8,unsupported=0))
            self.assertEqual(before,args)
            args[0]['A'][-1]['rates'][-1]=0.
            with self.assertRaisesRegex(ValueError,'Funding source'):
                verify(*args,delay=delay)
            args[0]['A'][-1]['rates'][-1]=.0001

    def test_rejects_changed_source_and_trace(self):
        args=run(bars())
        verify(*args)
        for kind,changes in [('signal',dict(veto=True,id='wrong',weights={},t=START+4*HOUR)),
                             ('fill',dict(px=101.,ref=99.,qty=3.,t=START+16*HOUR)),
                             ('funding',dict(rate=.0001,proxy=90.,qty=1.,usd=.1))]:
            for key,value in changes.items():
                copy=deepcopy(args)
                next(e for e in copy[3] if e['kind']==kind)[key]=value
                with self.subTest(kind=kind,key=key),self.assertRaises(ValueError):
                    verify(*copy)
        # The closing price first appears as the proxy for the hourly settlements.
        for field,error in (('o','Expected mark'),('c','Funding source')):
            copy=deepcopy(args)
            copy[0]['A'][1].update({field:99.,'l':99.})
            with self.assertRaisesRegex(ValueError,error):
                verify(*copy)
        trace=args[3]
        del trace[next(i for i,x in enumerate(trace) if x['kind']=='funding' and x['t']==START+13*HOUR)]
        with self.assertRaises(ValueError):
            verify(*args)

    def test_abstention_still_requires_complete_inputs_and_forecast(self):
        args=run(bars(),weights={})
        self.assertEqual(verify(*args)['settlements'],0)
        for changes in (dict(rates=[0.]*4),dict(rates=[None]*8),dict(t=START+HOUR),
                        dict(v=-1.),dict(c=float('nan'))):
            copy=deepcopy(args)
            copy[0]['C'][0].update(changes)
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                verify(*copy)
        args[1].clear()
        with self.assertRaisesRegex(ValueError,'schedule'):
            verify(*args)

    def test_budget_and_information_cutoff_apply_to_all_signals(self):
        args=run(bars())
        args[1][0]['policies'][NAME]['A']+=.001
        next(e for e in args[3] if e['kind']=='signal')['weights']['A']+=.001
        with self.assertRaisesRegex(ValueError,'policy weights'):
            verify(*args)
        args=run(bars(),delay=1)
        args[1][0]['last_label']+=HOUR
        with self.assertRaisesRegex(ValueError,'cutoff'):
            verify(*args,delay=1)

    def test_midnight_risk_exit_precedes_next_weekly_order(self):
        data=bars(9)
        for c in ('A','B'):
            data[c][20].update(l=50.,c=50.)
            for row in data[c][21:]:
                row.update(o=50.,h=50.,l=50.,c=50.)
        args=run(data)
        self.assertEqual(verify(*args)['vetoes'],1)
        last=next(e for e in args[3] if e['kind']=='signal' and e['veto'])
        self.assertEqual(last['t'],START+7*DAY+8*HOUR)
        last['veto']=False
        with self.assertRaisesRegex(ValueError,'risk veto'):
            verify(*args)

    def test_terminal_volume_and_reported_risk_are_recomputed(self):
        data=bars()
        data['C'][-1].update(v=0.,h=150.)
        args=run(data)
        self.assertEqual(verify(*args)['unsupported'],1)
        for key in ('range_drawdown','range_gross','max_gross','turnover','net','sharpe'):
            copy=deepcopy(args)
            copy[2][key]+=.001
            with self.subTest(key=key),self.assertRaises(ValueError):
                verify(*copy)
        args[0]['C'][-1]['v']=1e5
        with self.assertRaisesRegex(ValueError,'Volume'):
            verify(*args)
