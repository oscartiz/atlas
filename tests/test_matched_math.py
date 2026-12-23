"""Synthetic offline checkpoints from the actual registered scorer."""
from copy import deepcopy
import sqlite3
import unittest
from unittest.mock import patch

import cohort
from history import DAY, canonical, digest
from matched_math import verify


def fixture(p, days, interrupted=False):
    names = p['models'] + p['controls']
    primary, challenger = p['primary'], p['models'][0]
    evidence = {n: dict(equity=[], episodes=[], extra=0., flags=[]) for n in names}
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE ledger(id INTEGER PRIMARY KEY,t,kind,coin,body,hash)')

    def put(t, kind, body):
        db.execute('INSERT INTO ledger(t,kind,coin,body,hash) VALUES(?,?,?,?,?)',
                   (t, kind, 'BTC', canonical(body), digest([t, kind, body])))

    try:
        halted = [p['models'][3]]
        if interrupted:
            halted.append(p['controls'][1])
        for n in halted:
            evidence[n]['flags'].append('Risk halt')
        put(p['start'] + 1, 'shadow.model', dict(name=halted[0], data=dict(error=True)))
        evidence[halted[0]]['flags'].insert(0, 'Forecast unavailable')
        for d in range(days + 1):
            t = p['start'] + d * DAY
            net = {n: .0001 * (i + 1) * d + .003 * (d % 2) for i, n in enumerate(names)}
            net[primary] = .004 * d + .0001 * (d % 2)
            net[challenger] = .002 * d + .0008 * (d % 2)
            net[p['models'][1]] = net[p['controls'][0]]  # exact Sharpe and bound tie
            net[p['models'][4]] = -.01 * d
            net[p['models'][5]] = .01  # flat path starting away from $10k
            for name in names:
                evidence[name]['equity'].append(10_000 * (1 + net[name]))
            put(t - 60_000, 'mark', dict(policy=p['code'], shadow_net=net,
                covered=d * DAY, halted=halted if d == 1 else []))
            if d:
                for name in (primary, challenger):
                    for offset, qty, pnl in ((1, 1, 0.), (2, -1, 4.)):
                        fill = dict(qty=qty, realized=pnl, fee=.1, slippage=.1 * qty)
                        if name == primary:
                            put(t - DAY + offset, 'fill', fill)
                        else:
                            put(t - DAY + offset, 'shadow.fill', dict(name=name, data=fill))
                    evidence[name]['episodes'].append(3.8)
                    evidence[name]['extra'] += .3
        return cohort.checkpoint(db, p, p['start'] + days * DAY), evidence
    finally:
        db.close()


def seal(report):
    report['checksum'] = digest({k: v for k, v in report.items() if k != 'checksum'})
    return report


class MatchedMath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = cohort.protocol()
        cls.report, cls.evidence = fixture(cls.p, 90)
        cls.primary = cls.p['models'].index(cls.p['primary'])

    def test_full_registered_trial(self):
        self.assertEqual(self.p['bootstrap']['draws'], 12_000)
        self.assertTrue(self.report['rows'][self.primary]['eligible'])
        self.assertEqual(self.report['rows'][0]['failures'], ['No risk-adjusted lead'])
        self.assertIn('Drawdown limit reached', self.report['rows'][4]['failures'])
        self.assertIsNone(self.report['rows'][5]['sharpe'])
        with patch('cohort.lower_bound', side_effect=AssertionError('not independent')):
            check = verify(self.p, self.report, self.evidence)
        self.assertEqual((check['accounts'], check['bounds']), (10, 24))
        self.assertLess(check['max_error'], 1e-9)

    def test_interrupted_benchmark_blocks_winner(self):
        report, evidence = fixture(self.p, 90, interrupted=True)
        self.assertEqual(report['rows'][self.primary]['failures'], ['Control interrupted'])
        self.assertEqual(verify(self.p, report, evidence)['bounds'], 24)
        report['rows'][self.primary].update(eligible=True, failures=[])
        with self.assertRaises(ValueError):
            verify(self.p, seal(report), evidence)

    def test_partial_windows(self):
        for days in (1, 9, 10, 30, 89):
            with self.subTest(days=days):
                report, evidence = fixture(self.p, days)
                self.assertEqual(report['rows'][self.primary]['sharpe'] is None, days < 10)
                self.assertEqual(verify(self.p, report, evidence)['bounds'], 0)
                report['rows'][self.primary].update(eligible=True, failures=[])
                with self.assertRaises(ValueError):
                    verify(self.p, seal(report), evidence)

    def test_resealed_metrics_and_decisions(self):
        for index, field, value in (
            (-1, 'role', 'model'), (-1, 'eligible', True), (-1, 'trades', True),
            (-1, 'net', .125), (-1, 'sharpe', None), (0, 'failures', []),
            (3, 'failures', ['Risk halt']), (4, 'drawdown', .1), (5, 'sharpe', 0.),
            (self.primary, 'stress', .5), (self.primary, 'trades', 89),
            (self.primary, 'expectancy', 3.80001), (self.primary, 'eligible', False),
        ):
            with self.subTest(index=index, field=field):
                report = deepcopy(self.report)
                report['rows'][index][field] = value
                with self.assertRaises(ValueError):
                    verify(self.p, seal(report), self.evidence)

    def test_bounds_and_daily_vector(self):
        for control in ['Cash', *self.p['controls']]:
            report = deepcopy(self.report)
            report['rows'][self.primary]['adjusted_lower_daily'][control] += .000001
            with self.assertRaises(ValueError):
                verify(self.p, seal(report), self.evidence)
        report = deepcopy(self.report)
        report['rows'][-1]['daily'][0] += .000001
        with self.assertRaises(ValueError):
            verify(self.p, seal(report), self.evidence)

    def test_tolerance_cannot_move_thresholds(self):
        report = deepcopy(self.report)
        control = self.p['controls'][0]
        bounds = report['rows'][1]['adjusted_lower_daily']
        self.assertEqual(bounds[control], 0.)
        bounds[control] = 1e-15
        with self.assertRaisesRegex(ValueError, 'threshold'):
            verify(self.p, seal(report), self.evidence)
        report = deepcopy(self.report)
        report['rows'][1]['sharpe'] += 1e-13
        with self.assertRaisesRegex(ValueError, 'threshold'):
            verify(self.p, seal(report), self.evidence)

    def test_bad_checkpoint_or_protocol(self):
        for change in (dict(anchor=[1, 'bad']), dict(errors=['missing close']),
                       dict(days=89), dict(phase='observing'), dict(approved_for_trading=True),
                       dict(rows=self.report['rows'][1:]), dict(asof=self.p['start'])):
            with self.subTest(change=list(change)):
                with self.assertRaises(ValueError):
                    verify(self.p, seal(dict(self.report, **change)), self.evidence)
        altered = dict(self.p, bootstrap=dict(self.p['bootstrap'], draws=100))
        altered['id'] = digest({k: v for k, v in altered.items() if k != 'id'})
        with self.assertRaises(ValueError):
            verify(altered, seal(dict(self.report, id=altered['id'])), self.evidence)
        with self.assertRaises(ValueError):
            verify(self.p, dict(self.report, checksum='0' * 64), self.evidence)
        report = deepcopy(self.report)
        report['rows'][0]['net'] = float('nan')
        with self.assertRaises(ValueError):
            verify(self.p, report, self.evidence)

    def test_malformed_or_changed_evidence(self):
        for change in (dict(equity=[0.] * 91), dict(equity=[1.] * 90), dict(extra=-1),
                       dict(extra=float('inf')), dict(extra=True), dict(episodes=[float('nan')]),
                       dict(flags=['unexpected']), dict(flags=['Risk halt', 'Risk halt']),
                       dict(extra=2.), dict(episodes=[3.8])):
            with self.subTest(change=list(change)):
                evidence = deepcopy(self.evidence)
                evidence[self.p['primary']].update(change)
                with self.assertRaises(ValueError):
                    verify(self.p, self.report, evidence)
        with self.assertRaises(ValueError):
            verify(self.p, self.report, {})
