"""Rebuild token balances and separate USDC books from archived hourly observations."""
from decimal import Decimal as D, ROUND_CEILING, localcontext
import json
from unittest import TestCase

import hedge_cost
from history import BAR, DAY, EVIDENCE, load
import pair_model
import unit_data


class HedgeCash(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=load(unit_data.DATA)
        cls.signals=load(EVIDENCE/'unit-events.json.gz')['pairs']
        cls.markets=json.loads((EVIDENCE/'hedge-lots.json').read_text())['markets']

    def check_account(self,coin,stress):
        market=self.markets[coin]
        raw=self.raw[coin]
        points={int(d):v for d,v in self.signals[coin]['points'].items()}
        report,fills,path=hedge_cost.replay(unit_data.bars(self.raw,coin),points,
                                          pair_model.MODEL,market,'received',stress)
        self.assertTrue(fills)
        start=min(points.values(),key=lambda x:x['asof'])['asof']
        end=raw['rates'][-1]['t']
        opens={b['t']:(D(str(b['o'])),D(str(p['o']))) for b,p in zip(raw['spot'],raw['perp'])}
        closes={b['t']+BAR:(D(str(b['c'])),D(str(p['c']))) for b,p in zip(raw['spot'],raw['perp'])}
        # Settle the size entering an hourly boundary before accounting for any fill there.
        rates=iter(r for r in raw['rates'] if r['t']>start)
        rate=next(rates,None)
        spot,perp=D(3500),D(6500)
        tokens=short=spare=withheld=reserve=funding=fees=D(0)
        count=0
        wei=D(1).scaleb(-market['wei'])
        lot=D(1).scaleb(-market['spot'])
        with localcontext() as ctx:
            ctx.prec=50
            for row in [*fills,{'t':end}]:
                t=row['t']
                while rate and rate['t']<=t:
                    h=rate['t']
                    proxy=closes[h][0] if h in closes else opens[h-h%BAR][0]
                    credit=short*D(str(rate['rate']))*proxy
                    perp+=credit
                    funding+=credit
                    count+=int(bool(short))
                    if h%DAY==0 and h<end:
                        s,p=closes[h]
                        self.assertEqual(path[(h-start)//DAY],spot+perp+(tokens-spare)*s-short*p)
                    rate=next(rates,None)
                if 'matched' not in row:
                    break
                s,p=closes[t] if t==end else opens[t]
                q,gross=D(row['matched']),D(row['spot_units'])
                sign=1 if q>0 else -1
                self.assertEqual(gross%lot,0)
                self.assertEqual(q%D(1).scaleb(-market['perp']),0)
                sp=s*(1+sign*stress*D('.0004'))
                pp=p*(1-sign*stress*D('.0002'))
                self.assertEqual((D(row['spot_px']),D(row['perp_px'])),(sp,pp))
                self.assertTrue(10<=gross*sp<=2400 and 10<=abs(q)*pp<=2400)
                fee=gross*D('.0007')*stress
                base=fee.quantize(wei,rounding=ROUND_CEILING) if q>0 else D(0)
                sale=fee*sp if q<0 else D(0)
                charge=abs(q)*pp*D('.00045')*stress
                self.assertEqual((D(row['buy_fee_units']),D(row['spot_fee_usdc']),
                                  D(row['perp_fee_usdc'])),(base,sale,charge))
                extra=sign*gross-base-q
                self.assertTrue(0<=extra<lot)
                self.assertEqual(extra,D(row['extra_units']))
                tokens+=sign*gross-base
                short+=q
                spare+=extra
                reserve+=extra*sp
                withheld+=base
                fees+=sale+base*sp+charge
                self.assertEqual(tokens-spare,short)
                self.assertGreaterEqual(short,0)
                self.assertEqual(short,D(row['short']))
                spot-=sign*gross*sp+sale
                perp+=q*pp-charge
                self.assertEqual((spot,perp),(D(row['spot_cash']),D(row['perp_cash'])))
            self.assertIsNone(rate)
            self.assertEqual(short,0)
            self.assertGreater(tokens,0)
            self.assertEqual((tokens,withheld),(D(report['quarantined']),D(report['fee_units'])))
            self.assertEqual(path[-1],spot+perp)
            self.assertEqual(report['settlements'],count)
            for key,actual in [('net',spot+perp-10000),('funding',funding),
                               ('reserve',reserve),('fees',fees)]:
                self.assertAlmostEqual(report[key],float(actual),places=9,msg=key)

    def test_eth_funding_through_terminal_liquidation(self):
        for stress in (1,2):
            with self.subTest(stress=stress):
                self.check_account('ETH',stress)

    def test_integer_pump_lots_and_different_ena_lots(self):
        for coin in ('PUMP','ENA'):
            for stress in (1,2):
                with self.subTest(coin=coin,stress=stress):
                    self.check_account(coin,stress)
