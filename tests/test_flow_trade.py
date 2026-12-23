"""Delayed execution, risk controls and independent accounting on synthetic books."""
from copy import deepcopy
from decimal import Decimal as D
from unittest import TestCase

import flow_score as score
import flow_trade as trade
from flow_alpha import MINUTE, MODELS
from history import COINS, DAY, HOUR, digest


START=12*DAY
BUY=dict(coin='BTC',side=1,usd=500)
SELL=dict(BUY,side=-1)


def frames(start=START):
    out=[]
    for m in range(60):
        t=start+m*MINUTE+500
        books=dict(BTC=dict(t=t-100,decimals=5,mark=50000,bids=[[49999,1]],asks=[[50001,1]]),
                   ETH=dict(t=t-100,decimals=4,mark=2000,bids=[[1999.9,2]],asks=[[2000.1,2]]))
        out.append(dict(t=t,books=books,guard=False,
                        markets={c:dict(block=None,spread_bps=1.) for c in COINS}))
    return out


def tickets(row):
    return [(D(o['qty']),D(o['filled']),D(o['canceled'])) for o in row['orders']]


class DelayedOrders(TestCase):
    def test_both_directions_pay_fees_and_adverse_half_spreads(self):
        for action in (BUY,SELL):
            with self.subTest(side=action['side']):
                account=trade.fresh()
                row=trade.run(START,frames(),action,account)
                score.reconcile(row)
                q=D('.01')*action['side']
                self.assertEqual(tickets(row),[(q,q,0),(-q,-q,0)])
                self.assertEqual([D(o['shortfall']) for o in row['orders']],[D('.01')]*2)
                self.assertEqual([D(o['limit']) for o in row['orders']],
                                 [50000+50*action['side'],50000-50*action['side']])
                self.assertEqual(D(row['fees']),D('.45'))
                self.assertEqual(D(row['net']),D('-.47'))
                self.assertEqual(D(row['stress_cost']),D('.47'))
                self.assertEqual(D(row['state']['balance']),D('9999.53'))
                self.assertEqual(account,trade.fresh())

    def test_future_ladder_cannot_move_the_limit_or_trigger_a_second_entry(self):
        f=frames()
        f[5]['books']['BTC'].update(mark=50100,bids=[[50099,1]],asks=[[50101,1]])
        row=trade.run(START,f,BUY,trade.fresh())
        score.reconcile(row)
        order,=row['orders']
        self.assertEqual((order['t'],order['observed']),(f[4]['t'],f[5]['t']))
        self.assertEqual((D(order['limit']),D(order['later_mid'])),(50050,50100))
        self.assertEqual(tickets(row),[(D('.01'),0,D('.01'))])
        self.assertEqual((row['reason'],D(row['fees']),D(row['net'])),('expired',0,0))

    def test_better_price_cannot_cancel_other_adverse_costs_in_stress(self):
        f=frames()
        f[5]['books']['BTC'].update(mark=49950,bids=[[49949,1]],asks=[[49951,1]])
        row=trade.run(START,f,BUY,trade.fresh())
        score.reconcile(row)
        self.assertEqual(D(row['orders'][0]['shortfall']),D('-.49'))
        self.assertEqual(D(row['stress_cost']),D(row['fees'])+D('.01'))
        self.assertEqual(D(row['net']),D('.48')-D(row['fees']))

    def test_individual_price_limits_and_residual_only_retries(self):
        f=frames()
        f[5]['books']['BTC']['asks']=[[50001,.002],[50050,.003],[50051,1]]
        f[50]['books']['BTC']['bids']=[[49999,.001]]
        f[51]['books']['BTC'].update(mark=49900,bids=[[49899,1]],asks=[[49901,1]])
        f[52]['books']['BTC'].update(mark=49900,bids=[[49899,1]],asks=[[49901,1]])
        row=trade.run(START,f,BUY,trade.fresh())
        score.reconcile(row)
        self.assertEqual(tickets(row),[
            (D('.01'),D('.005'),D('.005')),
            (D('-.005'),D('-.001'),D('.004')),
            (D('-.004'),0,D('.004')),
            (D('-.004'),D('-.004'),0)])
        self.assertEqual([D(o['limit']) for o in row['orders']],[50050,49950,49950,49851])
        self.assertEqual(D(row['orders'][0]['notional']),D('250.152'))
        self.assertEqual((D(row['position']),row['state']['filled']),(0,1))

    def test_unclosed_short_after_three_reductions_freezes_next_hour(self):
        f=frames()
        for m in (50,51,52):
            f[m]['books']['BTC']['asks']=[[50001,.002]]
        r=trade.run(START,f,SELL,trade.fresh())
        self.assertEqual((len(r['orders']),r['reason'],r['net']),(4,'unresolved',None))
        self.assertEqual(D(r['position']),D('-.004'))
        self.assertTrue(r['state']['unresolved'])
        later=trade.run(START+HOUR,frames(START+HOUR),BUY,r['state'])
        self.assertEqual((later['orders'],later['reason'],later['net']),([],'stopped',None))
        path=score.path([r,later])
        self.assertFalse(path['complete'])
        self.assertEqual((path['missing'],path['daily'],path['net']),(2,[],None))

    def test_stale_confirmation_and_absent_exit_quote_cannot_settle(self):
        for m in (5,50):
            f=frames()
            f[m]['books']['BTC']['t']=f[m-1]['t']
            with self.subTest(minute=m),self.assertRaisesRegex(ValueError,'delayed execution'):
                trade.run(START,f,SELL,trade.fresh())
        with self.assertRaisesRegex(ValueError,'incomplete market hour'):
            trade.labels(START,frames()[:49])

    def test_entry_requires_reverse_depth_valid_budget_and_correct_precision(self):
        f=frames()
        f[4]['books']['BTC']['asks'][0][1]=.00999
        r=trade.run(START,f,SELL,trade.fresh())
        self.assertEqual((r['reason'],r['orders']),('thin book',[]))
        for action in (dict(BUY,side=True),dict(BUY,usd=125.0),dict(BUY,usd=99),
                       dict(BUY,usd=501),dict(BUY,usd=149),dict(BUY,coin='UNLISTED')):
            with self.subTest(action=action),self.assertRaises(ValueError):
                trade.run(START,f,action,trade.fresh())
        f[4]['books']['ETH'].update(bids=[[2000.9,1]],asks=[[2001.1,1]])
        r=trade.run(START,f,dict(SELL,coin='ETH'),trade.fresh())
        self.assertEqual(D(r['orders'][0]['qty']),D('-.2498'))
        f[4]['books']['ETH']['asks'][0][1]=.99999
        with self.assertRaisesRegex(ValueError,'ladder'):
            trade.run(START,f,dict(SELL,coin='ETH'),trade.fresh())

    def test_label_uses_later_midpoints_even_if_forecast_is_flat(self):
        f=frames()
        f[4]['books']['BTC'].update(bids=[[44999,1]],asks=[[45001,1]])
        f[49]['books']['BTC'].update(bids=[[47999,1]],asks=[[48001,1]])
        f[50]['books']['BTC'].update(bids=[[50499,1]],asks=[[50501,1]])
        forecast=dict(t=START,policies={name:dict(action=None) for name in MODELS})
        forecast['id']=digest(forecast)
        initial={name:trade.fresh() for name in MODELS}
        r=trade.outcome(START,f,forecast,initial)
        self.assertEqual(r['label'],dict(t=START,entry=f[5]['t'],matured=f[50]['t'],
                                         y=dict(BTC=100.,ETH=0.)))
        self.assertTrue(all(row['reason']=='abstain' for row in r['accounts'].values()))
        forecast['policies'][MODELS[0]]['action']=BUY
        with self.assertRaisesRegex(ValueError,'forecast identity'):
            trade.outcome(START,f,forecast,initial)


class RiskAndAccounting(TestCase):
    def test_intraday_stop_reduces_at_next_book_and_resets_only_next_utc_day(self):
        f=frames()
        f[10]['books']['BTC'].update(mark=48000,bids=[[47999,1]],asks=[[48001,1]])
        f[11]['books']['BTC'].update(mark=48000,bids=[[47999,1]],asks=[[48001,1]])
        prior=dict(trade.fresh(),balance='9810',day=START//DAY)
        row=trade.run(START,f,BUY,prior)
        self.assertEqual((row['reason'],row['state']['daily']),('risk exit',True))
        self.assertEqual((row['orders'][1]['t'],row['orders'][1]['observed']),(f[10]['t'],f[11]['t']))
        blocked=trade.run(START+HOUR,frames(START+HOUR),BUY,row['state'])
        self.assertEqual((blocked['reason'],blocked['orders']),('stopped',[]))
        resumed=trade.run(START+DAY,frames(START+DAY),BUY,blocked['state'])
        self.assertEqual(resumed['state']['opening'],blocked['state']['balance'])
        self.assertEqual(resumed['reason'],'scheduled exit')

    def test_peak_drawdown_persists_across_days_even_after_recovery(self):
        account=trade.fresh()
        self.assertFalse(trade.watch(account,START,D('11000')))
        self.assertTrue(trade.watch(account,START+MINUTE,D('10120')))
        self.assertTrue(trade.watch(account,START+DAY,D('11100')))
        self.assertTrue(account['halt'])
        self.assertFalse(account['daily'])
        self.assertAlmostEqual(account['worst'],.08)

    def test_market_exit_independent_of_daily_and_peak_loss_stops(self):
        f=frames()
        f[8]['markets']['BTC']['block']='Liquidation or open interest shock'
        r=trade.run(START,f,SELL,trade.fresh())
        self.assertEqual(r['reason'],'market exit')
        self.assertEqual([o['t'] for o in r['orders']],[f[4]['t'],f[8]['t']])
        self.assertFalse(r['state']['daily'] or r['state']['halt'])
        score.reconcile(r)

    def test_reconciliation_rejects_broken_cash_inventory_limits_and_clock(self):
        row=trade.run(START,frames(),SELL,trade.fresh())
        for field in ('position','net','stress_cost','fees'):
            with self.subTest(field=field),self.assertRaises(ValueError):
                score.reconcile(dict(row,**{field:'1'}))
        for field,value in dict(qty='-.02',filled='.01',canceled='1',limit='50000',
                                notional='5000',observed=START,stamp=START,fee='1',
                                stress='1',cash='1',shortfall='1',later_mid='0').items():
            changed=deepcopy(row)
            changed['orders'][0][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):
                score.reconcile(changed)
        overfill=deepcopy(row)
        overfill['orders'][0].update(qty='-.009',canceled='-.001')
        with self.assertRaises(ValueError):
            score.reconcile(overfill)
        row['orders'][1]['t']=row['orders'][0]['observed']-1
        with self.assertRaises(ValueError):
            score.reconcile(row)

    def test_path_counts_closed_trades_and_misses_and_withholds_incomplete_days(self):
        f=frames()
        closed=trade.run(START,f,BUY,trade.fresh())
        abstain=trade.run(START,f,None,closed['state'])
        f[4]['guard']=True
        veto=trade.run(START,f,BUY,abstain['state'])
        rows=[closed,veto]+[abstain]*22
        p=score.path(rows)
        self.assertEqual((p['trades'],p['misses'],p['abstentions']),(1,1,22))
        self.assertAlmostEqual(p['daily'][0],-.47/10000)
        self.assertAlmostEqual(p['stress'],-.94)
        self.assertAlmostEqual(p['mean'],-.47)
        self.assertIsNone(p['sharpe'])
        incomplete=score.path(rows+[None])
        self.assertEqual((incomplete['complete'],incomplete['net'],incomplete['daily']),(False,None,[]))
