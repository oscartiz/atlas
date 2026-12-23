"""Coverage, chronological alignment and unchanged comparison policies."""
from unittest import TestCase
from unittest.mock import patch

import funding_transfer as f
from basket_model import GROSS
from funding_concentration import exclusion


def sample():
    data={}
    for k,c in enumerate(f.ASSETS):
        data[c]=[dict(t=t,o=100.,c=100.,l=100.,h=100.,v=100000.,
                      rates=[(k-4)*.00001]*4 if t>=f.RATE_START else [])
                 for t in range(f.BEGIN,f.START,f.BAR)]
    return data


class EarlierSample(TestCase):
    def test_all_weights_reproduce_original_comparisons(self):
        f.parity()
        self.assertEqual(f.TEST+28*7*f.DAY,f.START)
        self.assertEqual(f.RATE_START+7*f.DAY,f.TEST)

    def test_offset_clock_reads_only_past_information(self):
        data=sample()
        for d in (f.FIRST,-7):
            with self.subTest(d=d):
                point=f.forecast(data,d)
                self.assertEqual(point['asof'],f.START+d*f.DAY)
                picks=point['policies'][f.CARRY]
                self.assertEqual(set(picks),set((*f.ASSETS[:2],*f.ASSETS[-2:])))
                self.assertAlmostEqual(sum(picks.values()),0.)
                self.assertAlmostEqual(sum(map(abs,picks.values())),GROSS)
                self.assertGreater(picks[f.ASSETS[0]],0.)
                data[f.ASSETS[0]][6*d]['rates']=[.005]*4
                self.assertEqual(f.forecast(data,d),point)

    def test_one_missing_funding_slot_or_wrong_timestamp_blocks_replay(self):
        data=sample()
        f.validate(data)
        final=data[f.ASSETS[-1]][-1]
        final['rates'].pop()
        with self.assertRaisesRegex(ValueError,'funding'):
            f.validate(data)
        final['rates'].append(0.)
        final['t']-=1
        with self.assertRaisesRegex(ValueError,'missing'):
            f.validate(data)

    def test_full_simulation_stays_inside_preceding_window(self):
        result,trace=f.evaluate(sample(),f.plan())
        self.assertEqual(len(trace['points']),28)
        self.assertEqual(len(result['audit']),6)
        for row in result['rows']+[result['stress']]:
            self.assertEqual(row['curve'][0]['t'],f.TEST)
            self.assertEqual(row['curve'][-1]['t'],f.START)
            self.assertEqual(len(row['daily']),196)
        events=trace['fills_and_marks']
        fills=[x for x in events if x['kind']=='fill']
        self.assertEqual(fills[0]['t'],f.TEST+f.BAR)
        self.assertEqual(fills[-1]['t'],f.START)
        self.assertTrue(all(f.TEST<=e['t']<=f.START for e in events))
        self.assertEqual(result['audit'][f.CARRY]['settlements'],4*(196*24-4))
        self.assertFalse(result['approved_for_trading'])

    def test_strict_universe_and_timing(self):
        data=sample()
        data.pop(f.ASSETS[-1])
        with self.assertRaisesRegex(ValueError,'universe'):
            f.validate(data)
        with patch.object(f,'TEST',f.TEST+f.DAY):
            with self.assertRaisesRegex(ValueError,'registration'):
                f.plan()

    def test_original_concentration_is_reproducible(self):
        import basket_data
        data=basket_data.read()
        points={x['day']:x for x in f.load(f.TRACE)['predictions']}
        omitted=exclusion(data,points,'ARB')
        self.assertAlmostEqual(omitted['net'],.02365894957734)
        self.assertTrue(omitted['audit']['episodes'])
