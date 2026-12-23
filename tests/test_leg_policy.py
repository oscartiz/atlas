import unittest
from decimal import Decimal

import leg_data as d
from leg_engine import EpisodeLimit,REST,INTERVAL,amount
from leg_study import assess,tail


class PositionExit(unittest.TestCase):
    @staticmethod
    def fill(q,px,fee=0):
        return dict(kind='fill',coin='ATOM',qty=q,px=px,fee=fee)

    def test_exact_cost_threshold_reductions_wait_and_reset(self):
        rule=EpisodeLimit()
        rule.consume([self.fill(-2,150,1),self.fill(1,170,1),
                      dict(kind='funding',coin='ATOM',qty=-1,usd=-3)])
        self.assertIsNone(rule.close(0,{'ATOM':174.99}))
        t=INTERVAL
        action=rule.close(t,{'ATOM':175})
        self.assertEqual(action['losses'],{'ATOM':-50.})
        self.assertEqual(action['exit_due'],t)
        self.assertIsNone(rule.close(t+INTERVAL,{'ATOM':200}))
        self.assertEqual(rule.triggers,1)
        self.assertTrue(rule.blocks(t+REST))
        rule.consume([self.fill(1,180,1)])
        self.assertTrue(rule.blocks(t+REST-1))
        self.assertFalse(rule.blocks(t+REST))
        rule.consume([self.fill(2,180,1)])
        self.assertIsNone(rule.close(t+REST+INTERVAL,{'ATOM':180}))

    def test_delay_changes_exit_only(self):
        rule=EpisodeLimit(1)
        rule.consume([self.fill(1,150)])
        action=rule.close(203,{'ATOM':99})
        self.assertEqual(action['exit_due'],203+INTERVAL)
        self.assertEqual(action['blocked_until'],203+REST)

    def test_invalid_evidence(self):
        rule=EpisodeLimit()
        self.assertEqual(amount(0.1),Decimal('.1'))
        for n in (True,'1',float('nan'),float('inf')):
            with self.assertRaises(ValueError):
                amount(n)
        rule.consume([self.fill(1,99)])
        for event in (self.fill(-2,98),dict(kind='funding',coin='ATOM',qty=.5,usd=0)):
            with self.assertRaises(ValueError):
                rule.consume([event])

    def test_missing_controls_and_partial_history_cannot_pass(self):
        self.assertEqual(tail([-2.,-1.]+[0.]*19),1.5)
        sample=dict(loss_exits=1,halt=False,breaches=0,volume=dict(unsupported=0),drawdown=.01,
                    tail_loss=.01,net=.1,expectancy=1,trades=21,excluding_best=1,sharpe=2)
        paths={k:dict(sample,sharpe=1,drawdown=.02,tail_loss=.02) for k in d.REFS}
        stress={k:sample for k,*_ in d.SCENARIOS[1:]}
        omit={k:sample for k in d.LOTS if k!='BTC'}
        with self.assertRaises(ValueError):
            assess(paths,stress,omit,False)
        paths[d.CANDIDATE]=sample
        result=assess(paths,stress,omit,False)
        self.assertFalse(result['risk']['coverage'])
        self.assertFalse(result['strategy']['inference'])
        self.assertFalse(result['passes_screen'])
        with self.assertRaises(ValueError):
            assess(paths,{},omit,False)
        with self.assertRaises(ValueError):
            assess(paths,stress,{},False)

