"""Independent clocks, capped counterfactuals, failure paths and paired inference."""
import copy
from math import sqrt
from random import Random
from statistics import fmean, stdev
import unittest

from history import HOUR,BAR,DAY,digest
import mix_cases as cases
import mix_feedback as f
import mix_inputs as plan
import mix_quarantine as quarantine
import mix_score as study
import mix_uncertainty as stats
import policy_mix as mix
import residual_search as old


class WalkForward(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=old.development()
        cls.points,_=study.validate_policy_calendar(cls.data,old.KNOWN)
        cls.decisions,cls.tape,cls.accounts=f.sequence(cls.data,old.KNOWN,points=cls.points)

    def test_decisions_match_truncated_inputs_at_beginning_middle_and_end(self):
        for day in (plan.FIRST,plan.FIRST+39*7,plan.FIRST+77*7):
            with self.subTest(cutoff=day):
                # No bar exists at or after this decision in the supplied histories.
                prefix={c:b[:day*6] for c,b in self.data.items()}
                decisions,updates,acct=f.sequence(prefix,old.KNOWN,until=day)
                self.assertEqual(self.decisions[day],decisions[day])
                self.assertEqual(acct.t,old.START+day*DAY)
                last=updates[-1]
                self.assertEqual(last['t'],acct.t)
                self.assertTrue(all(p.trace[-1]['t']==acct.t for p in acct.portfolios.values()))
                self.assertTrue(all(x['t']<=acct.t for w in acct.windows.values() for x in w))

    def test_account_snapshot_tampering_and_allocation_relabeling(self):
        self.assertLess(f.check_attribution(self.decisions,self.tape),1e-12)
        wrong=copy.deepcopy(self.tape)
        wrong[2]['equity'][mix.EXPERTS[0]]+=10
        with self.assertRaises(ValueError):
            f.check_attribution(self.decisions,wrong)
        records=copy.deepcopy(self.decisions)
        row=records[plan.FIRST]
        row['cash']+=.001
        row['id']=digest({k:v for k,v in row.items() if k!='id'})[:20]
        with self.assertRaisesRegex(ValueError,'reconstruction'):
            f.check_attribution(records,self.tape)

    def test_raw_ledger_and_real_prices_replay_the_feedback(self):
        name=mix.EXPERTS[0]
        summary,events=study.book(self.data,old.KNOWN,self.points,name,old.FIRST,1,0)
        f.verify_stream(name,self.accounts,self.tape,summary,events)
        events[1]['t']+=BAR
        with self.assertRaisesRegex(ValueError,'differ'):
            f.verify_stream(name,self.accounts,self.tape,summary,events)

    def test_restart_has_no_training_state_or_outlier_dependency(self):
        a=cases.restart(self.data)
        orphaned={c:list(b) for c,b in self.data.items()}
        # Throw out the entire omitted section plus all funding before the first signal's lookback.
        for bars in orphaned.values():
            bars[:182*6]=[None]*(182*6)
            for i in range(182*6,245*6):
                bars[i]=dict(bars[i],rates=[.02]*4)
        b=cases.restart(orphaned)
        self.assertEqual(a,b)
        self.assertTrue(all(x['rates']==[] for x in b['BTC'][:63*6]))
        self.assertEqual(b['BTC'][63*6]['t'],old.RATES+182*DAY)
        fresh,tape,account=f.sequence(a,old.KNOWN,until=plan.FIRST)
        self.assertTrue(all(x==10000 for x in tape[0]['equity'].values()))
        self.assertEqual(len(tape),27)
        self.assertEqual(len(fresh),1)
        self.assertEqual(fresh[plan.FIRST]['asof'],old.END-364*DAY)
        self.assertEqual(account.t,fresh[plan.FIRST]['asof'])

    def test_restart_cannot_hide_anomaly_in_its_own_period(self):
        bars=list(self.data['BTC'])
        bars[-1]=dict(bars[-1],rates=[-.008,0.,0.,0.])
        with self.assertRaisesRegex(ValueError,'conflicting rate'):
            cases.restart({'BTC':bars})

    def test_post_cutoff_mark_cannot_affect_abstention_or_halts(self):
        day=plan.FIRST
        later={c:b[:day*6]+[None] for c,b in self.data.items()}
        row=f.sequence(later,old.KNOWN,until=day)[0][day]
        self.assertEqual(row,self.decisions[day])
        self.assertEqual(len(row['scores']),4)

    def test_missing_critical_stress_prevents_screen(self):
        with self.assertRaisesRegex(ValueError,'missing comparisons'):
            study.compare({'Base':{mix.NAME:{}}},{},{},True)

    def test_account_order_and_dropped_day_rejected(self):
        with self.assertRaises(ValueError):
            study.validate_policy_calendar(self.data,dict(reversed(old.KNOWN.items())))
        with self.assertRaisesRegex(ValueError,'incomplete'):
            study.validate_policy_calendar({k:v[:-6] for k,v in self.data.items()},old.KNOWN)


class DataConflict(unittest.TestCase):
    def test_no_filtering_or_capping_at_ingestion(self):
        t=quarantine.CONFLICT
        raw={'coin':'COMP','time':t+75,'fundingRate':'-0.0085144476'}
        values,alerts=quarantine.decode([raw],'COMP',t-HOUR,t)
        self.assertEqual(values,[dict(t=t,rate=-.0085144476)])
        self.assertEqual(alerts[0]['reported'],raw)
        for xs in ([],[raw,raw],[dict(raw,coin='BTC')],[dict(raw,fundingRate='NaN')]):
            with self.assertRaises(ValueError):
                quarantine.decode(xs,'COMP',t-HOUR,t)

    def test_exception_scenarios_only_change_flagged_hours(self):
        data={c:[] for c in plan.LOTS}
        for c,b in data.items():
            for t in range(old.START,old.END,BAR):
                rates=[.0001,.0002,.0003,-.005] if t>=old.RATES else []
                b.append(dict(t=t,v=0.,o=10.,l=10.,h=10.,c=10.,rates=rates))
        data['COMP'][-1]['rates'][2]=-.0085144476
        data['SNX'][-2]['rates'][3]=.006
        for name,negative,positive in (('bounded',-.005,.005),('opposite',.005,-.005),('zero',0.,0.)):
            sampled=cases.transformed(data,name)
            self.assertEqual(sampled['COMP'][-1]['rates'],[.0001,.0002,negative,-.005])
            self.assertEqual(sampled['SNX'][-2]['rates'][3],positive)
            self.assertEqual(data['COMP'][-1]['rates'][2],-.0085144476)
            self.assertEqual(data['BTC'],sampled['BTC'])

    def test_missing_rates_block_even_a_diagnostic(self):
        with self.assertRaises(ValueError):
            plan.validate({c:[] for c in plan.LOTS})

    def test_paired_blocks_match_direct_calendar_sampling(self):
        n=17
        v=[float(i%5-1)*.0004 for i in range(n)]
        w=[float(i%3-1)*.0007 for i in range(n)]
        params=dict(draws=241,block_days=6,seed=112,alpha=.05,tests=2)
        accounts={k:dict(daily=x) for k,x in [('mix',v),('trend',w),('cash',[0]*n)]}
        scored=stats.paired(accounts,'mix',('trend','cash'),params)
        rng=Random(params['seed'])
        def sharpe(a):
            s=stdev(a)
            return fmean(a)/s*sqrt(365) if s else 0.
        gaps=[]
        for _ in range(params['draws']):
            ids=[]
            while len(ids)<n:
                first=rng.randrange(n)
                ids.extend((first+k)%n for k in range(6))
            gaps.append(sharpe([v[i] for i in ids[:n]])-sharpe([w[i] for i in ids[:n]]))
        ix=int(241*.05/2)
        self.assertAlmostEqual(scored['trend']['lower'],sorted(gaps)[ix],places=10)
        self.assertAlmostEqual(scored['trend']['upper'],sorted(gaps)[-ix-1],places=10)
        self.assertEqual(scored['cash']['flat_control'],241)
        self.assertAlmostEqual(scored['cash']['gap'],sharpe(v),places=12)
