"""End-to-end synthetic close accounting. No network, signer, SDK or account."""
from contextlib import closing, redirect_stdout
from copy import deepcopy
from decimal import Decimal as D
import json
from io import StringIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import execution_audit
import gateway
from history import digest
import journal
import paper
import rehearsal
import supervisor
from tests.test_gateway import ACCOUNT, NOW, FakeExchange
from tests.test_paper import book, proposal


class Ledger(FakeExchange):
    """Independent cash balance with one hourly funding event and IOC responses."""

    def __init__(self, path, start):
        super().__init__(path)
        self.account_time = self.book_time = start
        self.payments = []
        self.ledger_changes = []
        self.venue = []
        self.adjustment = D(0)
        self.partial_exit = False
        self.corrupt_closed = False

    def user_state(self, owner):
        cash = D(500) + sum(D(f['closedPnl']) - D(f['fee']) for f in self.fills)
        cash += sum(D(f['delta']['usdc']) for f in self.payments)
        if self.fills and not D(self.position):
            cash += self.adjustment
        self.equity = str(cash)
        return super().user_state(owner)

    def set_expires_after(self, expiry):
        assert self.account_time < expiry <= self.account_time + 5000
        self.expiry = expiry

    def order(self, *args, **kw):
        self.account_time += 20
        self.size = '.0001' if self.partial_exit and len(self.orders) == 1 else None
        result = super().order(*args, **kw)
        f = self.fills[-1]
        f['crossed'] = True
        f['hash'] = '0x' + f"{f['oid']:064x}"
        if kw['reduce_only']:
            f['closedPnl'] = '0' if self.corrupt_closed else str(-100 * D(f['sz']))
        o = dict(self.orders[-1], orderType='Limit')
        self.venue.append(dict(order=o, status=self.status, statusTimestamp=self.account_time))
        return result

    def historical_orders(self, owner):
        assert owner == ACCOUNT
        return list(reversed(self.venue))

    def user_fills_by_time(self, owner, start, end=None, aggregate_by_time=False):
        assert owner == ACCOUNT and not aggregate_by_time
        return list(reversed(self.fills))

    def user_funding_history(self, owner, start, end):
        assert owner == ACCOUNT
        return self.payments

    def user_non_funding_ledger_updates(self, owner, start, end):
        assert owner == ACCOUNT
        return self.ledger_changes


class Settlement(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch('execution_guard.ROOT',self.root/'guards'))
        self.source = self.root/'paper.sqlite3'
        self.path = self.root/'rehearsal.sqlite3'
        self.start = NOW - 2000
        self.api = Ledger(self.path, self.start)
        self.stop_after_entry = True
        self.connect = self.enterContext(patch.object(gateway, '_connect', return_value=(self.api, str)))
        self.enterContext(patch.object(gateway, '_ms', side_effect=lambda: self.api.account_time))
        self.enterContext(patch.object(supervisor.time, 'sleep', side_effect=self.advance))
        self.enterContext(patch.object(supervisor.time, 'monotonic',
                                      side_effect=lambda: (self.api.account_time - self.start) / 1000))

    def advance(self, seconds):
        api = self.api
        api.account_time += int(1000 * seconds)
        api.book_time = api.account_time
        if api.account_time > NOW + 145_000:
            raise AssertionError('unbounded session')
        if api.account_time >= NOW and not api.payments and D(api.position):
            amount = -D(api.position)
            # The controller can now wake on the exact funding boundary.
            # Do not credit an observation that is still in the future.
            api.payments.append(dict(time=NOW, hash='0x'+'a'*64,
                                     delta=dict(type='funding', coin='BTC', szi=api.position,
                                                fundingRate='0.00002', usdc=str(amount))))
        if self.stop_after_entry:
            (self.root/'STOP_TESTNET').touch()

    def start_session(self, long=True):
        forecast = proposal(self.start, .15 if long else -.15)
        m = forecast['Example']
        del m['id']
        m['id'] = digest(m)[:16]
        with closing(journal.connect(self.root)) as db:
            paper.apply(db, self.start, forecast, book(self.start, 50000), {}, None, self.start)
        self.permit = rehearsal.Approval(ACCOUNT, self.start, m['id'], 'BTC',
                                         'long' if long else 'short', self.start + 20_000)
        return self.resume()

    def resume(self):
        result = supervisor.supervise(self.permit, self.source, self.path,
                                      consent=supervisor.CONSENT, controller_consent=rehearsal.CONSENT,
                                      gateway_consent=gateway.CONSENT)
        self.assertTrue(result['flat_confirmed'], result)
        return result['accounting']

    def report(self):
        return execution_audit.replay(self.path)['accounting']

    def test_partial_exit_and_hourly_funding(self):
        self.api.partial_exit = True
        result = self.start_session()
        self.assertEqual(result['state'], 'reconciled', result)
        self.assertEqual(result['fills'], 3)
        self.assertEqual(D(result['fees']), D('.03'))
        self.assertEqual(D(result['gross']), D('-.035'))
        self.assertEqual(D(result['funding']), D('-.00035'))
        self.assertEqual(D(result['net']), D('-.06535'))
        self.assertEqual(D(result['unexplained']), 0)
        self.connect.reset_mock()
        self.assertEqual(self.report(), result)
        self.connect.assert_not_called()

    def test_short_funding_credit(self):
        result = self.start_session(long=False)
        self.assertEqual(result['state'], 'reconciled', result)
        self.assertEqual(D(result['funding']), D('.00035'))
        self.assertEqual(D(result['net']), D('-.05465'))

    def test_one_micro_usdc_mismatch_is_not_assigned_to_funding(self):
        self.api.adjustment = D('.000001')
        result = self.start_session()
        self.assertEqual(result['state'], 'review_required')
        self.assertEqual(D(result['unexplained']), D('.000001'))
        self.assertEqual(D(result['funding']), D('-.00035'))
        self.assertEqual(self.report(), result)

    def test_cash_matching_bad_closed_pnl_fails_independent_notional_check(self):
        self.api.corrupt_closed = True
        result = self.start_session()
        self.assertEqual(result['state'], 'review_required')
        self.assertIn('realized', result['reason'])

    def test_history_timeout_after_flat_then_recovery_without_more_orders(self):
        with patch.object(self.api,'user_funding_history',side_effect=TimeoutError('private details')):
            self.assertEqual(self.start_session()['state'], 'review_required')
        self.assertEqual(self.report()['state'], 'review_required')
        self.assertNotIn(b'private details', self.path.read_bytes())
        self.assertEqual(self.resume()['state'], 'reconciled')
        self.assertEqual(self.report()['state'], 'reconciled')
        self.assertEqual(len(self.api.orders), 2)

    def test_unrelated_order_retained_if_later_funding_query_times_out(self):
        original = self.api.historical_orders
        def extra(owner):
            rows = original(owner)
            other = deepcopy(rows[0])
            other['order']['oid'] += 1
            return rows + [other]
        with patch.object(self.api,'historical_orders',side_effect=extra), patch.object(
                self.api,'user_funding_history',side_effect=TimeoutError):
            self.assertEqual(self.start_session()['state'], 'review_required')
        self.assertEqual(self.resume()['state'], 'review_required')
        self.assertEqual(self.report()['state'], 'review_required')
        self.assertEqual(len(self.api.orders), 2)

    def test_late_unrelated_activity_supersedes_success_after_restart(self):
        self.assertEqual(self.start_session()['state'], 'reconciled')
        self.api.ledger_changes = [dict(delta=dict(type='deposit', source='other account'))]
        self.assertEqual(self.resume()['state'], 'review_required')
        self.assertEqual(self.report()['state'], 'review_required')
        self.assertNotIn(b'other account', self.path.read_bytes())
        self.assertEqual(len(self.api.orders), 2)

    def test_disappearing_transfers_never_clear_review_on_restart(self):
        self.api.ledger_changes = [{'delta':{'type':t}} for t in ('deposit','withdraw')]
        self.assertEqual(self.start_session()['state'], 'review_required')
        self.api.ledger_changes.clear()
        self.assertEqual(self.resume()['state'], 'review_required')
        self.assertEqual(self.report()['state'], 'review_required')
        self.assertEqual(len(self.api.orders), 2)

    def test_unsupported_mode_during_hold_always_requires_review(self):
        # Keep the stop marker absent on this poll to exercise the holding check.
        self.stop_after_entry = False
        with patch.object(self.api, 'query_user_abstraction_state',
                          side_effect=['disabled', 'portfolioMargin', 'disabled']):
            self.assertEqual(self.start_session()['state'], 'review_required')
        self.assertEqual(execution_audit.replay(self.path)['halt'], 'unsupported account mode')
        self.assertEqual([o['reduceOnly'] for o in self.api.orders], [False, True])
        self.assertEqual(self.resume()['state'], 'review_required')

    def test_unsupported_closing_mode_survives_retry(self):
        with patch.object(self.api, 'query_user_abstraction_state',
                          side_effect=['disabled', 'unifiedAccount']):
            self.assertEqual(self.start_session()['state'], 'review_required')
        self.assertEqual(self.resume()['state'], 'review_required')
        self.assertEqual(self.report()['state'], 'review_required')

    def test_late_fill_can_complete_history_but_an_extra_fill_cannot_disappear(self):
        original = self.api.user_fills_by_time
        def missing(owner, start, end=None, aggregate_by_time=False):
            rows = original(owner, start, end, aggregate_by_time)
            return rows if end is None else rows[1:]
        with patch.object(self.api, 'user_fills_by_time', side_effect=missing):
            self.assertEqual(self.start_session()['state'], 'review_required')
        self.assertEqual(self.resume()['state'], 'reconciled')
        with patch.object(self.api, 'user_fills_by_time', return_value=self.api.fills * 2):
            self.assertEqual(self.resume()['state'], 'review_required')
        self.assertEqual(self.resume()['state'], 'review_required')
        self.assertEqual(self.report()['state'], 'review_required')
        self.assertEqual(len(self.api.orders), 2)

    def test_order_and_funding_records_checked_again_offline(self):
        self.assertEqual(self.start_session()['state'], 'reconciled')
        with closing(sqlite3.connect(self.path)) as db:
            row, = db.execute("SELECT detail FROM events WHERE kind='account_history'").fetchone()
            original = json.loads(row)
            changes = {
                'earlier window': lambda d: d.update(start=self.start-1),
                'wrong mode': lambda d: d.update(abstraction='portfolioMargin'),
                'missing order': lambda d: d['orders'].pop(),
                'different order': lambda d: d['orders'][0]['order'].update(cloid='wrong'),
                'status': lambda d: d['orders'][0].update(status='open'),
                'wrong residual': lambda d: d['orders'][0]['order'].update(sz='1'),
                'duplicate fill': lambda d: d['fills'].append(d['fills'][0]),
                'missing fill': lambda d: d['fills'].pop(),
                'other asset': lambda d: d['fills'][0].update(coin='ETH'),
                'wrong price': lambda d: d['fills'][0].update(px='50000'),
                'missing payment': lambda d: d['funding'].clear(),
                'duplicate payment': lambda d: d['funding'].append(d['funding'][0]),
                'wrong sign': lambda d: d['funding'][0]['delta'].update(fundingRate='-.00002'),
                'wrong size': lambda d: d['funding'][0]['delta'].update(szi='0'),
                'wrong coin': lambda d: d['funding'][0]['delta'].update(coin='ETH'),
                'overlap': lambda d: d['funding'][0].update(time=d['fills'][0]['time']),
                'out of bounds': lambda d: d['funding'][0].update(time=NOW-5000),
                'bad amount': lambda d: d['funding'][0]['delta'].update(usdc='NaN'),
                'unrelated update': lambda d: d.update(non_funding_updates=1),
            }
            for name, change in changes.items():
                record = deepcopy(original)
                change(record['evidence'])
                with self.subTest(case=name):
                    with db:
                        db.execute("UPDATE events SET detail=? WHERE kind='account_history'",
                                   (json.dumps(record),))
                    self.assertEqual(self.report()['state'], 'review_required')

    def test_incomplete_history_pages_block_reconciliation(self):
        for method, cap in (('historical_orders', 2000), ('user_funding_history', 500),
                            ('user_non_funding_ledger_updates', 500), ('user_fills_by_time', 500)):
            with self.subTest(method=method), patch.object(self.api, method, return_value=[{}]*cap):
                result = self.resume() if self.path.exists() else self.start_session()
                self.assertEqual(result['state'], 'review_required')
        self.assertEqual(len(self.api.orders), 2)

    def test_interrupted_evidence_capture_never_falls_back_to_previous_success(self):
        self.assertEqual(self.start_session()['state'], 'reconciled')
        with patch.object(self.api, 'historical_orders', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.resume()
        self.assertEqual(self.report()['state'], 'review_required')
        self.assertEqual(len(self.api.orders), 2)

    def test_offline_risk_budget_even_if_intent_and_event_both_changed(self):
        self.assertEqual(self.start_session()['state'], 'reconciled')
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""UPDATE intents SET plan=json_set(plan,'$.paper_fraction','0.001')
                          WHERE opening=1""")
            db.execute("""UPDATE events SET detail=json_set(detail,'$.paper_fraction','0.001')
                          WHERE kind='intent' AND ref=?""", (rehearsal.ENTRY,))
        with self.assertRaisesRegex(gateway.GuardError, 'risk limits'):
            self.report()

    def test_report_exit_codes_and_private_errors(self):
        def report_code(path):
            output = StringIO()
            with redirect_stdout(output):
                code = execution_audit.main([str(path)])
            self.assertTrue(json.loads(output.getvalue())['historical_only'])
            self.assertNotIn(ACCOUNT, output.getvalue())
            self.assertNotIn(str(path), output.getvalue())
            return code
        self.assertEqual(report_code(self.path), 2)
        self.assertFalse(self.path.exists())
        self.start_session()
        self.assertEqual(report_code(self.path), 0)
        self.api.ledger_changes = [{}]
        self.resume()
        self.assertEqual(report_code(self.path), 1)
