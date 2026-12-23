"""Offline consistency checks for the explicitly retrospective comparisons."""
import json
from unittest import TestCase
import residual_sensitivity as stress


class Sensitivities(TestCase):
    def setUp(self):
        self.dev,record=stress.sources()
        self.primary=record['result']
        self.extra=json.loads(stress.PATH.read_text())['result']

    def verify(self):
        stress.validate(self.dev,self.primary,self.extra)

    def test_all_forty_pass_ledger_checks(self):
        self.verify()
        self.assertEqual(self.extra,stress.read())

    def test_scope_is_mandatory(self):
        for key,value in (('post_hoc',False),('approved_for_trading',True)):
            with self.subTest(key=key):
                prior=self.extra[key]
                self.extra[key]=value
                with self.assertRaisesRegex(ValueError,'invalid use'):
                    self.verify()
                self.extra[key]=prior

    def test_swapped_samples(self):
        with self.assertRaisesRegex(ValueError,'unexpected sensitivity inputs'):
            stress.validate(self.primary,self.dev,self.extra)

    def test_omitted_reference(self):
        del self.extra['transfer']['cases']['Delayed execution']['Cash']
        with self.assertRaisesRegex(ValueError,'incomplete sensitivity'):
            self.verify()

    def test_changed_cost_multiplier(self):
        self.extra['transfer']['cases']['Double costs']['Funding spread']['stress']=1
        with self.assertRaisesRegex(ValueError,'invalid sensitivity'):
            self.verify()

    def test_agreement_with_prior_search_required(self):
        row=self.extra['development']['cases']['Delayed execution']['Funding spread']
        row['sharpe']+=.01
        with self.assertRaisesRegex(ValueError,'different development control'):
            self.verify()
