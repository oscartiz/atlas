"""Coverage, accounting identities, mandatory vetoes and mixed-version continuity."""
import copy
from decimal import Decimal as D
import unittest
from unittest.mock import patch

import hedge_cost as hc
import hedge_study as hs
import hedge_transition as transition
from history import load


class HistoricalStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=hs.read(hs.REPORT.name)
        cls.tape=load(hs.TAPE)

    def test_completeness_and_no_capital_authority(self):
        hs.verify(self.report,self.tape)
        rows=self.report['rows']
        self.assertEqual(len(rows),7*4*2*3)
        self.assertEqual(len(self.report['groups']),3*4*2*3)
        self.assertFalse(self.report['approved_for_trading'])
        self.assertEqual(self.report['paper_hours'],0)
        self.assertEqual(self.report['missing_spot'],['WLD'])
        self.assertEqual(sum(r['archived_reference'] for r in rows if r['case']=='original'),54)
        self.assertEqual(self.report['original_flags'],{'weak increase':6,'small reduction':3})

    def test_mandatory_limits_and_final_balances(self):
        for row in self.report['rows']:
            with self.subTest(account=row['id']):
                record=self.tape[row['id']]
                self.assertEqual(len(record['equity']),row['days']+1)
                self.assertEqual(len(record['orders']),row['fills'])
                self.assertAlmostEqual(float(record['equity'][-1])-10000,row['net'],places=7)
                self.assertAlmostEqual(row['price']+row['funding']-row['fees']-row['slippage']
                                       -row['reserve'],row['net'],places=7)
                for event in row['exceptions']:
                    if row['case']!='original':
                        self.assertNotEqual(event['kind'],'small reduction')
                        if event['kind']=='weak increase':
                            self.assertTrue(event['blocked'])
                            self.assertFalse(any(o['t']==event['t'] and D(o['matched'])>0
                                                 for o in record['orders']))
                q=spare=D(0)
                for o in record['orders']:
                    ds=D(o['matched'])
                    q+=ds
                    self.assertEqual(q,D(o['short']))
                    self.assertGreaterEqual(q,0)
                    spare+=D(o['extra_units'])
                    if ds>0:
                        self.assertEqual(D(o['spot_units'])-D(o['buy_fee_units']),
                                         ds+D(o['extra_units']))
                    if row['case']!='original':
                        for n in (D(o['spot_units'])*D(o['spot_px']),abs(ds)*D(o['perp_px'])):
                            self.assertTrue(10<=n<=2400)
                self.assertEqual(spare,D(row['quarantined']))
                self.assertEqual(q,0)

    def test_edited_fills_and_missing_forecasts_refused(self):
        edited=copy.deepcopy(self.tape)
        edited['ETH/Forecast carry/base/received']['orders'][0]['extra_units']='0'
        with self.assertRaisesRegex(ValueError,'receipts'):
            hs.verify(self.report,edited)
        with self.assertRaisesRegex(ValueError,'missing forecast'):
            hc.replay([{}]*24,{1:{},3:{}},'Forecast carry',
                      {'spot':2,'perp':2,'wei':8},'received',1)

    def test_mixed_engine_checkpoint_and_tampered_old_observation(self):
        self.assertEqual(transition.verify()['records'],876)
        def altered(path):
            obj=load(path)
            if path==transition.DATA:
                obj[0][1]='{}'
            return obj
        with patch.object(transition,'load',side_effect=altered):
            with self.assertRaisesRegex(ValueError,'broken hedge ledger'):
                transition.verify()

