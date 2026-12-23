from copy import deepcopy
from unittest import TestCase

import touch_cost as audit
import touch_delay as d
from tests.test_touch_delay import pair


class CashProof(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.account=dict(pos=dict(BTC=dict(qty=-.01,entry=50000),ETH=dict(qty=.25,entry=2000)))
        cls.sample=[pair(100),pair(500,asks='.004',bid='1997.1'),pair(900,ask='50020',bid='1997.0')]
        cls.valid=d.execute(d.START,cls.sample,cls.sample[0],cls.account,250,d.RULES[1])

    def test_balances_under_changed_prices_and_observation_loss(self):
        self.assertEqual(audit.check_path(self.valid,self.account,self.sample),'flat')
        for future in [[],self.sample[1:2],[self.sample[1],pair(910,asks='.001')]]:
            sample=[self.sample[0]]+future
            result=d.execute(d.START,sample,sample[0],self.account,250,d.RULES[1])
            self.assertEqual(audit.check_path(result,self.account,sample),
                             'unknown' if len(sample)<3 else 'residual')

    def test_tampered_order_and_cash(self):
        for field,value in dict(filled='.005',observed=0,attempt=2,limit='50051.1',
                                requested='.011',fee='.002',price='49999').items():
            x=deepcopy(self.valid)
            x['orders'][0][field]=value
            with self.assertRaises(ValueError):
                audit.check_path(x,self.account,self.sample)
        with self.assertRaises(ValueError):
            audit.check_path(dict(self.valid,cost='0'),self.account,self.sample)

