"""Guard replay against synthetic bars with known inventory and loss timing."""
from copy import deepcopy
from unittest import TestCase

from history import DAY,HOUR
from leg_check import verify
from leg_engine import simulate
from spread_engine import NAME
from tests.test_spread_check import START,LOTS,TARGET,bars

BAR=8*HOUR


def run(data,*,delay=0,exit_delay=0,stress=1,weights=TARGET,second=None):
    signals={d:dict(asof=START+d*DAY,last_label=START+d*DAY,id=str(d),
                    policies={NAME:dict(second if d==7 and second is not None else weights)})
             for d in range(0,len(data['BTC'])//3,7)}
    summary,trace=simulate(data,signals,NAME,LOTS,0,stress,delay,exit_delay)
    return data,signals,summary,deepcopy(trace),LOTS,0


def triggers(trace):
    return [x for x in trace if x.get('reason')=='Position loss']


class GuardAudit(TestCase):
    def test_multiple_losses_force_one_full_exit_and_seven_day_veto(self):
        data=bars(16)
        data['A'][1].update(l=80.,c=80.)
        data['C'][1].update(h=120.,c=120.)
        for lag in (0,1):
            args=run(data,exit_delay=lag)
            audit=verify(*args,exit_delay=lag)
            self.assertEqual(audit['loss_exits'],1)
            self.assertEqual(audit['vetoes'],1)
            stop,=triggers(args[3])
            self.assertEqual(set(stop['losses']),{'A','C'})
            self.assertEqual(stop['t'],START+2*BAR)
            self.assertEqual(stop['blocked_until'],START+2*BAR+7*DAY)
            self.assertEqual(stop['exit_due'],START+(2+lag)*BAR)
            exits=[x for x in args[3] if x.get('reason')=='Risk exit']
            self.assertEqual(len(exits),4)
            self.assertTrue(all(x['t']==stop['exit_due'] for x in exits))
            self.assertEqual([x['veto'] for x in args[3] if x['kind']=='signal'],[False,True,False])

    def test_close_payment_and_fill_cost_count_toward_limit(self):
        data=bars(2)
        data['A'][2].update(l=83.6,c=83.6)
        before=run(data,delay=1,weights={'A':.03})
        self.assertEqual(verify(*before,delay=1)['loss_exits'],0)
        data['A'][2]['rates'][7]=.003
        args=run(data,delay=1,weights={'A':.03})
        audit=verify(*args,delay=1)
        self.assertEqual(audit['loss_exits'],1)
        self.assertEqual(audit['settlements'],8)
        self.assertAlmostEqual(audit['gross_mean_usd'],298/6)
        stop,=triggers(args[3])
        self.assertEqual(stop['t'],START+DAY)
        expected=2.98*(83.6-100.1)-2.98*100.1*.00045-2.98*83.6*.003
        self.assertEqual(stop['losses'],{'A':round(expected,8)})

    def test_partial_sale_preserves_loss_but_flat_reversal_starts_fresh(self):
        data=bars(9)
        data['A'][22].update(o=90.,h=90.,l=80.,c=80.)
        args=run(data,weights={'A':.03},second={'A':.02})
        self.assertEqual(verify(*args)['loss_exits'],1)
        self.assertEqual(triggers(args[3])[0]['t'],START+7*DAY+2*BAR)
        sale=next(x for x in args[3] if x.get('reason')=='Weekly reduction')
        self.assertTrue(-2.98<sale['qty']<0)
        data['A'][22].update(o=90.,h=99.,l=90.,c=99.)
        args=run(data,weights={'A':.03},second={'A':-.03})
        self.assertEqual(verify(*args)['loss_exits'],0)
        self.assertEqual(args[2]['trades'],2)

    def test_global_daily_exit_never_waits_for_delayed_position_exit(self):
        data=bars()
        data['A'][1].update(l=10.,c=10.)
        args=run(data,exit_delay=1,stress=2)
        self.assertEqual(verify(*args,exit_delay=1)['loss_exits'],1)
        self.assertEqual(args[2]['loss_days'],1)
        stop,=triggers(args[3])
        exit_fill=next(x for x in args[3] if x.get('reason')=='Risk exit')
        self.assertEqual(exit_fill['t'],stop['exit_due']-BAR)
        self.assertEqual(args[2]['forced'],1)

    def test_delayed_guard_blocks_decision_then_expires_at_exact_boundary(self):
        data=bars(15)
        data['A'][21].update(l=80.,c=80.)
        args=run(data,exit_delay=1)
        self.assertEqual(verify(*args,exit_delay=1)['vetoes'],1)
        stop,=triggers(args[3])
        first,blocked,reopened=[x for x in args[3] if x['kind']=='signal']
        self.assertEqual(blocked['t'],stop['t'])
        self.assertEqual(reopened['t'],stop['blocked_until'])
        self.assertFalse(first['veto'] or reopened['veto'])
        blocked['veto']=False
        with self.assertRaisesRegex(ValueError,'risk veto'):
            verify(*args,exit_delay=1)

    def test_terminal_close_has_no_guard_and_missing_or_changed_evidence_fails(self):
        data=bars()
        data['A'][-1].update(l=80.,c=80.)
        terminal=run(data)
        self.assertEqual(verify(*terminal)['loss_exits'],0)
        data['A'][1].update(l=80.,c=80.)
        args=run(data)
        self.assertEqual(verify(*args)['loss_exits'],1)
        for key in ('loss_exits','gross_mean_usd','exit_delay'):
            wrong=deepcopy(args)
            wrong[2][key]+=1
            with self.subTest(field=key),self.assertRaises(ValueError):
                verify(*wrong)
        for key in ('exit_due','blocked_until','t','losses'):
            wrong=deepcopy(args)
            row=triggers(wrong[3])[0]
            row[key]={} if key=='losses' else row[key]+1
            with self.subTest(field=key),self.assertRaises(ValueError):
                verify(*wrong)
        args[3].remove(triggers(args[3])[0])
        with self.assertRaises(ValueError):
            verify(*args)
