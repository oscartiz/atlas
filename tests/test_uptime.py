"""Account for wall time between actual paper observations on isolated ledgers."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from history import COINS, DAY, HOUR
import journal
import paper
from tests.test_paper import T, book, proposal
import uptime

MINUTE = 60000


class OperatingTime(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(journal.connect(root)))

    def tick(self,t,*,price=100.,weight=.15,rates=None,degraded=None):
        snap = book(t,price)
        snap['ETH']['decimals'] = 4
        paper.apply(self.db,t,proposal(t,weight),snap,{c:rates or {} for c in COINS},
                    None,0,degraded=degraded)

    def check_time(self,credited,*,healthy=True,at=None,recent=None,excluded=None):
        state = journal.read(self.db)
        before = self.db.total_changes
        end = state['last_ok']
        result = uptime.assess(self.db,end if at is None else at)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.total_changes,before)
        self.assertIs(result['eligible'],False)
        self.assertIs(result['healthy'],healthy)
        self.assertEqual(result['worker_ms'],state['covered'])
        self.assertEqual(result['credited_ms'],credited)
        self.assertEqual(result['recent_ms'],credited if recent is None else recent)
        self.assertEqual(sum(result['excluded_ms'].values()),end-state['started']-credited)
        if excluded is not None:
            self.assertEqual(result['excluded_ms'],excluded)

    def test_flat_observations_count_through_exact_freshness_limit(self):
        self.tick(T,weight=0.)
        self.check_time(0)
        self.tick(T+180000,weight=0.)
        self.tick(T+360001,weight=0.)
        self.tick(T+420001,weight=0.)
        self.assertEqual(journal.read(self.db)['gaps'],1)
        self.check_time(240000,excluded={'gap':180001})

    def test_trailing_window_clips_inside_an_interval_to_the_millisecond(self):
        self.tick(T,weight=0.)
        self.tick(T+MINUTE,weight=0.)
        # The gap earns nothing. Only the last millisecond of the first interval
        # and the last complete minute remain inside the trailing window.
        end = T+30*DAY+MINUTE-1
        self.tick(end-MINUTE,weight=0.)
        self.tick(end,weight=0.)
        self.check_time(2*MINUTE,recent=MINUTE+1)
        self.check_time(2*MINUTE,at=end+1,recent=MINUTE)

    def test_pending_funding_excludes_both_adjacent_intervals_after_catchup(self):
        hour = (T//HOUR+1)*HOUR
        self.tick(hour-MINUTE)
        self.tick(hour)
        self.assertEqual(len(journal.read(self.db)['obligations']),2)
        self.check_time(0,healthy=False)
        self.tick(hour+MINUTE,rates={hour:.0001})
        self.assertFalse(journal.read(self.db)['obligations'])
        self.tick(hour+2*MINUTE)
        self.assertEqual(journal.read(self.db)['covered'],2*MINUTE)
        self.check_time(MINUTE,excluded={'funding':2*MINUTE})

    def test_daily_stop_cannot_earn_time_until_two_clear_marks_after_utc_reset(self):
        midnight = (T//DAY+1)*DAY
        self.tick(midnight-3*MINUTE)
        self.tick(midnight-2*MINUTE,price=92.)
        self.tick(midnight-MINUTE,price=92.)
        self.assertTrue(journal.read(self.db)['a']['daily_stop'])
        self.check_time(0,healthy=False)
        self.tick(midnight,price=92.)
        self.assertFalse(journal.read(self.db)['a']['daily_stop'])
        self.tick(midnight+MINUTE,price=92.)
        self.assertEqual(journal.read(self.db)['covered'],4*MINUTE)
        self.check_time(MINUTE,excluded={'daily_loss':3*MINUTE})

    def test_drawdown_includes_neither_trigger_nor_rebound_interval(self):
        self.tick(T)
        self.tick(T+MINUTE,price=70.)
        self.tick(T+2*MINUTE)
        self.assertEqual(journal.read(self.db)['a']['halt'],'drawdown circuit breaker')
        self.check_time(0,healthy=False,excluded={'stop':2*MINUTE})

    def test_operator_release_requires_two_fresh_endpoints(self):
        self.tick(T)
        with patch('journal.now',return_value=T+1000):
            journal.stop(self.db)
        self.check_time(0,healthy=False,at=T+1000)
        self.tick(T+MINUTE)
        with patch('journal.now',return_value=T+MINUTE+1000):
            journal.stop(self.db,True)
        self.tick(T+2*MINUTE)
        self.tick(T+3*MINUTE)
        self.assertEqual(journal.read(self.db)['covered'],2*MINUTE)
        self.check_time(MINUTE,excluded={'stop':2*MINUTE})

    def test_feed_error_between_observations_and_degraded_forecast(self):
        self.tick(T)
        with patch('journal.now',return_value=T+1000):
            journal.error(self.db,TimeoutError('feed'))
        self.check_time(0,healthy=False,at=T+1000)
        self.tick(T+MINUTE)
        self.tick(T+2*MINUTE,degraded='Forecast unavailable')
        self.check_time(0,healthy=False)
        self.tick(T+3*MINUTE)
        self.tick(T+4*MINUTE)
        self.check_time(MINUTE,excluded={'feed':3*MINUTE})

    def test_staleness_and_clock_reversal_never_add_credit(self):
        self.tick(T)
        self.tick(T+MINUTE)
        self.check_time(MINUTE,at=T+MINUTE+180000)
        self.check_time(MINUTE,at=T+MINUTE+180001,healthy=False)
        with self.assertRaises(ValueError):
            uptime.assess(self.db,T+MINUTE-1)

    def test_refuses_corrupt_ledger_even_when_checkpoint_is_readable(self):
        self.tick(T)
        self.tick(T+MINUTE)
        with self.db:
            self.db.execute("UPDATE ledger SET message='changed' WHERE id=1")
        self.assertEqual(journal.read(self.db)['covered'],MINUTE)
        with self.assertRaises(ValueError):
            uptime.assess(self.db,T+MINUTE)
