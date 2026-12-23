"""Offline replay of witnessed hold checks and tampered copies of the same evidence."""
from contextlib import closing
import json
import sqlite3
import unittest

import execution_audit
import gateway as gw
import rehearsal
from tests.test_gateway import NOW
from tests.test_margin_hold import account


class HoldAudit(unittest.TestCase):
    def test_counts_only_eligible_checks_through_signal_expiry(self):
        with account() as f:
            self.assertEqual(f.tick()['state'], 'filled')
            self.assertEqual(execution_audit.replay(f.target)['hold_checks'], 0)
            for elapsed in (5000, 90000):
                f.advance(elapsed)
                self.assertEqual(f.tick()['state'], 'holding')
            f.advance(90001)
            self.assertEqual(f.tick()['state'], 'filled')
            self.assertEqual(f.tick()['state'], 'flat')
            f.connect.reset_mock()
            result = execution_audit.replay(f.target, check_guard=True)
            f.connect.assert_not_called()
            self.assertEqual(result['hold_checks'], 2)
            self.assertEqual(result['halt'], 'paper veto')
            self.assertFalse(result['host_guard']['awaiting_flat_observation'])

    def test_check_must_match_entry_position_poll_and_clocks(self):
        with account() as f:
            f.tick()
            f.advance(90000)
            self.assertEqual(f.tick()['state'], 'holding')
            with closing(sqlite3.connect(f.target)) as db:
                original, = db.execute("SELECT detail FROM events WHERE kind='hold_check'").fetchone()
                # Each edit starts from the clean event and leaves the other evidence intact.
                for field, value in (('model', 'f'*16), ('fraction', '0.10'),
                                     ('position', '-0.00035'), ('entry_ms', NOW+1),
                                     ('account_ms', NOW+89999), ('paper_ms', NOW+90001),
                                     ('book.time', NOW+79999), ('book.time', NOW+91001)):
                    with self.subTest(field=field, value=value):
                        with db:
                            db.execute("UPDATE events SET detail=json_set(?,?,?) WHERE kind='hold_check'",
                                       (original, '$.'+field, value))
                        with self.assertRaises(gw.GuardError):
                            execution_audit.replay(f.target)

    def test_fresh_book_or_signal_cannot_regress_between_holds(self):
        with account() as f:
            f.tick()
            f.advance(5000)
            f.new_signal(t=NOW+5000)
            self.assertEqual(f.tick()['state'], 'holding')
            f.advance(6000)
            self.assertEqual(f.tick()['state'], 'holding')
            self.assertEqual(execution_audit.replay(f.target, check_guard=True)['hold_checks'], 2)
            with closing(sqlite3.connect(f.target)) as db:
                last, original = db.execute("SELECT id,detail FROM events WHERE kind='hold_check' "
                                            "ORDER BY id DESC LIMIT 1").fetchone()
                for field in ('book.time', 'paper_ms'):
                    with self.subTest(field=field):
                        with db:
                            db.execute("UPDATE events SET detail=json_set(?,?,?) WHERE id=?",
                                       (original, '$.'+field, NOW+4999, last))
                        with self.assertRaises(gw.GuardError):
                            execution_audit.replay(f.target)

    def test_valid_depth_can_still_exceed_either_hold_cap(self):
        # At a $60k ask the two positions are worth $17.40 and $21 respectively.
        # Only the first exceeds 5% of equity. Only the second exceeds $20.
        for equity in ('300', '500'):
            with self.subTest(equity=equity), account(equity) as f:
                f.tick()
                self.assertEqual(f.tick()['state'], 'holding')
                with closing(sqlite3.connect(f.target)) as db, db:
                    raw, = db.execute("SELECT detail FROM events WHERE kind='hold_check'").fetchone()
                    check = json.loads(raw)
                    f.sdk.bid, f.sdk.ask = '59999', '60000'
                    check['book'] = f.sdk.l2_snapshot('BTC')
                    db.execute("UPDATE events SET detail=? WHERE kind='hold_check'", (json.dumps(check),))
                with self.assertRaises(gw.GuardError):
                    execution_audit.replay(f.target)

    def test_each_check_needs_its_own_poll_before_the_stop(self):
        for change in ('wrong stage', 'duplicate', 'after stop'):
            with self.subTest(change=change), account() as f:
                f.tick()
                self.assertEqual(f.tick()['state'], 'holding')
                if change == 'after stop':
                    rehearsal._persist_exit(f.permit, f.source.resolve(), f.target.resolve(), 'operator stop')
                with closing(sqlite3.connect(f.target)) as db, db:
                    check, = db.execute("SELECT id FROM events WHERE kind='hold_check'").fetchone()
                    if change == 'wrong stage':
                        db.execute("UPDATE events SET detail=json_set(detail,'$.stage','preflight') "
                                   "WHERE id=?", (check-1,))
                    else:
                        # After a stop even a complete copy of the valid poll and check is unsafe.
                        first = check-1 if change == 'after stop' else check
                        db.execute("INSERT INTO events(ts,ref,kind,detail) "
                                   "SELECT ts,ref,kind,detail FROM events WHERE id BETWEEN ? AND ? "
                                   "ORDER BY id", (first, check))
                with self.assertRaises(gw.GuardError):
                    execution_audit.replay(f.target)
