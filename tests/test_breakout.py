import math
import unittest
from history import COINS,HOUR,DAY
import blind
import challenger


def sample():
    return {c:[dict(t=j*8*HOUR,o=100+j/10,c=100+j/10+.04,h=102+j/10,l=98+j/10,
        rates=[.00001]*8) for j in range(450)] for c in COINS}


class Breakout(unittest.TestCase):
    def test_strict_embargo(self):
        data=sample()
        before=challenger.generate(data,128,131)
        reference=blind.controls(data,130)
        for series in data.values():
            # Change all prices and charges in and after the embargo.
            for row in series[130*3-1:]:
                row.update(c=33.,o=32.,rates=[.002]*8)
        self.assertEqual(before[130],challenger.generate(data,130,131)[130])
        self.assertEqual(reference,blind.controls(data,130))
        for c in COINS:
            data[c] = data[c][:130*3-1]
        self.assertEqual(before[130],challenger.generate(data,130,131)[130])

    def test_signal_is_bounded_and_learned(self):
        model = challenger.generate(sample(),128,129)[128]
        for leg in model['legs'].values():
            self.assertAlmostEqual(sum(leg['weights']),1.)
            self.assertNotEqual(tuple(leg['weights']),challenger.PRIOR)
            self.assertTrue(0 < leg['fraction'] <= .20)
            self.assertLessEqual(leg['confidence'],1.)
            self.assertTrue(all(math.isfinite(x) for x in leg['rewards']))

    def test_quiet_market_abstains(self):
        x = sample()
        for series in x.values():
            for row in series:
                row.update(o=100.,c=100.,l=99.,h=101.)
        m = challenger.generate(x,128,129)[128]
        self.assertTrue(all(v['fraction']==0 for v in m['legs'].values()))

    def test_history_requirement(self):
        with self.assertRaises(ValueError):
            challenger.generate(sample(),127,129)
        self.assertLess(blind.END,1725796800000)
        self.assertEqual(blind.END-blind.BEGIN,311*DAY)

    def test_four_hour_paper_alignment(self):
        import history,shadowbreak
        data = history.load()
        cut = data['BTC'][-1]['t']
        forecasts = {'primary':{}}
        shadowbreak.attach(forecasts,data,cut)
        pred = forecasts[challenger.NAME]
        self.assertEqual(pred['decision_time'],cut+history.BAR)
        self.assertEqual(pred['observed_through'],cut-history.BAR)
        self.assertEqual(pred['asof'],cut)
        self.assertEqual(next(iter(forecasts)),'primary')
        data['BTC'][-1]['c'] = 50
        data['ETH'][-2]['h'] = 50000
        again = {'primary':{}}
        shadowbreak.attach(again,data,cut)
        self.assertEqual(again,forecasts)
        data['BTC'].pop()
        missing = {'primary':{}}
        shadowbreak.attach(missing,data,cut)
        self.assertTrue(missing[challenger.NAME]['error'])
        self.assertEqual(missing['primary'],{})
        self.assertTrue(all(x['fraction']==0 for x in missing[challenger.NAME]['legs'].values()))
