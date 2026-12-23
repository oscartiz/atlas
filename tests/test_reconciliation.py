"""Adversarial wire fixtures for the optional, testnet-only execution route."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import gateway as g
from tests.test_gateway import FakeExchange, NOW, ACCOUNT


class Reconciliation(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root/'trial.db'
        self.exchange = FakeExchange(self.path)
        self.transport = self.enterContext(patch.object(g,'_connect',return_value=(self.exchange,str)))
        self.enterContext(patch.object(g,'_ms',return_value=NOW))

    def session(self):
        return g.Gateway(ACCOUNT,self.path,consent=g.CONSENT)

    def send(self, name='entry', size='0.0004', reduce=False):
        with self.session() as gw:
            return gw.submit(name,'BTC',size,valid_until_ms=NOW+10000,reduce_only=reduce)

    def delayed(self, side='B'):
        self.exchange.fail = TimeoutError('simulated lost response')
        self.assertEqual(self.send(size='0.0004' if side=='B' else '-0.0004')['state'],'uncertain')
        self.exchange.fail = None
        return self.exchange.fills[0]

    def test_distinct_journal_ids_but_stable_recovery(self):
        self.delayed()
        cid = self.exchange.orders[0]['cloid']
        self.assertEqual(self.send()['state'],'filled')
        self.assertEqual(len(self.exchange.orders),1)
        self.path=self.root/'other.db'
        self.exchange=FakeExchange(self.path)
        self.transport.return_value = self.exchange,str
        self.assertEqual(self.send()['state'],'filled')
        self.assertNotEqual(cid,self.exchange.orders[0]['cloid'])

    def test_out_of_order_buy_fills_are_stitched_by_inventory(self):
        f=self.delayed()
        self.exchange.fills=[dict(f,sz='.0003',startPosition='.0001',tid=44,fee='.006'),
                             dict(f,sz='.0001',tid=40,fee='.002')]
        settled=self.send()
        self.assertEqual(settled['state'],'filled')
        self.assertEqual(g.D(settled['fees']),g.D('.008'))
        self.assertEqual(g.D(settled['notional']),g.D('20.02'))
        self.assertEqual([r['tid'] for r in settled['fills']],[40,44])
        self.assertEqual(self.send(),settled)
        self.assertEqual(len(self.exchange.orders),1)

    def test_out_of_order_short_fills_and_partial_cover(self):
        f=self.delayed('A')
        self.exchange.fills=[dict(f,sz='.0003',startPosition='-.0001',tid=11),
                             dict(f,sz='.0001',tid=12)]
        self.assertEqual(self.send(size='-.0004')['position'],'-0.0004')
        self.exchange.size='.0001'
        result=self.send('reduce','.0004',True)
        self.assertEqual(result['state'],'partial')
        self.assertEqual(result['position'],'-0.0003')

    def test_stale_or_malformed_fill_never_settles(self):
        f=self.delayed()
        for change in [dict(tid=None),dict(time=NOW-1),dict(time=NOW+5000),
                       dict(side='A'),dict(feeToken='USDT'),dict(fee='NaN'),
                       dict(closedPnl='Infinity'),dict(liquidation={'method':'market'}),
                       dict(startPosition='.01'),dict(coin='ETH'),dict(px='50051')]:
            with self.subTest(change=change):
                self.exchange.fills=[dict(f,**change)]
                self.assertEqual(self.send()['state'],'uncertain')
        self.exchange.fills=[f]
        self.assertEqual(self.send()['state'],'filled')
        self.assertEqual(len(self.exchange.orders),1)

    def test_bad_duplicate_or_missing_inventory_even_with_right_total(self):
        f=self.delayed()
        good_first=dict(f,sz='.0002',tid=11)
        for second in [dict(f,sz='.0002',tid=11,startPosition='.0002'),
                       dict(f,sz='.0002',tid=12,startPosition='.0001'),
                       dict(f,sz='.0002',tid=12,startPosition='.0003')]:
            self.exchange.fills=[good_first,second]
            self.assertEqual(self.send()['state'],'uncertain')
        self.exchange.fills=[good_first,dict(f,sz='.0002',tid=12,startPosition='.0002')]
        self.assertEqual(self.send()['state'],'filled')
        self.assertEqual(len(self.exchange.orders),1)

    def test_wrong_order_or_unknown_status_blocks(self):
        self.delayed()
        order=self.exchange.orders[0]
        for change in [dict(timestamp=NOW-15000),dict(timestamp=NOW+8000),dict(tif='Gtc'),
                       dict(isTrigger=True),dict(sz='.0001'),dict(oid=None),dict(oid=0)]:
            self.exchange.orders[0]=dict(order,**change)
            self.assertEqual(self.send()['state'],'uncertain')
        self.exchange.orders[0]=order
        self.exchange.status='somethingNewCanceled'
        self.assertEqual(self.send()['state'],'uncertain')
        self.exchange.status='filled'
        self.assertEqual(self.send()['state'],'filled')
        self.assertEqual(len(self.exchange.orders),1)

    def test_mixed_ack_needs_exchange_proof(self):
        original=self.exchange.order
        def mixed(*args,**kwargs):
            reply=original(*args,**kwargs)
            reply['response']['data']['statuses'][0]['error']='contradiction'
            return reply
        self.exchange.order=mixed
        self.assertEqual(self.send()['state'],'uncertain')
        self.assertEqual(self.send()['state'],'filled')
        self.assertEqual(len(self.exchange.orders),1)

    def test_cancel_checks_status_before_writing(self):
        self.exchange.status='open'
        self.assertEqual(self.send()['state'],'open')
        self.exchange.status='unknown'
        with self.session() as gw:
            self.assertEqual(gw.cancel('entry')['state'],'uncertain')
            self.assertFalse(self.exchange.cancelled)
        self.exchange.status='canceled'
        self.assertEqual(self.send()['state'],'canceled')
        self.assertFalse(self.exchange.cancelled)

    def test_bad_ack_oid_and_late_fill_stay_pending(self):
        real=self.exchange.order
        def mismatched(*a,**kw):
            reply=real(*a,**kw)
            reply['response']['data']['statuses'][0]['filled']['oid']=99999
            return reply
        self.exchange.order=mismatched
        self.assertEqual(self.send()['state'],'uncertain')
        with self.session() as gw:
            self.assertEqual(gw.reconcile('entry')['state'],'uncertain')
            self.assertEqual(gw.pending(),['entry'])
        self.assertEqual(len(self.exchange.orders),1)
