"""Source and clock checks on invented candles and disposable portfolio traces."""
from copy import deepcopy
import json
from unittest import TestCase

import basket_data as b
import basket_model as model
import basket_sim as sim
import residual_engine
from residual_check import verify
from tests.test_basket_study import A,B,C,D,FRACTIONS,bars,point


def run(data,signals=None,*,lag=False):
    days=len(data[A])//6
    if signals is None:
        signals={d:point(d,dict(FRACTIONS)) for d in range(0,days,7)}
    s,trace=sim.simulate(data,signals,model.NAME,0,days,delay_gap_exit=lag)
    # A persisted trace cannot share nested weights with the model forecast.
    return data,signals,s,deepcopy(trace),b.PRECISION,0


class SourceAudit(TestCase):
    def test_complete_schedule_including_last_hour_and_terminal_costs(self):
        data=bars(1)
        data[A][-1].update(c=102.,h=102.,rates=[0.,0.,0.,.0002])
        args=run(data)
        before=deepcopy(args)
        audit=verify(*args)
        self.assertEqual(json.loads(json.dumps(audit)),dict(
            days=1,bars=6,marks=20,fills=8,settlements=80,signals=1,
            vetoes=0,controls=0,traded_bars=8,unsupported=0))
        self.assertEqual(before,args)
        data[A][-1]['rates'][-1]=.0001
        with self.assertRaisesRegex(ValueError,'Funding source'):
            verify(*args)

    def test_zero_inventory_and_market_gaps(self):
        args=run(bars(2),{0:point(0,{})})
        self.assertEqual(verify(*args)['marks'],24)
        self.assertEqual(verify(*args)['settlements'],0)
        for changes in (dict(t=0),dict(v=-1),dict(h=99),dict(c=float('nan')),
                        dict(rates=[0.]*3),dict(rates=[None]*4)):
            copy=deepcopy(args)
            copy[0][D][5].update(changes)
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                verify(*copy)

    def test_boundary_prices_are_ordered_even_at_the_same_timestamp(self):
        data=bars(2)
        data[A][2].update(o=101.,h=101.)
        args=run(data)
        verify(*args)
        trace=args[3]
        indices=[i for i,x in enumerate(trace) if x['kind']=='mark' and x['t']==b.START+2*b.BAR]
        close,opening=indices
        trace[close],trace[opening]=trace[opening],trace[close]
        with self.assertRaisesRegex(ValueError,'Expected mark'):
            verify(*args)

    def test_terminal_exit_and_mark_required_after_each_fill(self):
        args=run(bars(1))
        final=args[3][-1]
        self.assertEqual(final['kind'],'mark')
        for which in ('opening mark','fill mark','terminal','extra'):
            copy=deepcopy(args)
            trace=copy[3]
            if which=='opening mark':
                del trace[0]
            elif which=='fill mark':
                del trace[next(i+1 for i,x in enumerate(trace) if x['kind']=='fill')]
            elif which=='terminal':
                del trace[-2:]
            else:
                trace.append(final)
            with self.subTest(which=which),self.assertRaises(ValueError):
                verify(*copy)

    def test_changing_execution_funding_or_signal_fields_fails(self):
        args=run(bars(1))
        for kind,changes in [('signal',dict(id='bad',t=b.START,name='other',weights={},veto=True)),
                             ('mark',dict(gross=1,equity=9000,drawdown=.1)),
                             ('fill',dict(qty=7.45,ref=99.,px=98.,reason='Risk exit',coin='bogus')),
                             ('funding',dict(rate=.0002,proxy=99.,usd=1.,t=b.START,qty=5.))]:
            for field,change in changes.items():
                copy=deepcopy(args)
                next(e for e in copy[3] if e['kind']==kind)[field]=change
                with self.subTest(kind=kind,field=field),self.assertRaises(ValueError):
                    verify(*copy)

    def test_weights_are_bound_to_quantized_targets_and_reversals(self):
        args=run(bars(9),{0:point(0,dict(FRACTIONS)),7:point(7,{c:-w for c,w in FRACTIONS.items()})})
        self.assertEqual(verify(*args)['fills'],16)
        for weights in ({A:.05,B:.075,C:-.075,D:-.075},{A:.16,B:.16}):
            copy=deepcopy(args)
            copy[1][7]['policies'][model.NAME]=weights
            [e for e in copy[3] if e['kind']=='signal'][-1]['weights']=weights
            with self.subTest(weights=weights),self.assertRaises(ValueError):
                verify(*copy)
        args[1][7]['last_label']=args[1][7]['asof']+b.HOUR
        with self.assertRaisesRegex(ValueError,'cutoff'):
            verify(*args)

    def test_intrabar_range_volume_and_close_to_close_returns(self):
        data=bars(2)
        data[A][1].update(v=0.,l=2.)
        data[B][1]['v']=80.
        args=run(data)
        self.assertEqual(verify(*args)['unsupported'],1)
        self.assertEqual(args[2]['volume']['above_one_percent'],2)
        for key in ('range_drawdown','range_gross','max_gross','turnover','net','sharpe'):
            copy=deepcopy(args)
            copy[2][key]+=.001
            with self.subTest(field=key),self.assertRaises(ValueError):
                verify(*copy)
        for field in ('equity','t'):
            copy=deepcopy(args)
            copy[2]['curve'][1][field]+=1
            with self.subTest(field=field),self.assertRaises(ValueError):
                verify(*copy)
        copy=deepcopy(args)
        copy[2]['daily'][0]+=.001
        with self.assertRaisesRegex(ValueError,'daily return'):
            verify(*copy)
        data[A][1]['v']=100000.
        with self.assertRaisesRegex(ValueError,'Volume'):
            verify(*args)

    def test_midnight_stop_and_persistent_veto(self):
        for px in (82.,35.):
            data=bars(15)
            for c in (A,B):
                data[c][41].update(c=px,l=px)
                for row in data[c][42:]:
                    row.update(o=px,h=px,l=px,c=px)
            args=run(data)
            self.assertEqual(verify(*args)['vetoes'],1 if px==82. else 2)
            veto=next(e for e in args[3] if e['kind']=='signal' and e['veto'])
            veto['veto']=False
            with self.assertRaisesRegex(ValueError,'risk veto'):
                verify(*args)

    def test_gap_exit_and_capped_reductions_require_next_bar(self):
        data=bars(2)
        for row in data[A][2:]:
            row.update(o=350.,h=350.,l=350.,c=350.)
        for lag in (True,False):
            args=run(data,lag=lag)
            verify(*args)
            self.assertEqual(args[2]['forced'],2)
            trace=args[3]
            cap=next(i for i,x in enumerate(trace) if x.get('reason')=='Capped reduction outstanding')
            self.assertEqual(trace[cap]['t'],b.START+(2+int(lag))*b.BAR)
            del trace[cap]
            with self.subTest(lag=lag),self.assertRaises(ValueError):
                verify(*args)

    def test_new_instruments_warmup_and_delayed_execution(self):
        original=bars(4)
        data={'BTC':original[A],'X':original[B]}
        for series in data.values():
            for bar in series[:6]:
                bar['rates']=[]
        precision={'X':1,'BTC':5}
        forecasts={1:point(1,{'BTC':.12,'X':-.12})}
        for lag in (0,1):
            s,trace=residual_engine.simulate(data,forecasts,model.NAME,precision,1,stress=2,delay=lag)
            args=(data,forecasts,s,trace,precision,1)
            audit=verify(*args,delay=lag)
            self.assertEqual(audit['settlements'],2*(72-4*(lag+1)))
            s['delay']=1-lag
            with self.subTest(lag=lag),self.assertRaises(ValueError):
                verify(*args,delay=1-lag)
