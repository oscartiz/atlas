"""Manufactured positive and negative controls for the fixed statistical decision."""
from math import fsum
from random import Random
from unittest import TestCase

from history import COINS, HOUR
from flow_alpha import RICH, PLAIN, MODELS, CASH, CALIBRATION
from tests.test_flow_trade import frames, BUY, START
import flow_trade as trade
import flow_score as score


def fill(amount):
    books=frames()
    bid=50000+amount
    for i in (49,50):
        books[i]['books']['BTC'].update(bids=[[bid,1]],asks=[[bid+2,1]],mark=bid+1)
    return trade.run(START,books,BUY,trade.fresh())


def fixture():
    win=(fill(351),fill(371))
    weak=(fill(-49),fill(31))
    flat=trade.run(START,frames(),None,trade.fresh())
    prediction=dict(ready=True,policies={k:dict(estimates={c:dict(score=v) for c in COINS})
                                        for k,v in ((RICH,12),(PLAIN,0))})
    out=[]
    for i in range(score.LENGTH+1):
        active=i>CALIBRATION and (i-CALIBRATION)%24==1
        day=(i-CALIBRATION-1)//24
        accounts={k:flat if k==CASH or not active else
                  (win if k==RICH else weak)[day%2] for k in MODELS}
        out.append(dict(index=i,t=START+HOUR*i,valid=True,id=str(i),forecast=prediction,
                        outcome=dict(accounts=accounts,label=dict(y=dict.fromkeys(COINS,12)))))
    return out


class Comparison(TestCase):
    def test_constant_and_circular_block_bound_against_index_resampling(self):
        rng=Random(score.SEED)
        values=[.001*(i%9-4) for i in range(90)]
        observed=[]
        for _ in range(12000):
            indices=[rng.randrange(len(values)) for _ in range(13)]
            observed.append(fsum(values[(indices[k//7]+k%7)%90] for k in range(90))/90)
        self.assertAlmostEqual(score.lower(values),sorted(observed)[120],places=16)
        self.assertAlmostEqual(score.lower([.004]*90),.004)

    def test_passing_fixture_has_no_trading_authority(self):
        report=score.compare(fixture())
        self.assertTrue(report['screen'])
        self.assertFalse(report['approved_for_trading'])
        self.assertEqual(report['policies'][RICH]['trades'],90)
        self.assertEqual(report['paired_predictions'],4320)
        self.assertEqual(len(report['lower_daily']),5)

    def test_interim_missing_and_late_observations_withhold_tests(self):
        events=fixture()
        for end in (CALIBRATION+1,CALIBRATION+721,score.LENGTH):
            report=score.compare(events[:end])
            self.assertEqual((report['tests'],report['lower_daily'],report['screen']),({},{},False))
        events[1]['valid']=False
        self.assertFalse(score.compare(events)['screen'])
        events[1]['valid']=True
        events[-1]['outcome']=None
        report=score.compare(events)
        self.assertFalse(report['valid_to_date'])
        self.assertIsNone(report['policies'][RICH]['net'])
        self.assertFalse(report['screen'])

    def test_invert_forecast_advantage_and_halt_independently_block(self):
        events=fixture()
        for e in events:
            e['outcome']['label']['y']=dict.fromkeys(COINS,0.)
        report=score.compare(events)
        self.assertFalse(report['tests']['accuracy'])
        self.assertFalse(report['screen'])
        events=fixture()
        events[-1]['outcome']['accounts'][PLAIN]['state']['halt']=True
        report=score.compare(events)
        self.assertFalse(report['tests']['safety'])
        self.assertFalse(report['screen'])

