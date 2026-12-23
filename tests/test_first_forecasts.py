"""Exercise the independent training-label and carry receipts with synthetic examples only."""
from copy import deepcopy
from unittest import TestCase
import json

import carry_first as carry
import first_hour as flow
from history import digest, DAY, BAR, COINS


def market(t,price):
    return dict(t=t,books={c:dict(t=t-300,bids=[[price-1,2]],asks=[[price+1,2]]) for c in COINS})


def claim(**kw):
    return dict(kw,id=digest(kw))


class FirstOutcome(TestCase):
    def setUp(self):
        self.start=100*DAY
        self.frames=[market(self.start+i*60000,10000+i) for i in range(60)]
        self.label=dict(t=self.start,entry=self.frames[5]['t'],matured=self.frames[50]['t'],
                        y={c:450000/10005 for c in COINS})

    def test_later_execution_prices(self):
        proof=flow.target(self.start,self.frames,self.label)
        self.assertEqual(proof['entry']['reference'],self.frames[4]['t'])
        self.assertEqual(proof['exit']['reference'],self.frames[49]['t'])
        self.assertEqual(proof['basis_points'],self.label['y'])

    def test_same_book_execution_wrong_label_and_exchange_clock(self):
        for label in [dict(self.label,entry=self.frames[4]['t']),dict(self.label,y=dict(BTC=3.,ETH=4.))]:
            with self.assertRaises(ValueError):
                flow.target(self.start,self.frames,label)
        self.frames[50]['books']['BTC']['t']=self.frames[49]['t']
        with self.assertRaises(ValueError):
            flow.target(self.start,self.frames,self.label)


def synthetic_record():
    c=carry.cf
    prior=json.loads(carry.base.ARCHIVE.read_text())['initial']['head']
    plan=c.config()
    series=c.history_seed()
    bars={}
    for coin,v in series.items():
        bars[coin]=deepcopy(v[-6:])
        for i,r in enumerate(bars[coin]):
            for x in [r,r['spot'],r['perp']]:
                x['t']=c.BEGIN-DAY+i*BAR
    c.extend(series,bars,c.BEGIN)
    points={coin:c.score.forecast(v) for coin,v in series.items()}
    slot=next(c.schedule())
    stamp=slot[1]+30000
    event=claim(prev=prior,slot=slot[0],created=stamp,data=dict(bars=bars,forecasts=points))
    receipt=claim(record=event['id'],published=stamp+50)
    head=digest([event['id'],receipt['id']])
    from tempfile import TemporaryDirectory
    from pathlib import Path
    with TemporaryDirectory() as tmp:
        last=claim(**c.summarize(Path(tmp),plan,stamp+55,[prior,head],[(slot,event,None)]))
    return dict(t=stamp+60,files=dict(zip(carry.FILES,[event,receipt,last])))


class FirstDaily(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record=synthetic_record()

    def test_markets_rebuilt_from_prefix(self):
        r=carry.verify(self.record)
        self.assertEqual(set(r['forecasts']),set(carry.cf.COINS))
        self.assertFalse(r['approved_for_trading'] or r['scored_days'] or r['paper_hours'])

    def test_future_input_and_early_receipt(self):
        x=deepcopy(self.record)
        x['files'][carry.FILES[0]]['data']['bars']['ETH'][-1]['t']+=BAR
        with self.assertRaises(ValueError):
            carry.verify(x)
        y=deepcopy(self.record)
        y['t']=y['files'][carry.FILES[0]]['created']
        with self.assertRaises(ValueError):
            carry.verify(y)

