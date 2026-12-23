"""Synthetic depth, print and deadline cases for the independent queue reader."""
from copy import deepcopy
from decimal import Decimal
from unittest import TestCase

from queue_check import verify
import queue_model as model

T = 1_800_000_000_000
PLAN = {'start': T}


def quote(venue, levels, received=None, coin='BTC'):
    return [T+(venue if received is None else received), 'q', coin, T+venue, *levels]


def trade(venue, side, price, size, tid, received=None, coin='BTC'):
    return [T+(venue if received is None else received), 'p', coin, T+venue, side, price, size, tid]


def tape():
    beginning = ['46000', '0.1', '46002', '0.2']
    arrival = ['46000', '0.0005', '46002', '0.001']
    fallback = ['46003', '0.00155', '46004', '0.0005']
    events = [quote(-1500, beginning), quote(-1, arrival, 1),
              quote(399, beginning), quote(400, arrival),
              trade(400, 'A', '46000', '1', 1),
              trade(401, 'A', '45999', '0.0008', 2),
              trade(900, 'B', '46002', '0.0006', 3),
              trade(900, 'B', '46003', '0.0002', 4),
              trade(2000, 'A', '46001', '1', 5),
              trade(2000, 'B', '46001', '1', 6),
              trade(3400, 'A', '46000', '0.0009', 7),
              trade(3800, 'A', '46000', '1', 8),
              quote(4799, beginning), quote(4800, fallback)]
    return {'sessions': [dict(start=T-1500, end=T+9000, events=events)]}


def fixture():
    raw = tape()
    events = raw['sessions'][0]['events']
    rows = []
    for i in range(48):
        for coin in ('BTC', 'ETH'):
            for side in ('buy', 'sell'):
                rows.append(dict(t=T+i*10000, coin=coin, side=side,
                                 reason='session' if i else 'initial'))
    fields = ('maker', 'taker', 'left', 'fees', 'cost')
    for row, at, late, paths in (
        (rows[0], '0.0009', '0.0009', [
            '0 .001 .001 .0207009 .0217009',
            '.0008 .0005 .0007 .0158709 .0165709',
            '.0012 .0005 .0003 .0186309 .0189309',
            '.0017 .0003 0 .01794054 .01714054']),
        (rows[1], '0.0006', '0', [
            '0 .0005 .0015 .01035 .01085',
            '.0002 .00155 .00025 .0334671525 .0301671525',
            '.0002 .00155 .00025 .0334671525 .0301671525',
            '.0008 .0012 0 .03036186 .02716186'])):
        row.update(reason=None, initial=events[0], arrival=events[3], fallback=events[-1],
                   joined=True, at=at, late=late, through='0.0008' if row is rows[0] else '0.0002',
                   paths={name: dict(zip(fields, values.split(), strict=True))
                          for name, values in zip(('Cross','Through','Queue','Front'), paths, strict=True)})
    return raw, deepcopy(rows)


class IndependentReplay(TestCase):
    def test_manual_cash_and_print_windows(self):
        raw, expected = fixture()
        counts = dict(rows=192, slots=48, skipped=190, valid=2, joined=2, paths=8)
        self.assertEqual(verify(raw, PLAN, expected), counts)
        self.assertEqual(verify(raw, PLAN, model.replay(raw, PLAN)), counts)

    def test_every_field_including_partial_cost_is_bound(self):
        raw, rows = fixture()
        for side in (0, 1):
            for name, path in rows[side]['paths'].items():
                for field in path:
                    with self.subTest(side=side, path=name, field=field):
                        changed = deepcopy(rows)
                        changed[side]['paths'][name][field] = str(Decimal(path[field])+Decimal('1e-18'))
                        with self.assertRaises(ValueError):
                            verify(raw, PLAN, changed)
        for key, value in [('at', '0'), ('through', 'NaN'), ('late', '0'), ('joined', 1),
                           ('unexpected', 0), ('arrival', rows[0]['initial']), ('t', T+1)]:
            with self.subTest(field=key):
                changed = deepcopy(rows)
                changed[0][key] = value
                with self.assertRaises(ValueError):
                    verify(raw, PLAN, changed)

    def test_skip_reasons_and_event_order(self):
        raw, rows = fixture()
        for malformed in (rows[:-1], rows[::-1], rows[:2]+[dict(rows[2], paths={})]+rows[3:],
                          rows[:2]+[dict(rows[2], reason='session')]+rows[3:]):
            with self.assertRaises(ValueError):
                verify(raw, PLAN, malformed)
        for i in (0, 4):
            broken = deepcopy(raw)
            e = broken['sessions'][0]['events']
            e.insert(i, e[i])
            with self.assertRaises(ValueError):
                verify(broken, PLAN, rows)

    def test_decision_needs_one_continuous_session(self):
        raw, rows = fixture()
        first = raw['sessions'][0]
        first['end'] = T+8999
        raw['sessions'].append(dict(start=T+9000, end=T+9200, events=[]))
        with self.assertRaises(ValueError):
            verify(raw, PLAN, rows)
        results = model.replay(raw, PLAN)
        self.assertTrue(all(r['reason']=='session' for r in results))
        self.assertEqual(verify(raw, PLAN, results)['valid'], 0)

    def test_arrival_and_fallback_use_receipt_as_well_as_venue_time(self):
        b = ['46000', '1', '46002', '1']
        raw = tape()
        for delay1, delay2, reason in ((1500,1500,None),(1501,1500,'arrival'),(1500,1501,'fallback')):
            # The second quote arrives no more than 1500 ms after venue time.
            # Its receipt can still fall one millisecond beyond the route deadline.
            events = [quote(0,b), quote(401,b,400+delay1), quote(4802,b,4801+delay2)]
            raw['sessions'][0]['events'] = events
            rows = model.replay(raw, PLAN)
            self.assertEqual(rows[0]['reason'],reason)
            verify(raw, PLAN, rows)
            rows[0]['reason']='initial'
            with self.assertRaises(ValueError):
                verify(raw, PLAN, rows)

    def test_changed_price_no_post_and_exact_five_bp_collar(self):
        raw = tape()
        initial = ['1990','1','2000','1']
        arrival = ['1991','1','2001','1']
        fallback = ['1991','1','2001.1','1']
        raw['sessions'][0]['events'] = [
            quote(0, initial, coin='ETH'), quote(400, arrival, coin='ETH'),
            trade(500,'A','1989','1',3,coin='ETH'), quote(4800,fallback,coin='ETH')]
        rows = model.replay(raw, PLAN)
        buy = rows[2]
        self.assertIs(buy['joined'], False)
        self.assertEqual(Decimal(buy['through']),0)
        self.assertEqual(Decimal(buy['paths']['Cross']['left']),0)
        for name in ('Front','Queue','Through'):
            self.assertEqual(Decimal(buy['paths'][name]['left']),Decimal('0.06'))
            self.assertEqual(Decimal(buy['paths'][name]['cost']),0)
        self.assertEqual(verify(raw,PLAN,rows)['joined'],0)

    def test_unobserved_clearance_and_stale_opportunities(self):
        raw = tape()
        b = ['46000', '1', '46002', '1']
        events = [quote(-1501, b, -1500), quote(1, b, 0), quote(400,b), quote(4800,b)]
        raw['sessions'][0]['events'] = events
        rows = model.replay(raw, PLAN)
        self.assertEqual(rows[0]['reason'], 'initial')
        self.assertEqual(verify(raw,PLAN,rows)['skipped'],192)
        for delta in (-401,1501):
            with self.subTest(delta=delta):
                bad = deepcopy(raw)
                bad['sessions'][0]['events'].append(quote(6500,b,6500+delta))
                with self.assertRaises(ValueError):
                    verify(bad,PLAN,rows)

    def test_full_48_decisions_with_a_capped_maker_and_partial_sell(self):
        events = []
        for i in range(48):
            t = i*10000
            for dt in (0,400,700,4800):
                for coin, mid in [('BTC',46000),('ETH',1600)]:
                    if dt == 700:
                        events.append(trade(t+dt,'A',str(mid-1),'1',1,coin=coin))
                    else:
                        levels = [str(mid),'0.001',str(mid+1),'1']
                        events.append(quote(t+dt,levels,coin=coin))
        raw = dict(sessions=[dict(start=T-2000,end=T+480000,events=events)])
        rows = model.replay(raw, PLAN)
        self.assertEqual(verify(raw,PLAN,rows), dict(slots=48,rows=192,valid=192,
                                                   skipped=0,joined=192,paths=768))
        self.assertEqual(Decimal(rows[-2]['paths']['Queue']['maker']),Decimal('.06'))
        self.assertEqual(Decimal(rows[-1]['paths']['Queue']['left']),Decimal('.059'))
