"""The alternate historical ledger must match ordinary execution on admissible inputs."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from history import BAR, HOUR, digest, load
import mix_cases as variants
import mix_view as view
import mix_score as score
import mix_quarantine as source
import mix_inputs as plan
import policy_mix as mix
import residual_search as past


class Sensitivity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=past.development()
        cls.labels={('ARB',1743494400000,-.0085144476),('AVAX',1760133600000,-.0068863039)}
        for c,t,x in cls.labels:
            cls.raw[c][(t-past.START-1)//BAR]['rates'][(t-past.START-1)//HOUR%4]=x
        with patch.object(plan,'LOTS',past.KNOWN):
            cls.data=variants.transformed(cls.raw,'bounded')
        cls.points,_=score.validate_policy_calendar(cls.data,past.KNOWN)

    def test_capped_ledger_equals_primary_execution(self):
        with patch.object(plan,'LOTS',past.KNOWN):
            alt=variants.alternative(self.data,self.labels,self.points,1,0)
            f,_,_=score.online.sequence(self.data,plan.LOTS,points=self.points)
            self.assertEqual(alt['allocations'],digest([p['policies'][mix.NAME] for p in f.values()]))
            s,_,_=score.run_book(self.data,plan.LOTS,f,mix.NAME,1,0)
            for k,value in alt['summary'].items():
                self.assertAlmostEqual(s[k],value,delta=1e-12)

    def test_unlisted_exception_blocks_even_if_asset_idle(self):
        with patch.object(plan,'LOTS',past.KNOWN):
            with self.assertRaisesRegex(ValueError,'unknown historical exception'):
                variants.alternative(self.raw,set(),self.points,1,0)

    def test_missing_held_settlement_refuses_audit(self):
        _,_,account=score.online.sequence(self.data,past.KNOWN,points=self.points)
        variants.audit_published(account,self.data,self.labels)
        a=account.portfolios[mix.EXPERTS[1]]
        a.trace.pop(next(i for i,e in enumerate(a.trace) if e['kind']=='funding'))
        with self.assertRaises(ValueError):
            variants.audit_published(account,self.data,self.labels)


class ArchivedResearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result=json.loads(plan.RESULT.read_text())['payload']
        cls.trace=load(plan.EVENTS)
        cls.coverage=json.loads(source.RECEIPT.read_text())

    def test_actual_conflicts_block_both_histories(self):
        raw=source.read()
        with self.assertRaises(ValueError):
            plan.validate(raw)
        with self.assertRaisesRegex(ValueError,'conflicting rate'):
            variants.restart(raw)
        view.guard(self.result,self.trace,self.coverage)
        self.assertFalse(self.result['bounded']['passes_screen'])
        self.assertIsNone(self.result['clean'])

    def test_no_unearned_inference_or_promotion(self):
        for key,value in [('approved_for_trading',True),('original_qualified',True),('paper_hours',546*24)]:
            with self.subTest(field=key), self.assertRaisesRegex(ValueError,'screen'):
                view.guard(dict(self.result,**{key:value}),self.trace,self.coverage)
        changed=deepcopy(self.result)
        changed['bounded']['bounds']['Cash']={'lower':.001}
        with self.assertRaisesRegex(ValueError,'screen'):
            view.guard(changed,self.trace,self.coverage)

    def test_funding_matrix_complete_and_reconciled(self):
        for mode in ('duplicate','inconsistent','unreconciled'):
            changed=deepcopy(self.result)
            grid=changed['grid']['paths']
            if mode=='duplicate':
                grid[2]=grid[0]
            elif mode=='inconsistent':
                grid[0]['summary']['net']+=1e-4
            else:
                grid[3]['feedback']['candidate'][mix.NAME]['peak_error']=1.
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                view.guard(changed,self.trace,self.coverage)

    def test_stale_series_and_relabelled_weeks_rejected(self):
        evidence=self.trace['bounded']
        for k in ('t','equity'):
            row=evidence['scenarios']['Base']['accounts'][mix.NAME]['curve'][-1]
            with patch.dict(row,{k:row[k]+1}), self.assertRaisesRegex(ValueError,'equity'):
                view.scenario('Base',self.result['bounded'],evidence)
        records=evidence['scenarios']['Base']['decisions']
        with patch.dict(records[-1],{'asof':records[0]['asof']}), self.assertRaisesRegex(ValueError,'decision'):
            view.scenario('Base',self.result['bounded'],evidence)

    def test_all_displayed_allocations_match_traces(self):
        for name,_,_ in plan.SCENARIOS:
            data=view.scenario(name,self.result['bounded'],self.trace['bounded'])
            self.assertEqual(len(data['weekly']),78)
            self.assertEqual(len(data['rows']),12)
            for point in data['weekly']:
                self.assertAlmostEqual(sum(point['shares'].values())+point['cash'],1.)
                self.assertLessEqual(sum(abs(v) for v in point['target'].values()),.12+1e-12)

