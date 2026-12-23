"""Exercise daily forecast replacement and missing evidence on a disposable paper ledger."""
from contextlib import closing
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cohort
import decision_audit as audit
import discovery
from history import BAR,COINS,DAY,EVIDENCE,load
import journal
import paper


class Rollover(unittest.TestCase):
    def setUp(self):
        path=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(journal.connect(path)))
        self.data=load()
        for c,v in load(EVIDENCE/'decision-bars.json.gz').items():
            self.data[c].extend(v)
        last=self.data['BTC'][-1]['t']
        self.day=last-((last//DAY+3)%7)*DAY
        self.books=[]

    def market(self,t):
        return {c:dict(t=t-100,mark=px,oracle=px,bids=[[px-0.1,50.]],
                       asks=[[px+0.1,50.]],funding=0.,oi=1e5,
                       volume=1e9,decimals=d) for c,px,d in [('BTC',48000.,5),('ETH',1600.,4)]}

    def tick(self,t,*,degraded=False,pending=False):
        day=(t-BAR)//DAY*DAY
        state=journal.read(self.db)
        if degraded:
            fc={n:audit.protective(n,day) for n in (cohort.PRIMARY,*state['shadows'])}
            trial=None
        else:
            sample,fc=audit.locked_models(self.data,day)
            trial=discovery.run(sample,state.get('review'))
            discovery.attach(fc,trial,state.get('review'))
        quotes=self.market(t)
        rates={} if pending else {c:{self.day+BAR:1.2e-5} for c in COINS}
        paper.apply(self.db,t,fc,quotes,rates,None,t,
                    degraded='Forecast unavailable | test' if degraded else None,trial=trial)
        stamp,h=self.db.execute("SELECT t,hash FROM ledger WHERE kind='mark' ORDER BY id DESC LIMIT 1").fetchone()
        self.books.append((stamp,h,quotes))

    def test_interrupted_forecast_at_monday_roll_with_late_funding(self):
        t=self.day+BAR
        self.tick(t-60_000)
        self.tick(t+1000,degraded=True,pending=True)
        self.tick(t+61_000)
        result=audit.replay(self.db,self.data,self.books)
        self.assertEqual(result['counts']['degraded'],1)
        self.assertEqual(result['counts']['searches'],2)
        self.assertEqual(len(result['daily']),2)
        self.assertEqual(result['counts']['learned'],10)
        self.assertEqual(result['book_count'],3)
        self.assertFalse(result['book_gaps'])
        self.assertEqual(result['before_capture'],0)
        self.assertFalse(result['approved_for_trading'])

    def test_changed_untraded_depth_fails_input_replay(self):
        t=self.day+BAR+1000
        self.tick(t)
        books=copy.deepcopy(self.books)
        books[0][2]['BTC']['asks'][0][1]*=.25
        with self.assertRaisesRegex(ValueError,'two-sided quote'):
            audit.replay(self.db,self.data,books)
        with self.assertRaisesRegex(ValueError,'different observations'):
            audit.replay(self.db,self.data,[(t,'a'*64,self.books[0][2])])

