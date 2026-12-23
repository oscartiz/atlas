"""Lost acknowledgements must not let later polls replace a known order."""
from unittest import TestCase
from unittest.mock import patch

import gateway as g
from tests import test_reconciliation
from tests.test_gateway import NOW


class OrderIdentity(TestCase):
    def setUp(self):
        f = self.fixture = test_reconciliation.Reconciliation()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.venue = f.exchange

    def poll(self):
        # Reopen the same journal for every poll, as on a process restart.
        with self.fixture.session() as gw:
            return gw.reconcile('entry')

    def lost_open(self):
        self.venue.status = 'open'
        self.venue.fail = TimeoutError()
        self.assertEqual(self.fixture.send()['state'], 'uncertain')
        self.venue.fail = None
        self.assertEqual(self.poll()['state'], 'open')
        self.venue.status = 'unknown'
        self.assertEqual(self.poll()['state'], 'uncertain')
        self.venue.status = 'open'
        return self.venue.orders[0]

    def assert_blocked(self):
        with self.fixture.session() as gw:
            self.assertEqual(gw.pending(), ['entry'])
            with self.assertRaises(g.GuardError):
                gw.submit('replacement', 'BTC', '0.0004', valid_until_ms=NOW+10000,
                          reduce_only=False)
        self.assertFalse(self.venue.cancelled)
        self.assertEqual(len(self.venue.orders), 1)

    def test_changed_open_order_cannot_be_canceled_after_unknown_poll(self):
        order = self.lost_open()
        with patch.dict(order, oid=order['oid']+1), self.fixture.session() as gw:
            self.assertEqual(gw.cancel('entry')['state'], 'uncertain')
        self.assert_blocked()
        with self.fixture.session() as gw:
            self.assertEqual(gw.cancel('entry')['state'], 'canceled')
        self.assertEqual(self.venue.cancelled, [('BTC', order['cloid'])])

    def test_changed_creation_time_cannot_replace_known_order(self):
        order = self.lost_open()
        self.venue.status = 'canceled'
        with patch.dict(order, timestamp=NOW-1):
            self.assertEqual(self.poll()['state'], 'uncertain')
        self.assert_blocked()
        self.assertEqual(self.poll()['state'], 'canceled')

    def test_first_order_cannot_predate_account_preflight(self):
        self.venue.status = 'open'
        self.venue.fail = TimeoutError()
        self.assertEqual(self.fixture.send()['state'], 'uncertain')
        self.venue.fail = None
        order, = self.venue.orders
        with patch.dict(order, timestamp=NOW-1), self.fixture.session() as gw:
            self.assertEqual(gw.cancel('entry')['state'], 'uncertain')
            self.assertIsNone(gw.db.execute(
                "SELECT 1 FROM events WHERE kind IN ('order_seen','cancel_intent')").fetchone())
        self.assert_blocked()
        self.assertEqual(self.poll()['state'], 'open')
        with self.fixture.session() as gw:
            self.assertEqual(gw.cancel('entry')['state'], 'canceled')
        self.assertEqual(self.venue.cancelled, [('BTC', order['cloid'])])

    def test_missing_fills_still_pin_first_venue_identity(self):
        fill = self.fixture.delayed()
        order = self.venue.orders[0]
        self.venue.fills = []
        self.assertEqual(self.poll()['state'], 'uncertain')
        self.venue.status = 'unknown'
        self.assertEqual(self.poll()['state'], 'uncertain')
        self.venue.status = 'filled'
        # The replacement order, fill and position agree with one another.
        # Only the first status observation exposes the changed order ID.
        with patch.dict(order, oid=19):
            self.venue.fills = [dict(fill, oid=19)]
            self.assertEqual(self.poll()['state'], 'uncertain')
        self.assert_blocked()
        self.venue.fills = [fill]
        self.assertEqual(self.poll()['oid'], order['oid'])
        self.assertEqual(self.fixture.send()['state'], 'filled')
        self.assertEqual(len(self.venue.orders), 1)

    def test_interrupted_account_read_preserves_creation_time(self):
        self.fixture.delayed()
        order = self.venue.orders[0]
        with patch.object(self.venue, 'user_state', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.poll()
        original = self.venue.query_order_by_cloid

        def changed_creation(*args):
            reply = original(*args)
            reply['order']['statusTimestamp'] = NOW
            return reply

        with patch.object(self.venue, 'query_order_by_cloid', changed_creation), \
                patch.dict(order, timestamp=NOW-1):
            self.assertEqual(self.poll()['state'], 'uncertain')
        self.assert_blocked()
        self.assertEqual(self.poll()['state'], 'filled')

    def test_open_partial_cannot_lose_executed_quantity(self):
        self.venue.size = '0.0002'
        fill = self.fixture.delayed()
        order = self.venue.orders[0]
        self.venue.status = 'open'
        self.assertEqual(self.poll()['state'], 'open')
        self.venue.status = 'canceled'
        with patch.dict(order, sz='0.0003'), patch.dict(fill, sz='0.0001'), \
                patch.object(self.venue, 'position', '0.0001'):
            self.assertEqual(self.poll()['state'], 'uncertain')
        self.assert_blocked()
        settled = self.poll()
        self.assertEqual(settled['state'], 'partial')
        self.assertEqual(g.D(settled['qty']), g.D('0.0002'))

    def test_older_status_cannot_supersede_a_newer_open_observation(self):
        order = self.lost_open()
        original = self.venue.query_order_by_cloid
        changed = NOW+2
        self.venue.account_time = NOW+3

        def response(*args):
            reply = original(*args)
            reply['order']['statusTimestamp'] = changed
            return reply

        with patch.object(self.venue, 'query_order_by_cloid', response):
            self.assertEqual(self.poll()['oid'], order['oid'])
            changed = NOW+1
            self.venue.status = 'canceled'
            self.assertEqual(self.poll()['state'], 'uncertain')
            self.assert_blocked()
            changed = NOW+3
            self.assertEqual(self.poll()['state'], 'canceled')
