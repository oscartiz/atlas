from copy import deepcopy
import unittest
import discovery
import history
import lab
import paper
from model import PRIORS


class Discovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = history.load()
        cls.trial = discovery.run(cls.data,None)

    def test_empty_validation_isolation(self):
        with self.assertRaises(ValueError):
            discovery.propose(self.data,739,{})

    def test_no_mutation_or_incumbent_replacement(self):
        fc = lab.forecasts(self.data,paper.evidence()['selected'])
        original = deepcopy(fc)
        trial = dict(self.trial,historical_pass=False)
        discovery.attach(fc,trial,None)
        self.assertTrue(all(f['fraction']==0 for f in fc[discovery.NAME]['legs'].values()))
        self.assertEqual(len(trial['ranking']),15)
        self.assertEqual({k:v for k,v in fc.items() if k!=discovery.NAME},original)

    def test_feedback_veto(self):
        fc = lab.forecasts(self.data,paper.evidence()['selected'])
        trial = dict(self.trial,historical_pass=True)
        prior = dict(rows=[dict(name=trial['chosen'].split(' / ')[0],round_trips=10,net=-.02,halt=None)])
        discovery.attach(fc,trial,prior)
        self.assertTrue(fc[discovery.NAME]['veto'])
        self.assertTrue(all(x['fraction']==0 for x in fc[discovery.NAME]['legs'].values()))

    def test_held_out_window_cannot_change_search(self):
        d = deepcopy(self.data)
        for c in d:
            for b in d[c]:
                if b['t']>=self.trial['validation_start']:
                    b['v'] *= .5
                    b['rates'] = [.002]*4
        second = discovery.run(d,None)
        self.assertEqual(second['ranking'],self.trial['ranking'])
        self.assertNotEqual(second['base']['net'],self.trial['base']['net'])
