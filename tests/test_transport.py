"""Optional official SDK serialization tests. These cannot sign or send a request."""
import unittest
from importlib.util import find_spec
from unittest.mock import patch
import gateway


@unittest.skipUnless(find_spec('hyperliquid'),'optional testnet SDK absent')
class SDK(unittest.TestCase):
    def test_serialization_without_wallet_or_network(self):
        from hyperliquid.exchange import Exchange
        from hyperliquid.utils.constants import TESTNET_API_URL
        from hyperliquid.utils.types import Cloid
        self.assertEqual(TESTNET_API_URL,gateway.TESTNET)
        cid = Cloid('0x'+'1'*32)
        with patch('requests.sessions.Session.request',side_effect=AssertionError('network forbidden')), \
             patch('hyperliquid.exchange.sign_l1_action',return_value=None) as signer, \
             patch.object(Exchange,'post') as outbound:
            exchange = Exchange(None,base_url=TESTNET_API_URL,
                meta=dict(universe=[dict(name='BTC',szDecimals=5)]),
                spot_meta=dict(universe=[],tokens=[]))
            exchange.set_expires_after(12345)
            exchange.order('BTC',False,.00023,45988.,{'limit':{'tif':'Ioc'}},reduce_only=True,cloid=cid)
            route,body = outbound.call_args.args
            self.assertFalse(signer.call_args.args[-1])
            self.assertEqual(route,'/exchange')
            self.assertIsNone(body['signature'])
            self.assertEqual(body['expiresAfter'],12345)
            self.assertEqual(body['action']['orders'],[dict(a=0,b=False,p='45988',s='0.00023',
                r=True,t={'limit':{'tif':'Ioc'}},c=cid.to_raw())])
            exchange.cancel_by_cloid('BTC',cid)
            body=outbound.call_args.args[1]
            self.assertEqual(body['action'],dict(type='cancelByCloid',cancels=[dict(asset=0,cloid=cid.to_raw())]))
            exchange.session.close()
            exchange.info.session.close()
