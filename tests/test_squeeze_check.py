"""Synthetic squeeze audit tests, independent of the market archive."""
from copy import deepcopy
from math import exp, sin
from unittest import TestCase
from unittest.mock import patch

from history import DAY, BAR, digest
import squeeze_model as model
from squeeze_check import verify


def synthetic(days):
    data = {}
    for k,c in enumerate('ABCDEF'):
        prices = [100*exp(.18*sin(i/(32+6*k)+k)+.07*sin(i/(9+k*3))) for i in range(days*6+1)]
        data[c] = [dict(t=20_000*DAY+i*BAR, o=prices[i], c=prices[i+1], v=10000.,
                        rates=[k*.000001]*4) for i in range(days*6)]
    data['BTC'] = deepcopy(data['A'])
    return data


def seal(record):
    record['id'] = digest({k:v for k,v in record.items() if k != 'id'})[:20]


class SqueezeVerification(TestCase):
    def test_forecasts_and_rolling_window_do_not_call_shared_model_helpers(self):
        data = synthetic(238)
        records = model.calendar(data,189,238)
        self.assertEqual([r['count']//6 for r in records.values()], [22,23,24,25,26,26,26])
        with patch.multiple(model, **dict.fromkeys(
                ['calendar','features','label','predict','allocate'], None)):
            report = verify(data, records, 189, 238)
        self.assertEqual((report['weeks'],report['forecasts']), (7,42))
        self.assertEqual(report['retained']+report['filtered'],42)
        self.assertTrue(report['filtered'] and report['retained'])
        self.assertEqual(set(records[189]['policies'][model.NAME]), set('ACD'))
        self.assertEqual(set(records[189]['policies'][model.MATCH]), set('ABCDEF'))

    def test_exact_price_boundary_distance_ties_and_one_third_abstention(self):
        data = synthetic(98)
        for k,c in enumerate('ABCDEF'):
            for row in data[c]:
                row['c'] = row['o'] = 100.
            # All inputs tie. The 32 earliest rows by day and symbol have 8 positives.
            # The other 16 all pass. The first six are exactly at the +5% label boundary.
            price = 100.
            for week in range(8):
                if 6*week+k < 8 or 6*week+k >= 32:
                    price *= 1.05 if week == 0 else 1.1
                data[c][(35+week*7)*6+1]['o'] = price
        records = model.calendar(data,91,98)
        r = records[91]
        self.assertEqual(r['base'],.5)
        self.assertEqual(set(r['probability'].values()),{1/3})
        self.assertEqual(verify(data,records,91,98)['filtered'],6)
        self.assertEqual(r['policies'][model.NAME],{})
        self.assertEqual(r['policies'][model.MATCH],{})
        r['policies'][model.NAME] = r['policies'][model.SHORT]
        seal(r)
        with self.assertRaises(ValueError):
            verify(data,records,91,98)

    def test_unavailable_prices_ignored_but_exact_maturity_and_old_labels_checked(self):
        data = synthetic(196)
        records = model.calendar(data,189,196)
        for series in data.values():
            for b in series[189*6:]:
                b.update(o=1.,c=1.,v=1.)
        self.assertEqual(verify(data,records,189,196)['weeks'],1)
        self.assertEqual(model.calendar(data,189,196),records)
        for day in (28,182):
            with self.subTest(day=day):
                bad = deepcopy(data)
                b = bad['A'][day*6+1]
                # Flip an open-to-open label without affecting features or breadth votes.
                if day == 28:
                    b['o'] = 1e5 if bad['A'][35*6+1]['o']/b['o'] >= 1.05 else 1.
                else:
                    b['o'] = 1. if b['o']/bad['A'][175*6+1]['o'] >= 1.05 else 1e5
                with self.assertRaisesRegex(ValueError,'training history'):
                    verify(bad,records,189,196)

    def test_resealed_incorrect_inputs_voting_and_labels_are_rejected(self):
        data = synthetic(196)
        records = model.calendar(data,189,196)
        for field,value in [('asof',0),('last_label',records[189]['asof']),('base',0.),
                            ('train','0'*64),('count',True),('eligible',[]),('reference',''),
                            ('extra',True),('features',{}),('probability',{})]:
            with self.subTest(field=field):
                r = deepcopy(records[189])
                r[field] = value
                seal(r)
                with self.assertRaises(ValueError):
                    verify(data,{189:r},189,196)
        for field in ('probability','features',*model.ALL):
            with self.subTest(field=field):
                r = deepcopy(records[189])
                if field == 'probability':
                    r[field]['A'] += 1e-7
                elif field == 'features':
                    r[field]['A'][0] += .001
                else:
                    r['policies'][field]['A'] = -.001
                seal(r)
                with self.assertRaises(ValueError):
                    verify(data,{189:r},189,196)

    def test_sparse_liquidity_grid_and_missing_records(self):
        data = synthetic(203)
        for c in 'ABC':
            for b in data[c]:
                b['v'] = 0.
        records = model.calendar(data,189,203)
        report = verify(data,records,189,203)
        self.assertEqual((report['abstentions'],report['eligible_slots']), (2,0))
        for bad in ({189:records[189]}, {**records,203:records[196]}):
            with self.assertRaises(ValueError):
                verify(data,bad,189,203)
        data['A'][6*28+1]['t'] += 1
        with self.assertRaisesRegex(ValueError,'grid'):
            verify(data,records,189,203)
