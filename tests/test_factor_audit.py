"""Offline attribution against a known two-week account with actual funding at midnight."""
from copy import deepcopy
from unittest import TestCase

import factor_audit as a
import factor_score as f
import factor_model as m
from history import DAY
from tests.test_breadth import bars


class Attribution(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=data=bars(days=84,bears=5,names='ABCDE')
        for r in data['E'][70*6:]:
            r['v']=0.
        for c,rows in data.items():
            for r in rows:
                r.update(o=r['c']-.01,h=r['c']+.03,l=r['c']-.02,rates=[.0001 if c=='BTC' else -.0003]*4)
        decisions,_=f.calendar(data)
        lots=dict.fromkeys(data,4)
        cls.row,cls.events=f.replay(data,decisions,lots,m.NAME)
        cls.control,_=f.replay(data,decisions,lots,m.MATCH)

    def test_different_sizing_and_terminal_costs(self):
        report=a.split(self.events,self.row,self.control)
        w1,w2=report['weeks']
        s=report['totals']
        self.assertEqual(w2['t']-w1['t'],7*DAY)
        self.assertAlmostEqual(s['difference'],10000*(self.row['net']-self.control['net']))
        self.assertAlmostEqual(s['btc']['net'],self.row['assets']['BTC']['net'])
        self.assertAlmostEqual(s['difference'],s['interaction']+s['btc']['net'])
        self.assertGreater(abs(s['interaction']),.01)
        for k in ('short','btc'):
            self.assertLess(w1[k]['funding'],0)
            self.assertLess(w2[k]['fees'],0)
            self.assertLess(w2[k]['slippage'],0)
        self.assertAlmostEqual(w1['total']['net'],self.row['curve'][7]['equity']-10000)
        self.assertAlmostEqual(w2['total']['net'],self.row['curve'][-1]['equity']-self.row['curve'][7]['equity'])

    def test_proxy_changes_hold_execution_fixed(self):
        event=next(x for x in self.events if x['kind']=='funding' and x['coin']=='BTC')
        report=a.funding_check(self.data,self.events,dict(conflicts=[dict(coin='BTC',hour=event['t'])]))
        self.assertAlmostEqual(report['close'],self.row['funding'])
        self.assertLess(report['minimum'],report['close'])
        self.assertLess(report['close'],report['open'])
        self.assertLess(report['open'],report['maximum'])
        self.assertEqual(len(report['conflicts_held']),1)
        self.assertEqual(report['conflicts_held'][0]['quantity'],event['qty'])
        with self.assertRaises(ValueError):
            a.funding_check(self.data,[dict(event,proxy=event['proxy']+1)],dict(conflicts=[]))

    def test_midnight_marks_and_tampered_balance_are_rejected(self):
        row=deepcopy(self.row)
        row['curve'][7]['equity']+=.005
        with self.assertRaises(ValueError):
            a.split(self.events,row,self.control)
        missing=self.row['curve'][10]['t']
        with self.assertRaises(ValueError):
            a.split([e for e in self.events if e['kind']!='mark' or e['t']!=missing],self.row,self.control)
        with self.assertRaises(ValueError):
            a.split(self.events[:-5],self.row,self.control)

    def test_late_edit_to_control_dates_or_funding_is_rejected(self):
        change=deepcopy(self.control)
        change['curve'][-1]['t']+=1
        with self.assertRaises(ValueError):
            a.split(self.events,self.row,change)
        trace=deepcopy(self.events)
        next(e for e in trace if e['kind']=='funding')['rate']+=.00002
        with self.assertRaises(ValueError):
            a.split(trace,self.row,self.control)

    def test_risk_keeps_zero_exposure_and_aligns_btc(self):
        curve=[dict(equity=v) for v in [10000,10000,10100,9898,9898]]
        row=dict(daily=[0,.01,-.02,0],curve=curve)
        result=a.downside(row,[0.,-.2,.01,.01])
        self.assertEqual((result['tail_days'],result['tail_mean']),(1,-.02))
        self.assertEqual(result['by_btc']['up'],dict(days=2,net=-202))
        self.assertEqual(result['by_btc']['down'],dict(days=1,net=100))
        self.assertEqual(result['by_btc']['unchanged'],dict(days=1,net=0))
        with self.assertRaises(ValueError):
            a.downside(row,[0.,-.2,.01])
        with self.assertRaises(ValueError):
            a.downside(dict(row,daily=[0,-.01,-.02,0]),[0.,-.2,.01,.01])

    def test_funding_control_flags_late_rank_switch_but_keeps_original(self):
        from history import HOUR
        from breadth import FUND
        rates={}
        names=list('ABCD')
        for i,c in enumerate(names):
            rates[c]=[dict(time=t*HOUR+237,fundingRate='0') for t in range(1,169)]
            rates[c][0]['fundingRate']=str(i*.0001)
        rates['A'][-1]['fundingRate']='0.020'
        weights=dict(B=.03,C=.03,A=-.03,D=-.03)
        vote=dict(asof=168*HOUR,base=dict(eligible=names),policies={FUND:weights},usable=True)
        review=a.benchmark_inputs(dict(rates=rates),[vote])
        self.assertEqual(review['truncated_changes'],1)
        self.assertEqual(review['reported_changes'],0)
        self.assertEqual((review['latest_ms'],review['arrived_after_label']),(237,1))
        self.assertEqual(review['details'][0]['without_last']['A'],.03)
        self.assertEqual(vote['policies'][FUND]['A'],-.03)
        with self.assertRaises(ValueError):
            a.benchmark_inputs(dict(rates=rates),[dict(vote,policies={FUND:{}})])
