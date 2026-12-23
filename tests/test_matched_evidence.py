"""Sparse synthetic closes for the accounting check, without an execution replay."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import cohort
from history import COINS, DAY, HOUR, canonical, digest
import journal
import matched_evidence
import matched_math


class MatchedEvidence(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(journal.connect(root)))
        self.p=cohort.protocol()
        self.start=self.p['start']
        self.names=self.p['models']+self.p['controls']
        for name in self.names:
            self.signal(name,self.start-HOUR)

    def put(self,t,kind,body,coin='',name=cohort.PRIMARY):
        if name!=cohort.PRIMARY:
            kind='shadow.'+kind
            body=dict(name=name,data=body)
        prev=journal.head(self.db)
        row=[t,kind,coin,'fixture',canonical(body)]
        self.db.execute('INSERT INTO ledger(t,kind,coin,message,body,prev,hash) VALUES(?,?,?,?,?,?,?)',
                        (*row,prev,digest([prev,*row])))

    def signal(self,name,t,tag='flat',regime='Neutral'):
        legs={c:dict(fraction=0.,regime=regime,confidence=0.) for c in COINS}
        self.put(t,'model',dict(name=name,id=tag,legs=legs),name=name)

    def close(self,day,profits=None,*,lost=0):
        pnl=profits or {}
        self.put(self.start+day*DAY-60_000,'mark',dict(policy=self.p['code'],covered=day*DAY-lost,
            markets=dict(BTC=dict(mark=100),ETH=dict(mark=200)),halted=[],degraded=False,
            unsettled=False,shadow_net={n:pnl.get(n,0)/10_000 for n in self.names}))
        self.db.commit()

    def read(self,day):
        return matched_evidence.reconstruct(self.db,self.p,self.start+day*DAY)

    def test_ninety_days_with_funding_posted_after_exit(self):
        self.close(0)
        total=0.
        for d in range(90):
            t=self.start+d*DAY+HOUR
            gain=4+2*(d%2)
            self.put(t,'fill',dict(qty=1,px=100,fee=.05,slippage=-.01,realized=0),'BTC')
            self.put(t+HOUR,'fill',dict(qty=-1,px=100+gain,fee=.05,slippage=.03,realized=gain),'BTC')
            self.put(t+HOUR+1,'funding',dict(h=t+HOUR,usd=-.2),'BTC')
            total+=gain-.30
            self.close(d+1,{cohort.PRIMARY:total})
        evidence,summary=self.read(90)
        self.assertEqual(summary['holds'],{})
        self.assertEqual(summary['observed_ms'],90*DAY)
        self.assertEqual(summary['costs'][cohort.PRIMARY],dict(fees=9.,slippage=2.7,funding=-18.))
        account=evidence[cohort.PRIMARY]
        self.assertAlmostEqual(account['equity'][-1],10_423.)
        self.assertEqual(len(account['episodes']),90)
        for actual,expected in zip(account['episodes'],[3.7,5.7]*45,strict=True):
            self.assertAlmostEqual(actual,expected)
        self.assertAlmostEqual(account['extra'],90*.13)
        score=cohort.checkpoint(self.db,self.p,self.p['end'])
        check=matched_math.verify(self.p,score,evidence)
        self.assertEqual((check['accounts'],check['bounds']),(10,24))

    def test_carry_and_open_short_affect_equity_but_neither_is_a_completed_episode(self):
        t=self.start
        self.put(t-300_000,'fill',dict(qty=1,px=195,fee=.05,slippage=.03,realized=0),'ETH',cohort.LONG)
        self.close(0,{cohort.LONG:4.95})
        self.put(t,'fill',dict(qty=-1,px=203,fee=.05,slippage=.03,realized=8),'ETH',cohort.LONG)
        self.put(t+1000,'funding',dict(h=t,usd=-.2),'ETH',cohort.LONG)
        self.put(t+HOUR,'fill',dict(qty=-2,px=101,fee=.05,slippage=.03,realized=0),'BTC',cohort.LONG)
        self.close(1,{cohort.LONG:9.65})
        evidence,summary=self.read(1)
        control=evidence[cohort.LONG]
        self.assertEqual(control['episodes'],[])
        self.assertAlmostEqual(control['equity'][0],10_004.95)
        self.assertAlmostEqual(control['equity'][1],10_009.65)
        self.assertAlmostEqual(control['extra'],.16)
        # Later records cannot alter a closed day's score, even a late settlement.
        self.put(t+DAY,'funding',dict(h=t+2*HOUR,usd=2.),'BTC',cohort.LONG)
        self.signal('Discovery',t+DAY+1,tag='discovery-unavailable-later')
        self.close(2,{cohort.LONG:11.65})
        self.assertEqual(self.read(1),(evidence,summary))

    def test_carry_in_outage_and_discovery_failure_are_distinct_from_abstaining(self):
        self.signal('Discovery',self.start-600_000,tag='discovery-unavailable-before')
        self.signal('Discovery',self.start-500_000)
        self.signal(cohort.LONG,self.start-300_000,tag='protect',regime='Unavailable')
        self.close(0)
        _,baseline=self.read(0)
        self.assertEqual(set(baseline['holds']),{cohort.LONG})
        self.signal(cohort.LONG,self.start)
        self.signal('Discovery',self.start+HOUR,tag='discovery-unavailable-test')
        self.close(1)
        evidence,summary=self.read(1)
        self.assertEqual(set(summary['holds']),{cohort.LONG,'Discovery'})
        self.assertTrue(all(summary['holds'].values()))
        self.assertEqual(evidence['Discovery']['flags'],[])

    def test_split_exit_uses_inventory_cash_flows_despite_false_realized_field(self):
        self.close(0)
        for i,(qty,price) in enumerate([(2,100),(-1,98),(-1,105)]):
            self.put(self.start+i*1000,'fill',
                     dict(qty=qty,px=price,fee=.1,slippage=0.,realized=999.),'BTC')
        self.close(1,{cohort.PRIMARY:2.7})
        evidence,_=self.read(1)
        self.assertEqual(evidence[cohort.PRIMARY]['episodes'],[2.7])

    def test_coverage_is_checked_per_day_down_to_the_last_millisecond(self):
        self.close(0)
        self.close(1,lost=DAY//100)
        _,summary=self.read(1)
        self.assertEqual(summary['minimum_coverage'],.99)
        self.close(2,lost=2*(DAY//100)+1)
        with self.assertRaisesRegex(ValueError,'observed time'):
            self.read(2)

    def test_invented_intermediate_profit_is_rejected_even_if_final_equity_agrees(self):
        self.close(0)
        self.close(1,{'Discovery':1.})
        self.close(2)
        with self.assertRaises(ValueError):
            self.read(2)
