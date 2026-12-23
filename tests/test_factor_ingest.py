"""Synthetic universe selection and hourly funding coverage for the hedge study."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import factor_data as data
from history import BAR, DAY, HOUR, canonical, digest, save


class TurnoverScreen(TestCase):
    def setUp(self):
        # Reverse insertion order so a stable sort alone cannot break slot ties.
        self.roster = {c:(i % 4, 50+i) for i,c in reversed(list(enumerate('ABCDEFGHIJ')))}
        self.enterContext(patch.object(data, 'candidates', return_value=self.roster))
        self.rows = {c:[dict(t=data.RANK_START+i*DAY, c='2', v='3') for i in range(28)]
                     for c in self.roster}

    def test_complete_days_then_exact_turnover_then_slot_determine_assets_and_lots(self):
        self.rows['J'].pop()
        self.rows['J'][0]['v'] = '1000000'
        self.rows['I'][0]['c'] = '2.00000000000000001'
        self.rows['A'][0].update(c='1', v='6')
        path = Path(self.enterContext(TemporaryDirectory()))/'screen.gz'
        self.enterContext(patch.object(data, 'VOLUME', path))
        self.enterContext(patch.object(data, 'registered', return_value=dict(id='plan', t=10)))
        screen = dict(started=10, ended=20, plan='plan', rows=self.rows)
        save(path, screen)
        result = data.selection()
        self.assertEqual(result['assets'], list('IABCDEFG'))
        self.assertEqual(result['lots'], dict(BTC=5,I=0,A=0,B=1,C=2,D=3,E=0,F=1,G=2))
        self.assertEqual(result['ranking'][0]['turnover'], '168.00000000000000003')
        self.assertEqual(result['ranking'][-1]['days'], 27)
        for change in (dict(started=9), dict(ended=9), dict(plan='different')):
            save(path, dict(screen, **change))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'invalid screen'):
                data.selection()

    def test_missing_instrument_or_too_few_complete_histories_blocks_selection(self):
        with self.assertRaisesRegex(ValueError, 'universe'):
            data.rank({k:v for k,v in self.rows.items() if k != 'J'})
        for coin in 'HIJ':
            self.rows[coin].pop()
        with self.assertRaisesRegex(ValueError, 'too few complete'):
            data.rank(self.rows)

    def test_invalid_day_or_value_rejected_even_for_low_ranked_market(self):
        t = data.RANK_START
        for bad in (dict(t=t-DAY), dict(t=t+1), dict(t=t+DAY), dict(t=data.RANK_END),
                    dict(c='NaN'), dict(c=0), dict(v='Infinity'), dict(v=-1)):
            with self.subTest(bad=bad), patch.dict(self.rows['J'][0],bad):
                with self.assertRaisesRegex(ValueError, 'invalid screening'):
                    data.rank(self.rows)


class SettlementCoverage(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        plan = dict(id='fixture', t=1, selection=dict(assets=['X']))
        with patch.object(data, 'selected', return_value=plan):
            self.reader = data.backend()
        self.reader.past = SimpleNamespace(START=0, RATES=0, TEST=BAR, END=2*BAR)
        self.reader.WIRE, self.reader.COVERAGE = root/'wire.gz', root/'coverage.json'
        self.enterContext(patch.object(data, 'backend', return_value=self.reader))
        self.bars = dict(X=[dict(t=t, o=3, h=4, l=1, c=2, v=0) for t in (0,BAR)])
        self.rates = dict(X=[dict(coin='X', time=i*HOUR, fundingRate='.005') for i in range(1,9)])

    def read(self):
        raw = dict(plan='fixture', started=2, frozen=3, candles=self.bars, rates=self.rates)
        info = self.reader.examine(self.bars, self.rates)
        save(self.reader.WIRE, raw)
        self.reader.COVERAGE.write_text(canonical(dict(info, payload=digest(raw), plan='fixture')))
        return data.read()

    def test_absolute_clock_skew_at_and_beyond_five_minutes(self):
        for lag in (300000, -300000, 300001, -300001):
            with self.subTest(lag=lag):
                self.rates['X'][3]['time'] = BAR+lag
                raw, status = self.read()
                self.assertTrue(status['complete'])
                self.assertEqual(status['valid'], abs(lag)<=300000)
                self.assertEqual(status['assets']['X']['max_lag_ms'], abs(lag))
                self.assertEqual(raw['rates']['X'][3]['time'], BAR+lag)

    def test_conflicts_preserve_wire_values_and_block_inference_on_complete_grid(self):
        for sign in ('','-'):
            with self.subTest(sign=sign):
                event = self.rates['X'][3]
                event.update(time=BAR+79, fundingRate=sign+'.005000000000000001')
                raw, status = self.read()
                self.assertTrue(status['complete'])
                self.assertFalse(status['valid'])
                self.assertEqual(status['conflicts'], [dict(coin='X', hour=BAR, reported=event)])
                self.assertEqual(raw['rates'], self.rates)

    def test_missing_final_bar_and_settlement_remain_missing(self):
        self.bars['X'].pop()
        self.rates['X'].pop()
        _, status = self.read()
        self.assertFalse(status['complete'] or status['valid'])
        x = status['assets']['X']
        self.assertEqual((x['missing_candles'],x['last_missing_bar']), (1,BAR))
        self.assertEqual((x['missing_rates'],x['last_missing_rate']), (1,2*BAR))

    def test_invalid_settlements_and_post_publication_edits_fail_closed(self):
        for bad in (dict(time=0), dict(time=2*HOUR-1), dict(coin='Y'), dict(fundingRate='NaN')):
            with self.subTest(bad=bad), patch.dict(self.rates['X'][0],bad):
                with self.assertRaisesRegex(ValueError, 'Invalid scheduled event'):
                    self.read()
        raw, _ = self.read()
        raw['rates']['X'][0]['fundingRate'] = '.004'
        save(self.reader.WIRE, raw)
        with self.assertRaisesRegex(ValueError, 'Changed archive'):
            data.read()
