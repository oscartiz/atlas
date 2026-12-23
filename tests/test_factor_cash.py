"""Synthetic four-frame fixtures for the independent hedge execution audit."""
from copy import deepcopy
from decimal import Decimal as D
from unittest import TestCase

from factor_cash import verify
from factor_liquidity import run_path


LOTS=dict(BTC=5, ALT=1, ZED=0)
WEIGHTS=dict(BTC=.01, ALT=-.01)
BETA=1.25


def window():
    frames=[]
    for t in range(100_000,112_000,3000):
        books={}
        for c,dp in LOTS.items():
            mid,half,size=(50000,1,1) if c=='BTC' else (2,.0001,5000)
            books[c]=dict(t=t,decimals=dp,mark=mid,oracle=mid,oi=200,volume=10**7,funding=0,
                          bids=[[mid-half,size]],asks=[[mid+half,size]])
        frames.append(dict(started=t-50,received=t+100,books=books))
    return frames


class CashAudit(TestCase):
    def replay(self, frames, weights=WEIGHTS, beta=BETA, pct=100):
        result=run_path(weights,beta,frames,LOTS,pct)
        self.assertIs(verify(weights,beta,frames,LOTS,pct,result),True)
        return result

    def test_two_sided_round_trip_and_corrupt_receipts(self):
        frames=window()
        result=self.replay(frames)
        orders=result['orders']
        self.assertEqual([D(o['qty']) for o in orders],list(map(D,['-49.7','.00199','49.7','-.00199'])))
        self.assertEqual([D(result[k]) for k in ('mismatch','fees','cash')],
                         list(map(D,['-24.75','.17901','-.19293'])))
        for key,value in dict(coin='ZED',qty='-.002',mid='49999',limit='50051',decided=0,book=0,
                              observed=0,frame=1,levels=2,filled='.00198',result='partial',
                              canceled='.001',notional='99',fee='0',shortfall='0',reduce_only=True).items():
            altered=deepcopy(result)
            altered['orders'][1][key]=value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(WEIGHTS,BETA,frames,LOTS,100,altered)
        for key,value in dict(entry='partial',flat=False,fees='0',cash='-.192930001',
                              entry_value='0',mismatch='24.75',retry_needed=True,
                              positions=dict(BTC='0'),blocked=dict(ALT='wide spread')).items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(WEIGHTS,BETA,frames,LOTS,100,dict(result,**{key:value}))
        for sequence in (orders[::-1],orders[:-1],orders+[orders[-1]],orders+[None]):
            with self.assertRaises(ValueError):
                verify(WEIGHTS,BETA,frames,LOTS,100,dict(result,orders=sequence))

    def test_preflight_both_sides_and_minimum_at_the_actual_limit(self):
        for change in (dict(asks=[[2.0001,49.6],[2.0021,500]]),dict(bids=[[1.9999,49.6]]),
                       dict(mark=2.021),dict(asks=[[2.001,500]]),dict(t=87000)):
            frames=window()
            frames[0]['books']['ALT'].update(change)
            result=self.replay(frames)
            self.assertEqual((result['orders'],result['entry'],D(result['mismatch'])),([], 'none',0))
            with self.assertRaises(ValueError):
                verify(WEIGHTS,BETA,window(),LOTS,100,result)
        frames=window()
        # Six units pass $12 at mid, fail at the short limit. BTC does the opposite.
        self.assertFalse(self.replay(frames,dict(BTC=.01,ALT=-.00121))['orders'])
        frames[0]['books']['BTC'].update(mark=54500,bids=[[54499,1]],asks=[[54501,1]])
        frames[0]['books']['ALT'].update(bids=[[1.9995,50]],asks=[[2.0005,50]])
        first=self.replay(frames,dict(BTC=.00121,ALT=-.01))['orders'][1]
        self.assertEqual((D(first['qty']),D(first['limit'])),(D('.00022'),54554))

    def test_level_haircut_retry_only_residual_and_wide_exit(self):
        frames=window()
        frames[1]['books']['BTC']['asks']=[[50001,.09999],[50050,.05],[50051,1]]
        frames[1]['books']['ALT']['bids']=[[1.9999,1000],[1.9998,9.9],[1.9996,1000]]
        frames[2]['books']['BTC'].update(bids=[[49950,.05]],asks=[[50050,1]])
        frames[3]['books']['BTC']['bids']=[[49949,2]]
        result=self.replay(frames,pct=1)
        orders=result['orders']
        self.assertEqual([D(o['filled']) for o in orders],list(map(D,['-20','.00149','20','-.0005','0'])))
        self.assertEqual((result['entry'],D(result['mismatch']),orders[0]['levels']),('partial',D('24.50'),2))
        self.assertEqual((D(orders[-1]['qty']),orders[-1]['reduce_only']), (D('-.00099'),True))
        self.assertEqual((result['cash'],D(result['positions']['BTC'])),(None,D('.00099')))
        for change in (dict(cash='0'),dict(positions=dict(BTC='0',ALT='0')),dict(orders=orders[:-1])):
            with self.assertRaises(ValueError):
                verify(WEIGHTS,BETA,frames,LOTS,1,dict(result,**change))
        frames[3]['books']['BTC']['bids'][0][0]=49950
        closed=self.replay(frames,pct=1)
        self.assertTrue(closed['flat'])
        self.assertLess(D(closed['cash']),0)

    def test_noncausal_and_lost_fills_never_create_flat_inventory(self):
        frames=window()
        frames[1]['books']['BTC']['t']=frames[0]['received']
        result=self.replay(frames)
        self.assertEqual((result['entry'],result['mismatch'],result['cash']),('unknown',None,None))
        self.assertEqual([o['coin'] for o in result['orders']],['ALT','BTC','ALT'])
        self.assertEqual(D(result['fees']),D('.08946'))
        self.assertIsNone(result['positions']['BTC'])
        result['orders'][1]['filled']='0'
        with self.assertRaises(ValueError):
            verify(WEIGHTS,BETA,frames,LOTS,100,result)
        frames=window()
        frames[2].pop('books')
        frames[2]['failure']='TimeoutError'
        result=self.replay(frames,pct=10)
        self.assertEqual((result['entry'],D(result['mismatch']),result['cash']),('full',D('-24.75'),None))
        self.assertEqual(result['positions'],dict(ALT=None,BTC=None))
        self.assertEqual(len(result['orders']),4)

    def test_zero_beta_integer_lots_and_expiry_without_retry(self):
        frames=window()
        frames[1]['books']['ZED']['bids']=[[1.997,5000]]
        result=self.replay(frames,dict(ZED=-.01),0,pct=10)
        order,=result['orders']
        self.assertEqual((D(order['qty']),order['result'],result['entry']),(-49,'expired','none'))
        self.assertTrue(result['flat'])
        self.assertEqual((D(result['cash']),D(result['mismatch'])),(0,0))
