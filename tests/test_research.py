import copy
import unittest
import history
import model
import research


@unittest.skipUnless(history.CORPUS.exists(),'bootstrap corpus required')
class Research(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = history.load()

    def test_integrity(self):
        research.validate(self.data)
        broken = copy.deepcopy(self.data)
        broken['ETH'][121]['rates'].pop()
        with self.assertRaises(ValueError):
            research.validate(broken)

    def test_causal_prefix(self):
        family = next(iter(model.PRIORS))
        d = 410
        prefix = {c:rows[:d*6] for c,rows in self.data.items()}
        pred = dict(model.signals(prefix,d,d))[d][family]
        longer = dict(model.signals(self.data,d-1,d+1))[d][family]
        self.assertEqual(pred,longer)
        short = {c:rows[:d*6+1] for c,rows in self.data.items()}
        self.assertEqual(model.current(short,family)['legs'],pred['legs'])
        self.assertEqual(model.current(prefix,family)['asof'],self.data['BTC'][0]['t']+(d-1)*history.DAY)

    def test_conservation_and_embargo(self):
        d = 401
        fc = dict(model.signals(self.data,d,d+3))
        audit = []
        row = research.simulate(self.data,fc,'Equal buy & hold',d,d+4,audit=audit)
        self.assertEqual(audit[0]['t'],self.data['BTC'][d*6+1]['t'])
        self.assertEqual(row['trades'],2)
        total = sum(z.get('realized',0)-z.get('fee',0)+z.get('usd',0) for z in audit)
        self.assertAlmostEqual(row['net']*research.INITIAL,total)
        self.assertEqual(research.simulate(self.data,fc,'Cash',d,d+4)['net'],0)

    def test_loss_just_before_midnight(self):
        import evaluation
        d = 400
        bars = {c:[dict(t=i*history.BAR,o=100,c=100,rates=[0]*4) for i in range(12)] for c in history.COINS}
        for rows in bars.values():
            rows[5]['c'] = 93
            for r in rows[6:]:
                r.update(o=93,c=93)
        fc = {i:{'trial':dict(legs={c:dict(fraction=.2) for c in history.COINS})} for i in (0,1)}
        trace=[]
        evaluation.simulate(bars,fc,'trial',0,2,audit=trace)
        exits = [r for r in trace if r['action']=='fill' and r['t']==history.DAY]
        self.assertEqual(len(exits),2)
        self.assertTrue(all(r['qty']<0 for r in exits))
