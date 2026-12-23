"""Independent hedge verification on synthetic fixtures and the development panel."""
from copy import deepcopy
from math import exp
from unittest import TestCase
from unittest.mock import patch

import factor_model as model
from factor_verify import verify
from history import BAR, digest
import residual_search as dev
from tests.test_breadth import bars, reseal


def controlled(slope):
    """The assets and BTC share an alternating move, with different constant drifts."""
    data = bars(days=67, bears=4)
    for name,rows in data.items():
        for i,row in enumerate(rows):
            day = i//6
            shock = (-1)**day * .003
            row['c'] = 100*exp(.003*day+shock if name == 'BTC' else -.002*day+slope*shock)
    return data


class FactorVerification(TestCase):
    def test_development_panel_without_forecast_helpers(self):
        data = dev.development()
        signals = model.calendar(data, dev.FIRST, dev.DAYS)
        with patch('factor_model.changes', side_effect=AssertionError('shared returns')), \
             patch('factor_model.regression', side_effect=AssertionError('shared regression')), \
             patch('factor_model.point', side_effect=AssertionError('shared hedge')), \
             patch('breadth.point', side_effect=AssertionError('shared breadth')):
            report = verify(data, signals, dev.FIRST, dev.DAYS)
        self.assertEqual((report['weeks'], report['usable'], report['active']), (104,88,50))
        self.assertLess(report['max_weight_error'], 1e-12)

    def test_slope_with_intercept_clipping_and_separate_sleeves(self):
        for slope in (-1., .5, 1.5, 3.):
            with self.subTest(slope=slope):
                data = controlled(slope)
                points = model.calendar(data,60,67)
                p = points[60]
                beta = min(2., max(0.,slope))
                self.assertAlmostEqual(p['raw_beta'],slope)
                self.assertAlmostEqual(p['beta'],beta)
                weights = p['policies']
                trade = weights['Fitted hedge']
                self.assertEqual(trade,weights['BTC leg'] | weights['Matched short'])
                self.assertEqual('BTC' in trade, beta > 0)
                self.assertAlmostEqual(sum(map(abs,trade.values())),.12*p['base']['scale']*min(1+beta,2))
                self.assertAlmostEqual(trade.get('BTC',0),-beta*sum(weights['Matched short'].values()))
                self.assertEqual(verify(data,points,60,67)['active'],1)

    def test_constant_btc_and_inclusive_liquidity_boundary(self):
        data = bars()
        for b in data['BTC']:
            b.update(c=100.,v=0.)
        data['BTC'][359]['v'] = 140_000.
        points = model.calendar(data,60,67)
        p = points[60]
        self.assertEqual((p['raw_beta'],p['beta'],p['btc_volume']), (0.,0.,2_000_000.))
        self.assertNotIn('BTC',p['policies']['Fitted hedge'])
        self.assertEqual(verify(data,points,60,67)['active'],1)
        data['BTC'][359]['v'] -= .01
        points = model.calendar(data,60,67)
        self.assertFalse(any(points[60]['policies'].values()))
        self.assertEqual(verify(data,points,60,67)['usable'],0)
        points[60].update(beta=0., raw_beta=0.)
        reseal(points[60])
        with self.assertRaises(ValueError):
            verify(data,points,60,67)

    def test_vote_tie_allows_only_the_ungated_hedge_among_new_policies(self):
        data = bars(bears=2)
        points = model.calendar(data,60,67)
        p = points[60]
        self.assertEqual(p['base']['down'],2)
        self.assertTrue(p['policies']['Always hedged'])
        for name in ('Fitted hedge','BTC leg','Matched short','Dollar hedge'):
            self.assertFalse(p['policies'][name])
        self.assertEqual(verify(data,points,60,67)['active'],0)
        p['permitted'] = True
        p['policies']['Fitted hedge'] = p['policies']['Always hedged']
        reseal(p)
        with self.assertRaises(ValueError):
            verify(data,points,60,67)

    def test_future_price_and_changed_history_even_after_resealing(self):
        data = controlled(.5)
        original = model.calendar(data,60,67)
        for rows in data.values():
            rows[360]['c'] *= 1000
        self.assertEqual(original,model.calendar(data,60,67))
        self.assertEqual(verify(data,original,60,67)['active'],1)
        for update in (dict(t=data['BTC'][359]['t']+BAR),dict(c=120.),dict(v=-1.)):
            with self.subTest(update=update):
                changed = deepcopy(data)
                changed['BTC'][359].update(update)
                forged = deepcopy(original)
                forged[60]['source'] = digest({c:rows[:360] for c,rows in changed.items()})
                reseal(forged[60])
                with self.assertRaises(ValueError):
                    verify(changed,forged,60,67)

    def test_resealed_targets_and_embedded_ballots_are_recomputed(self):
        data = controlled(1.5)
        original = model.calendar(data,60,67)
        for name in model.ALL:
            with self.subTest(name=name):
                forged = deepcopy(original)
                p = forged[60]
                target = p['policies'][name]
                if target:
                    target[next(iter(target))] *= .5
                else:
                    target['A'] = -.01
                reseal(p['base'])
                reseal(p)
                with self.assertRaises(ValueError):
                    verify(data,forged,60,67)
        p = original[60]
        p['base']['down'] -= 1
        reseal(p['base'])
        reseal(p)
        with self.assertRaises(ValueError):
            verify(data,original,60,67)

    def test_reject_missing_labels_forecast_revisions_and_invalid_numbers(self):
        data = bars(days=74,volatile=True)
        points = model.calendar(data,60,74)
        for bad in ({60:points[60]},dict(points) | {74:points[67]}):
            with self.assertRaises(ValueError):
                verify(data,bad,60,74)
        for fields in (dict(last_label=points[67]['asof']+1),dict(btc_volume=0),
                       dict(extra=True),dict(usable=1),dict(raw_beta=0.),dict(beta=True)):
            with self.subTest(fields=fields):
                forged = deepcopy(points)
                forged[67].update(fields)
                reseal(forged[67])
                with self.assertRaises(ValueError):
                    verify(data,forged,60,74)
        for field in ('raw_beta','btc_volume','beta'):
            forged = deepcopy(points)
            forged[67][field] = float('nan')
            with self.assertRaises(ValueError):
                verify(data,forged,60,74)
