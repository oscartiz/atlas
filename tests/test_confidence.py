"""Net payoff labels, causal probability estimates and the experimental veto."""
from math import inf, nan, nextafter
import unittest

import confidence
from history import DAY
from model import EXPERTS


CUTOFF = 20_000 * DAY


def sample(age, coin, group, net):
    return dict(day=CUTOFF-age*DAY, coin=coin, band=group, net=net)


class Confidence(unittest.TestCase):
    def test_signal_thresholds_and_strict_veto(self):
        self.assertEqual(confidence.band(0.), 0)
        self.assertEqual(confidence.band(1.), 3)
        for group, edge in enumerate((.17, .25, .35), 1):
            self.assertEqual(confidence.band(nextafter(edge, 0.)), group-1)
            self.assertEqual(confidence.band(edge), group)
            self.assertTrue(confidence.accept(group, .51, .00001))
            self.assertFalse(confidence.accept(group, .5, .1))
            self.assertFalse(confidence.accept(group, .9, 0.))
            self.assertFalse(confidence.accept(group, .49, .1))
            self.assertFalse(confidence.accept(group, .9, -.01))
        self.assertFalse(confidence.accept(0, .99, .1))
        for score in (-.01, 1.01, inf, -inf, nan):
            with self.subTest(score=score), self.assertRaises(ValueError):
                confidence.band(score)
        for group, p, mean in ((4, .6, .1), (2, inf, .1), (1, 1.01, .1), (3, .8, nan)):
            with self.subTest(group=group, p=p, mean=mean), self.assertRaises(ValueError):
                confidence.accept(group, p, mean)

    def test_round_trip_costs_on_filled_prices_and_funding_on_settlement_prices(self):
        rates = [(.001, 105.)] + [(0., 100.)]*22 + [(-.0002, 95.)]
        # Entry and exit have different reference values, so using the wrong
        # side's execution price also changes the fee.
        for side, opening, closing in ((1, 100.03, 109.967), (-1, 99.97, 110.033)):
            with self.subTest(side=side):
                row = confidence.label(side, 100., 110., rates)
                fee = (opening+closing) * .00045 / 100
                funding = -side * (.105-.019) / 100
                self.assertAlmostEqual(row['gross'], side*.10, places=12)
                self.assertAlmostEqual(row['slippage'], .063/100, places=12)
                self.assertAlmostEqual(row['fees'], fee, places=12)
                self.assertAlmostEqual(row['funding'], funding, places=12)
                self.assertAlmostEqual(row['net'], side*(closing-opening)/100 + funding-fee,
                                       places=12)
                self.assertEqual(row['win'], int(side == 1))

    def test_profitable_price_move_is_a_loss_after_costs(self):
        for side, close in ((1, 100.10), (-1, 99.90)):
            row = confidence.label(side, 100., close, [(0., 100.)]*24)
            self.assertGreater(row['gross'], 0)
            self.assertLess(row['net'], 0)
            self.assertEqual(row['win'], 0)

    def test_invalid_or_incomplete_labels_rejected(self):
        full = [(0., 100.)]*24
        for side, entry, close, payments in (
            (0, 100., 100., full), (2, 100., 100., full), (1, 0., 100., full),
            (1, 100., -1., full), (1, nan, 100., full), (1, 100., inf, full),
            (1, 100., 100., full[:-1]), (1, 100., 100., full+full[:1]),
            (1, 100., 100., full[:-1]+[(0., 0.)]),
            (1, 100., 100., full[:-1]+[(nan, 100.)]),
            (1, 100., 100., full[:-1]+[(.0051, 100.)]),
            (1, 100., 100., full[:-1]+[(.001, inf)]),
        ):
            with self.subTest(side=side, entry=entry, close=close, last=payments[-1],
                              count=len(payments)), self.assertRaises(ValueError):
                confidence.label(side, entry, close, payments)

    def test_fit_uses_only_mature_labels_and_separates_abstentions(self):
        rows = [sample(181, 'BTC', 1, .012), sample(181, 'ETH', 1, 0.),
                sample(17, 'BTC', 0, .2), sample(3, 'BTC', 3, -.003),
                sample(2, 'BTC', 3, -.001)]
        result = confidence.fit(rows, CUTOFF)
        self.assertEqual(result['n'], 4)
        self.assertAlmostEqual(result['baseline'], 2/6)
        self.assertAlmostEqual(result['mean'], .002)
        self.assertEqual(len(result['bands']), 4)
        for band, (n, wins, total) in enumerate(((1, 1, .2), (2, 1, .012),
                                                 (0, 0, 0.), (2, 0, -.004))):
            estimate = result['bands'][band]
            self.assertEqual(estimate['n'], n)
            self.assertAlmostEqual(estimate['probability'], (wins+30*2/6)/(n+30))
            self.assertAlmostEqual(estimate['expectancy'], (total+30*.002)/(n+30))
        # Day -1's 24-hour target has not yet matured at the cutoff.
        for age in (182, 1, 0, -1):
            changed = confidence.fit(rows+[sample(age, 'BTC', 2, .9)], CUTOFF)
            self.assertEqual(changed, result)

    def test_no_active_observations_has_neutral_prior(self):
        for rows in ([], [sample(2, 'ETH', 0, .9)]):
            result = confidence.fit(rows, CUTOFF)
            self.assertEqual(result['n'], 0)
            self.assertEqual(result['baseline'], .5)
            self.assertEqual(result['mean'], 0.)
            for estimate in result['bands'][1:]:
                self.assertEqual(estimate['probability'], .5)
                self.assertEqual(estimate['expectancy'], 0.)

    def test_duplicate_or_invalid_observation_rejected(self):
        valid = sample(5, 'BTC', 3, .012)
        with self.assertRaises(ValueError):
            confidence.fit([valid, dict(valid, band=1, net=-.01)], CUTOFF)
        with self.assertRaises(ValueError):
            confidence.fit([valid], CUTOFF+1)
        for change in (dict(band=-1), dict(band=4), dict(net=nan), dict(net=inf),
                       dict(day=valid['day']+1), dict(coin='unknown')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                confidence.fit([dict(valid, **change)], CUTOFF)

    def test_reconstructed_direction_respects_weak_signal_and_recorded_side(self):
        fit = confidence.fit([sample(2, 'BTC', 3, .012)], CUTOFF)
        features = dict.fromkeys(EXPERTS, -.40)
        leg = dict(features=features, confidence=.40, fraction=-.1)
        model = dict(legs={'BTC': leg}, weights=[1/len(EXPERTS)]*len(EXPERTS))
        active = confidence.predict(model, 'BTC', fit)
        self.assertEqual((active['side'], active['band'], active['n']), (-1, 3, 1))
        self.assertTrue(active['eligible'])
        leg['fraction'] = 0.
        rounded = confidence.predict(model, 'BTC', fit)
        self.assertFalse(rounded['eligible'])
        self.assertEqual(rounded['band'], 0)
        leg['fraction'] = -.1
        for change in (dict(fraction=.1), dict(confidence=.42)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                confidence.predict(dict(model, legs={'BTC': dict(leg, **change)}), 'BTC', fit)
        leg.update(features=dict.fromkeys(EXPERTS, -.12), confidence=.12, fraction=0.)
        weak = confidence.predict(model, 'BTC', fit)
        self.assertEqual((weak['side'], weak['band']), (-1, 0))
        self.assertFalse(weak['eligible'])

    def test_brier_improvement_excludes_abstentions_and_reports_empty_groups(self):
        rows = [
            dict(band=3, eligible=True, probability=.8, baseline=.5,
                 expectancy=.02, win=1, net=.04),
            dict(band=1, eligible=False, probability=.4, baseline=.5,
                 expectancy=-.01, win=0, net=-.02),
            dict(band=0, eligible=False, probability=.9, baseline=.5,
                 expectancy=.2, win=0, net=-.3),
        ]
        scores = confidence.summary(rows)
        active = scores['active']
        self.assertEqual((active['n'], active['win_rate']), (2, .5))
        self.assertAlmostEqual(active['mean'], .01)
        self.assertAlmostEqual(active['brier'], .10)
        self.assertAlmostEqual(active['reference'], .25)
        self.assertAlmostEqual(active['improvement'], .15)
        self.assertEqual(scores['kept'], scores['bands'][3])
        self.assertEqual(scores['bands'][0]['mean'], -.3)
        self.assertIsNone(scores['bands'][2]['brier'])
