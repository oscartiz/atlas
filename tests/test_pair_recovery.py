"""Durability and causal ordering of the independent HYPE observer."""
from contextlib import closing
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from history import DAY,HOUR,BAR
import pair_forward as f
import pair_recovery as r
from tests.test_pair_forward import books,POINT,T


class TwoPhase(TestCase):
    def setUp(self):
        self.path=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(f.connect(self.path)))
        self.n=f.strategy.MODEL

    def restart(self):
        self.db.close()
        self.db=self.enterContext(closing(f.connect(self.path)))

    def current(self):
        return f.last(self.db)[0]

    def start(self,t=T,q=None,veto=None,point=POINT,rates=None):
        q=q or books(t)
        return r.commit(self.db,'prepare',point=point,t=t-2300,
                        perp=q['initial'],spot=q['spot'],rates=rates or [],veto=veto)

    def finish(self,t=T,q=None,veto=None):
        state=r.commit(self.db,'complete',perp=(q or books(t))['later'],t=t,veto=veto)
        return state['books'][self.n]

    def recover(self,t=T+60000,quote=None):
        q=quote or books(t)['spot']
        with patch.object(r,'now',return_value=t),patch.object(r,'read',return_value=q) as read:
            r.recover(self.db)
        return read

    def test_commit_and_reopen_between_quotes(self):
        self.start()
        self.restart()
        a=self.current()['books'][self.n]
        self.assertEqual((a['long'],a['short'],a['fills']),(1700,0,1))
        self.assertEqual(self.finish()['fills'],2)
        self.assertEqual(f.replay(self.db)['records'],2)

    def test_abrupt_process_exit_between_live_poll_stages(self):
        # Exit without Python cleanup exactly when the delayed book is requested.
        script="""
import os,sys
from pathlib import Path
from unittest.mock import patch
import pair_forward as f, pair_recovery as r
from tests.test_pair_forward import T,POINT,books
q=books(T)
def feed(asset):
    if feed_mock.call_count==3:
        os._exit(17)
    return q['initial' if asset==f.PERP else 'spot']
with patch.object(r,'read',side_effect=feed) as feed_mock, patch.object(r,'now',return_value=T), \\
     patch.object(r.time,'sleep'), patch.object(f,'primary_veto',return_value=None), \\
     patch.object(f,'forecast',return_value=POINT):
    f.run(Path(sys.argv[1]),'observe')
"""
        result=subprocess.run([sys.executable,'-B','-c',script,str(self.path)],timeout=10,
                              cwd=Path(f.__file__).parent,capture_output=True)
        self.assertEqual(result.returncode,17,result.stderr)
        self.restart()
        self.assertEqual(self.current()['books'][self.n]['long'],1700)
        self.assertEqual(self.current()['books'][self.n]['short'],0)
        self.recover()
        self.assertEqual(self.current()['books'][self.n]['long'],0)
        self.assertEqual(f.replay(self.db)['records'],3)

    def test_daily_exit_survives_midnight_without_exit_depth(self):
        day=T//DAY*DAY+DAY
        self.start(day+60000)
        self.finish(day+60000)
        t=day+DAY-60000
        q=books(t,100,101)
        q['initial']=books(t,101)['initial']
        q['spot']['bids'][0][1]=.001
        self.start(t,q,point=dict(POINT,asof=day,id='b'),
                   rates=[[day+i*HOUR,-.005] for i in range(1,24)])
        a=self.finish(t,q)
        self.assertTrue(a['daily_stop'])
        self.assertIsNone(a['halt'])
        self.assertEqual(a['short'],1700)
        t+=120000
        self.start(t,point=dict(POINT,asof=day,id='b'),rates=[[day+DAY,0.]])
        a=self.finish(t)
        self.assertFalse(a['daily_stop'])
        self.assertEqual((a['long'],a['short'],a['episodes']),(0,0,1))
        f.replay(self.db)

    def test_crash_unwinds_only_the_existing_spot(self):
        self.start()
        self.restart()
        read=self.recover()
        read.assert_called_once_with(f.SPOT)
        a=self.current()['books'][self.n]
        self.assertEqual((a['long'],a['short'],a['fills']),(0,0,2))
        self.assertEqual(a['halt'],'Leg mismatch')
        self.assertIsNone(a['orphan_since'])
        self.start(T+120000)
        self.assertEqual(self.finish(T+120000)['fills'],2)
        f.replay(self.db)

    def test_opening_stop_race(self):
        self.start()
        f.run(self.path,'halt')
        a=self.finish()
        self.assertEqual(a['short'],0)
        self.assertEqual(a['halt'],'Operator halt')
        self.recover()
        self.assertEqual(self.current()['books'][self.n]['long'],0)
        f.replay(self.db)

    def test_connection_failure_followed_by_resume(self):
        self.start()
        with patch.object(r,'read',side_effect=TimeoutError),patch.object(r,'now',return_value=T):
            with self.assertRaises(r.QuoteTimeout):
                r.recover(self.db)
        a=self.current()['books'][self.n]
        self.assertGreater(a['unhedged'],0)
        self.assertTrue(a['halt'])
        self.restart()
        self.recover(T+60000,books(T+60000,94.)['spot'])
        a=self.current()['books'][self.n]
        self.assertEqual(a['long'],0)
        self.assertLess(a['equity'],9900.)
        f.replay(self.db)

    def test_stale_or_future_second_quote_cannot_hide_exposure(self):
        self.start()
        for t in (T+200,T-8000,T-15000):
            q=books(T)
            q['later']['t']=t
            with self.assertRaises(ValueError):
                self.finish(T,q)
        self.assertEqual(self.current()['books'][self.n]['fills'],1)
        self.recover()
        f.replay(self.db)

    def test_partial_measured_exit_preserves_stop(self):
        self.start()
        self.finish()
        t=T+60000
        q=books(t)
        q['spot']['bids'][0][1]=2.5
        self.start(t,q,veto='Primary halt')
        a=self.finish(t,q)
        self.assertEqual((a['long'],a['short']),(1450,1450))
        self.assertTrue(a['halt'])
        self.start(t+60000)
        a=self.finish(t+60000)
        self.assertEqual((a['long'],a['short'],a['episodes']),(0,0,1))
        f.replay(self.db)

    def test_unmatched_short_after_interrupted_exit(self):
        self.start()
        self.finish()
        self.start(T+60000,veto='Primary halt')
        self.restart()
        exit_quote=books(T+65000)['later']
        exit_quote['asks'][0][1]=3.
        read=self.recover(T+65000,exit_quote)
        read.assert_called_once_with(f.PERP)
        a=self.current()['books'][self.n]
        self.assertEqual((a['long'],a['short']),(0,1400))
        self.assertLess(a['unhedged'],0)
        self.recover(T+120000,books(T+120000)['later'])
        a=self.current()['books'][self.n]
        self.assertEqual(a['short'],0)
        f.replay(self.db)

    def test_partial_orphan_reduction_cannot_flip(self):
        self.start()
        q=books(T+10000)['spot']
        q['bids'][0][1]=.41
        self.recover(T+10000,q)
        self.assertEqual(self.current()['books'][self.n]['long'],1659)
        self.recover(T+20000)
        self.assertEqual(self.current()['books'][self.n]['long'],0)
        f.replay(self.db)

    def test_no_hedge_if_initial_spot_side_rejected(self):
        q=books(T)
        q['spot']['asks'][0][1]=.1
        self.start(q=q)
        self.assertEqual(self.finish()['fills'],0)
        self.start(T+60000)
        self.assertEqual(self.finish(T+60000)['fills'],2)
        f.replay(self.db)

    def test_funding_boundary_delayed_exit(self):
        self.start()
        self.finish()
        self.start(T+60000,veto='Operator stop')
        self.restart()
        get=self.recover(T+HOUR,books(T+HOUR)['later'])
        get.assert_called_once_with(f.PERP)
        s=self.current()
        self.assertEqual(s['books'][self.n]['short'],0)
        self.assertEqual(s['books'][self.n]['funding'],0)
        self.assertTrue(s['obligations'])
        self.assertTrue(all(x['units']==1700 and x['proxy'] is None for x in s['obligations']))
        rate_at=T//HOUR*HOUR+HOUR
        self.start(T+HOUR+60000,rates=[[rate_at,.001]])
        a=self.finish(T+HOUR+60000)
        self.assertAlmostEqual(a['funding'],1.7)
        self.assertFalse(self.current()['obligations'])
        self.assertEqual(self.current()['covered'],0)
        self.start(T+HOUR+120000,rates=[[rate_at,.001]])
        a=self.finish(T+HOUR+120000)
        a=self.current()['books'][self.n]
        self.assertEqual(a['short'],0)
        self.assertEqual(a['fills'],4)
        self.assertAlmostEqual(a['funding'],1.7)
        f.replay(self.db)

    def test_missing_spot_during_two_hourly_partial_exits(self):
        self.start()
        self.finish()
        self.start(T+60000,veto='Primary stop')
        first=T//HOUR*HOUR+HOUR
        for i in (1,2):
            self.restart()
            t=T+i*HOUR
            q=books(t)
            q['later']['asks'][0][1]=3. if i==1 else 100.
            def quote(asset):
                if asset==f.SPOT:
                    raise TimeoutError('spot feed down')
                return q['later']
            with patch.object(r,'now',return_value=t),patch.object(r,'read',side_effect=quote), \
                 patch.object(f.market,'funding',return_value=[dict(t=first,rate=.001)]):
                with self.assertRaises(TimeoutError):
                    f.run(self.path,'observe')
            self.assertEqual(self.current()['books'][self.n]['short'],1400 if i==1 else 0)
        s=self.current()
        self.assertEqual([x['units'] for x in s['obligations'] if x['name']==self.n],[1700,1400])
        self.restart()
        t+=60000
        self.start(t,rates=[[first,.001],[first+HOUR,-.001]])
        self.assertAlmostEqual(self.finish(t)['funding'],.3)
        self.assertFalse(self.current()['obligations'])
        self.assertEqual(self.current()['covered'],0)
        f.replay(self.db)

    def test_no_reuse_of_partial_perp_depth_after_restart(self):
        self.start()
        self.finish()
        t=T+60000
        q=books(t)
        q['later']['asks'][0][1]=3.
        self.start(t,q,veto='Primary stop')
        self.assertEqual(self.finish(t,q)['short'],1400)
        self.restart()
        for prior in (q['later'],q['initial']):
            with self.assertRaises(r.QuoteTimeout):
                self.recover(t+100,prior)
            self.assertEqual(self.current()['books'][self.n]['short'],1400)
        self.recover(t+1000,books(t+1000)['later'])
        self.assertEqual(self.current()['books'][self.n]['short'],0)
        f.replay(self.db)

    def test_no_reuse_of_spot_depth_in_prepare_or_rescue(self):
        self.start()
        self.restart()
        with self.assertRaises(r.QuoteTimeout):
            self.recover(T,books(T)['spot'])
        q=books(T+6000)
        q['spot']['bids'][0][1]=.5
        self.recover(T+6000,q['spot'])
        self.restart()
        with self.assertRaises(r.QuoteTimeout):
            self.recover(T+6100,q['spot'])
        with self.assertRaisesRegex(ValueError,'duplicate'):
            self.start(T+8400,q)
        self.assertEqual(self.current()['books'][self.n]['long'],1650)
        f.replay(self.db)

    def test_skip_entries_near_boundary(self):
        t=T//HOUR*HOUR+HOUR-4000
        self.start(t)
        self.assertEqual(self.finish(t)['fills'],0)
        f.replay(self.db)

    def test_old_ledger_to_new_engine(self):
        s,h=f.last(self.db)
        event=f.cycle(s,POINT,books(T),{},T,None)
        with self.db:
            f.append(self.db,h,s,event)
        self.start(T+60000)
        a=self.finish(T+60000)
        self.assertEqual(a['fills'],2)
        self.assertEqual(f.replay(self.db)['records'],3)

    def test_real_poll_order_saves_first_leg_before_timeout(self):
        q=books(T)
        def get_next(asset):
            if get.call_count==1:
                return q['initial']
            if get.call_count==2:
                return q['spot']
            if get.call_count==3:
                with closing(f.connect(self.path)) as verifier:
                    committed=f.last(verifier)[0]
                self.assertEqual(committed['books'][self.n]['long'],1700)
                self.assertEqual(committed['books'][self.n]['short'],0)
                raise TimeoutError
            return books(T+100)['spot']
        with patch.object(r,'read',side_effect=get_next) as get,patch.object(r,'now',return_value=T), \
             patch.object(r.time,'sleep'),patch.object(f,'primary_veto',return_value=None), \
             patch.object(f,'forecast',return_value=POINT):
            with self.assertRaises(TimeoutError):
                f.run(self.path,'observe')
        state=self.current()
        self.assertEqual(state['books'][self.n]['long'],0)
        self.assertEqual(state['books'][self.n]['fills'],2)
        self.assertIn('TimeoutError',state['error'])
        f.replay(self.db)
