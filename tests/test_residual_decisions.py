"""Weekly research dashboard reconciliation on artificial prices and timestamps."""
from unittest import TestCase

from history import BAR, DAY, digest
from residual_decisions import FIRST, TEST, END, NAME, reconstruct


class WeeklyReview(TestCase):
    def setUp(self):
        self.data={'A':[{'c':10.} for _ in range((FIRST+728)*6)]}
        self.events=[]
        self.signals={}
        self.reviews=[]
        for week in range(104):
            t=TEST+7*week*DAY
            weights={'A':-.01} if week in (0,103) else {}
            self.signals[FIRST+7*week]=dict(asof=t,id=str(week),policies={NAME:weights})
            self.reviews.append(dict(trend={'A':-.02},scale=.5,estimates={'A':.03}))
            self.events.append(dict(kind='signal',t=t+BAR,id=str(week),weights=weights,veto=False))
        def fill(t,q,price):
            self.events.append(dict(kind='fill',coin='A',t=t,qty=q,px=price,fee=.01,slip=.02))
        fill(TEST+BAR,-1,9.98)
        self.events.append(dict(kind='funding',coin='A',t=TEST+7*DAY,qty=-1.,usd=.75))
        fill(TEST+7*DAY,1,10.02)
        fill(END-7*DAY+BAR,-1,9.98)
        fill(END,1,10.02)
        self.events.sort(key=lambda x:x['t'])
        balances=[10000.]*7+[10000.72]*7+[10000.69]*714+[10000.63]
        self.base=dict(curve=[dict(equity=v) for v in balances],assets={'A':dict(net=.63)})
    def review(self):
        self.base['trace']=digest(self.events)
        return reconstruct(self.data,self.signals,self.reviews,self.events,self.base)

    def test_midnight_funding_then_opening_exit(self):
        rows=self.review()
        self.assertEqual(rows[0]['assets']['A'][3:],[-1,-1,.75,.03,.72])
        self.assertEqual(rows[1]['assets']['A'][2:],[None,0,0,0,.03,-.03])
        self.assertEqual(rows[-1]['assets']['A'][3:],[-1,-1,0,.06,-.06])

    def test_wrong_week_cash_flows_cannot_cancel(self):
        next(e for e in self.events if e['kind']=='funding')['t']+=1
        with self.assertRaisesRegex(ValueError,'weekly result'):
            self.review()

    def test_market_pnl_must_match(self):
        self.base['assets']['A']['net']+=.01
        with self.assertRaisesRegex(ValueError,'market result'):
            self.review()

    def test_bad_funding_inventory(self):
        next(e for e in self.events if e['kind']=='funding')['qty']=-2.
        with self.assertRaisesRegex(ValueError,'funding inventory'):
            self.review()

    def test_mixed_weekly_sources(self):
        self.events[0]['id']='other'
        with self.assertRaisesRegex(ValueError,'unexpected signal'):
            self.review()

    def test_open_position_at_end(self):
        self.events.pop()
        self.base['curve'][-1]['equity']+=.03
        with self.assertRaisesRegex(ValueError,'unclosed positions'):
            self.review()
