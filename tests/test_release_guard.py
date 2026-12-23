"""Exercise operator controls against two paper accounts outside the installation."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import atlas
import journal
import paper
import risk
from history import COINS,DAY,HOUR
from paper_audit import audit
from tests.test_paper import T,book,proposal


class ReleaseGuard(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(journal.connect(self.root)))
        self.t=T
        for module in (atlas,journal):
            self.enterContext(patch.object(module,'now',side_effect=lambda:self.t))
        self.primary=0.
        self.shadow=.1

    def tick(self,t=T,*,thin=False,price=100.,rates=None):
        self.t=t
        fc=proposal(t,self.primary)
        fc['Challenger']=dict(proposal(t,self.shadow)['Example'],name='Challenger',
                              id='shadow-'+fc['Example']['id'])
        snap=book(t,price)
        snap['ETH']['decimals']=4
        if thin:
            snap['BTC']['bids'][0][1]=1.
        paper.apply(self.db,t,fc,snap,{c:rates or {} for c in COINS},None,0)
        s=journal.read(self.db)
        return s,s['shadows']['Challenger']

    def assert_blocked(self):
        before=journal.head(self.db)
        with self.assertRaises(ValueError):
            atlas.control(self.root,True)
        self.assertEqual(journal.head(self.db),before)
        self.assertTrue(journal.read(self.db)['a']['halt'])

    def release(self):
        atlas.control(self.root,True)
        self.assertIsNone(journal.read(self.db)['a']['halt'])
        self.assertEqual(audit(self.db)['head'],journal.verify(self.db)['hash'])

    def test_open_shadow_blocks_immediate_release(self):
        primary,shadow=self.tick()
        self.assertFalse(any(p['qty'] for p in primary['a']['pos'].values()))
        self.assertGreater(shadow['a']['pos']['BTC']['qty'],0.)
        atlas.control(self.root,False)
        self.assert_blocked()

    def test_partial_shadow_exit_requires_another_book(self):
        self.tick()
        atlas.control(self.root,False)
        primary,shadow=self.tick(T+60000,thin=True)
        self.assertFalse(any(p['qty'] for p in primary['a']['pos'].values()))
        self.assertEqual(shadow['a']['pos']['BTC']['qty'],9.)
        self.assertEqual(shadow['a']['pos']['ETH']['qty'],0.)
        self.assertIn('BTC',shadow['exits'])
        self.assert_blocked()
        _,shadow=self.tick(T+120000)
        self.assertEqual(shadow['a']['pos']['BTC']['qty'],0.)
        self.assertFalse(shadow['exits'])
        self.release()

    def test_flat_halt_needs_mark_after_latest_stop(self):
        self.shadow=0.
        self.tick()
        atlas.control(self.root,False)
        self.assert_blocked()
        self.tick(T+60000)
        # A mark and a subsequent stop can share the same millisecond.
        atlas.control(self.root,False)
        self.assert_blocked()
        self.tick(T+120000)
        self.release()

    def test_pending_shadow_funding_blocks_release_until_settlement(self):
        self.tick()
        atlas.control(self.root,False)
        primary,shadow=self.tick(T+HOUR)
        self.assertFalse(any(p['qty'] for p in shadow['a']['pos'].values()))
        self.assertEqual({o['name'] for o in primary['obligations']},{'Challenger'})
        self.assert_blocked()
        primary,shadow=self.tick(T+HOUR+60000,rates={T//HOUR*HOUR+HOUR:.001})
        self.assertFalse(primary['obligations'])
        self.assertAlmostEqual(shadow['a']['funding'],-2.)
        self.release()

    def test_error_after_flat_mark_requires_recovery(self):
        self.tick()
        atlas.control(self.root,False)
        self.tick(T+60000)
        journal.error(self.db,TimeoutError('feed timeout'))
        self.assert_blocked()
        self.tick(T+120000)
        self.release()

    def test_both_accounts_wait_for_next_signal_after_release(self):
        self.primary=.15
        self.tick()
        atlas.control(self.root,False)
        for account in self.tick(T+60000):
            self.assertFalse(any(account['targets'].values()))
            self.assertFalse(any(p['qty'] for p in account['a']['pos'].values()))
        self.release()
        for account in self.tick(T+120000):
            self.assertFalse(any(p['qty'] for p in account['a']['pos'].values()))
        for account in self.tick(T+DAY):
            self.assertGreater(account['a']['pos']['BTC']['qty'],0.)
        self.assertEqual(audit(self.db)['head'],journal.verify(self.db)['hash'])

    def test_drawdown_during_operator_halt_survives_daily_reset(self):
        self.primary=.15
        self.shadow=0.
        self.tick()
        atlas.control(self.root,False)
        self.tick(T+60000,price=60.)
        primary,_=self.tick(T+DAY,price=60.)
        a=primary['a']
        self.assertFalse(a['daily_stop'])
        self.assertFalse(any(p['qty'] for p in a['pos'].values()))
        self.assertGreater(1-a['cash']/a['peak'],risk.LIMITS.max_drawdown)
        self.assert_blocked()

    def test_future_and_expired_flat_observations(self):
        self.tick()
        atlas.control(self.root,False)
        self.tick(T+60000)
        for self.t in (T,T+240001):
            self.assert_blocked()

    def test_replay_detects_a_bypass_of_operator_controls(self):
        self.tick()
        journal.stop(self.db)
        journal.stop(self.db,True)
        journal.verify(self.db)
        with self.assertRaisesRegex(ValueError,'unsafe operator release'):
            audit(self.db)

    def test_replay_rejects_bypass_after_daily_loss(self):
        self.primary=.15
        self.shadow=0.
        self.tick()
        journal.stop(self.db)
        state,_=self.tick(T+60000,price=90.)
        self.assertTrue(state['a']['daily_stop'])
        self.assert_blocked()
        journal.stop(self.db,True)
        with self.assertRaisesRegex(ValueError,'unsafe operator release'):
            audit(self.db)

    def test_changed_head_invalidates_a_release(self):
        self.tick()
        atlas.control(self.root,False)
        self.tick(T+60000)
        def race(db,**opts):
            result=audit(db,**opts)
            journal.error(self.db,TimeoutError('after replay'))
            return result
        with patch('paper_audit.audit',side_effect=race):
            with self.assertRaisesRegex(ValueError,'changed during verification'):
                atlas.control(self.root,True)
        self.assertEqual(journal.read(self.db)['a']['halt'],'operator halt')
