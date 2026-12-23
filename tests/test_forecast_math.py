"""Actual archived forecasts, historical prefixes and deliberate evidence damage."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import forecast_math as audit
from history import BAR, COINS, DAY, EVIDENCE, digest, load
import lab
import model


class ForecastMath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.history = load()
        cls.saved = {}
        for _, _, kind, _, _, raw, _, _ in load(EVIDENCE/'initial-paper.json.gz')['ledger']:
            if kind not in ('model', 'shadow.model'):
                continue
            row = json.loads(raw)
            if kind == 'shadow.model':
                row = row['data']
            if row['name'] in model.PRIORS:
                cls.saved[row['name']] = row
        cls.cutoff = cls.saved['Carry blend']['asof']

    def test_five_logged_models_without_production_solver_or_forecasts(self):
        self.assertEqual(set(self.saved), set(model.PRIORS))
        self.assertEqual(self.history['BTC'][-1]['t'] + BAR, self.cutoff)
        with patch.object(lab, 'forecasts', side_effect=AssertionError), \
             patch.object(model, 'features', side_effect=AssertionError), \
             patch.object(model, 'fit', side_effect=AssertionError), \
             patch.object(model, 'signals', side_effect=AssertionError):
            result = audit.verify(self.history, self.cutoff, self.saved)
        self.assertEqual((result['models'],result['legs'],result['values_checked']),(5,10,285))
        self.assertEqual(result['last_bar_open'], self.cutoff-BAR)
        self.assertEqual(result['latest_reward_end'], self.cutoff-DAY+BAR)
        self.assertEqual(result['reward_days'], 89)
        self.assertEqual(result['rows_per_fit'], 360)
        self.assertEqual(result['ridge_fits'], 90)
        self.assertLess(result['max_abs_error'], 1e-12)
        self.assertEqual(result['max_abs_error'], max(result['max_errors'].values()))
        self.assertEqual(json.loads(json.dumps(result,allow_nan=False)),result)

    def test_physical_prefix_only_across_historical_days(self):
        for day in (390, 600, 799):
            with self.subTest(day=day):
                stop = day*6
                cutoff = self.history['BTC'][stop]['t']
                live = {c: self.history[c][:stop+1] for c in COINS}
                predictions = lab.forecasts(live, 'Carry blend')
                subset = {n:predictions[n] for n in ('Balanced','Ridge blend')}
                prefix = {c:live[c][:-1] for c in COINS}
                expected = audit.verify(prefix, cutoff, subset)
                self.assertEqual(expected['models'], 2)
                self.assertEqual(audit.verify(self.history, cutoff, subset), expected)
                # Even the 00:00 to 04:00 embargo candle must be inaccessible.
                poisoned = {c:prefix[c]+[None, {'t':-1, 'c':float('nan')}] for c in COINS}
                self.assertEqual(audit.verify(poisoned, cutoff, subset), expected)

    def test_rehashed_forgery_still_rejected(self):
        for field in ('weights','beta','reward','confidence','regime','reason','fraction',
                      'x','ridge','carry','vol','trend','relative','pullback','version'):
            with self.subTest(field=field):
                f = deepcopy(self.saved['Carry blend'])
                leg = f['legs']['ETH']
                if field == 'version':
                    f['version'] = 'atlas-altered'
                elif field in ('weights','reward','beta'):
                    f[field][0] += 1e-5
                    f[field][1] -= 1e-5
                elif field in ('regime','reason'):
                    leg[field] += ' changed'
                elif field == 'fraction':
                    leg[field] += 1e-15
                elif field == 'confidence':
                    leg[field] += 1e-5
                elif field == 'x':
                    leg['features']['x'][10] += 1e-5
                else:
                    leg['features'][field] += 1e-5
                del f['id']
                f['id'] = digest(f)[:16]
                with self.assertRaises(ValueError):
                    audit.verify(self.history, self.cutoff, {'Carry blend': f})

    def test_metadata_schema_and_nonfinite_values(self):
        original = self.saved['Balanced']
        bad = dict(original, id='b'*16)
        malformed = dict(original, beta=[float('nan')]*11)
        for cutoff, forecasts in (
            (self.cutoff,None), (self.cutoff,{}), (self.cutoff,{'Cash':original}),
            (self.cutoff,{'Balanced':bad}), (self.cutoff,{'Balanced':malformed}),
            (self.cutoff,{'Carry blend':original}), (self.cutoff+1,self.saved),
            (self.cutoff-DAY,self.saved), (self.cutoff+DAY,self.saved),
            (self.history['BTC'][0]['t']+389*DAY,self.saved)
        ):
            with self.assertRaises(ValueError):
                audit.verify(self.history,cutoff,forecasts)

    def test_changed_or_missing_pre_cutoff_evidence(self):
        rows = self.history['BTC']
        last = rows[-1]
        for change in (dict(t=last['t']-BAR), dict(v=False), dict(c=last['h']+1.),
                       dict(rates=[]), dict(rates=[float('inf')]*4),
                       dict(rates=[*last['rates'][:3],.000499])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                altered = dict(self.history,BTC=rows[:-1]+[dict(last,**change)])
                audit.verify(altered,self.cutoff,self.saved)
        for data in ({'ETH':self.history['ETH']}, dict(self.history,BTC=rows[:-1]),
                     dict(self.history,BTC=rows[:1]+rows[2:])):
            with self.assertRaises(ValueError):
                audit.verify(data,self.cutoff,self.saved)
