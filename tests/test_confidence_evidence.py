"""Independent recomputation from the original signal traces and hourly tape."""
import json
from math import fsum
from unittest import TestCase

from history import BAR, DAY, EVIDENCE, HOUR, ROOT, digest, load


def read(name):
    return json.loads((EVIDENCE/(name+'.json')).read_text())


class SignalEvidence(TestCase):
    def test_both_assets_every_day_reconcile_to_original_clock_and_cash(self):
        result = read('confidence-result')
        scored = load(EVIDENCE/'confidence-trace.json.gz')
        self.assertEqual(digest(scored),result['trace'])
        original = load()
        hourly = load(EVIDENCE/'hourly.json.gz')
        transfer = load(EVIDENCE/'transfer-prices.json.gz')
        for coin,rows in transfer.items():
            original[coin],hourly[coin] = rows['history'],rows['hourly']
        quotes = {s:{q['t']:q for q in tape} for s,tape in hourly.items()}
        funding = {s:{q['t']+(i+1)*HOUR:r for q in tape for i,r in enumerate(q['rates'])}
                   for s,tape in original.items()}
        outcomes = 0
        for pair,source in [('BTC/ETH','hourly-trace'),('SOL/XRP','transfer-trace')]:
            trace = load(EVIDENCE/(source+'.json.gz'))
            plans = {e['t']:e['model'] for e in trace
                     if e['action']=='decision' and e['t']%DAY==BAR}
            expected = [(d,s) for d in range(result['start'],result['end']-DAY,DAY)
                        for s in pair.split('/')]
            self.assertEqual([(x['day'],x['coin']) for x in scored[pair]],expected)
            for item in scored[pair]:
                t,s = item['day']+BAR,item['coin']
                forecast = plans[t]
                leg = forecast['legs'][s]
                self.assertEqual(item['fraction'],leg['fraction'])
                self.assertEqual(item['score'],leg['confidence'])
                direction = fsum(w*leg['features'][k] for k,w in zip(
                    ['trend','relative','carry','pullback','ridge'],forecast['weights'],strict=True))
                side = 1 if direction>0 else -1
                self.assertEqual(item['side'],side)
                raw_in = quotes[s][t]['o']
                entry = raw_in*(1+side*.00030)
                exit = quotes[s][t+23*HOUR]['c']*(1-side*.00030)
                carry = -side*fsum(funding[s][h]*quotes[s][h-HOUR]['c']
                                   for h in range(t+HOUR,t+DAY+1,HOUR))
                pnl = (side*(exit-entry)-.00045*(entry+exit)+carry)/raw_in
                self.assertAlmostEqual(item['net'],pnl,places=13)
                self.assertEqual(item['win'],int(pnl>0))
                self.assertEqual(item['eligible'],bool(leg['fraction'] and item['probability']>.5
                                                        and item['expectancy']>0))
                outcomes += 1
        self.assertEqual(outcomes,636)

    def test_enrollment_precedes_first_forecast_and_matches_original_ledger(self):
        evidence = read('confidence-enrollment')
        entry,receipt = evidence['enrolled'],evidence['receipt']
        for obj in entry,receipt:
            self.assertEqual(obj['id'],digest({k:v for k,v in obj.items() if k!='id'}))
        self.assertEqual(receipt['record'],entry['id'])
        self.assertLessEqual(entry['created'],receipt['published'])
        self.assertLess(receipt['published'],read('confidence-seed')['start'])
        self.assertEqual(entry['seed'],read('confidence-seed')['id'])
        self.assertEqual(entry['observer'],digest((ROOT/'confidence_forward.py').read_text()))
        self.assertEqual(entry['trial'],load(EVIDENCE/'initial-paper.json.gz')['ledger'][0][7])
