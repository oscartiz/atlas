"""Primary position cash flows reconcile to the marked paper account."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from history import COINS,HOUR
import journal
import paper
import position_report
from risk import INITIAL
from tests.test_paper import T,book,proposal

FIRST=T//HOUR*HOUR+HOUR


class PositionReport(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(journal.connect(root)))

    def tick(self,t,price=100.,*,partial=None,exit_all=False,rates=None,model='first'):
        fc=proposal(t)
        fc['Example']['id']=model
        fc['Example']['legs']['ETH']['fraction']=-.1
        fc['Shadow']=dict(proposal(t,-.08)['Example'],name='Shadow',id='shadow')
        snap=book(t,price)
        snap['ETH']['decimals']=4
        if partial:
            side,qty=partial
            levels=snap['BTC'][side]
            levels[0][1]=qty
            levels.append([price*(1.003 if side=='asks' else .997),5000])
        return paper.apply(self.db,t,fc,snap,{c:rates or {} for c in COINS},None,0,
                           degraded='exit' if exit_all else None)

    def snapshot(self):
        with self.db:
            self.db.execute('BEGIN')
            state=journal.read(self.db)
            before=self.db.total_changes
            result=position_report.report(self.db,state)
            self.assertTrue(self.db.in_transaction)
            self.assertEqual(self.db.total_changes,before)
            self.assertEqual(state,journal.read(self.db))
            a=state['a']
            equity=a['cash']+sum(a['pos'][x['coin']]['qty']*
                (x['mark']-a['pos'][x['coin']]['entry']) for x in state['markets'])
            rows=result['open']+result['closed']
            self.assertAlmostEqual(sum(x['known_net'] for x in rows),equity-INITIAL)
            self.assertAlmostEqual(result['known_net'],equity-INITIAL)
            return result

    def test_split_entry_partial_exit_and_marked_pnl(self):
        self.tick(T,partial=('asks',3))
        self.tick(T+60000)
        self.tick(T+120000,101.,partial=('bids',4),exit_all=True)
        result=self.snapshot()
        long,=result['open']
        short,=result['closed']
        self.assertEqual((long['coin'],long['side'],long['qty'],long['fills']),('BTC','long',11,3))
        self.assertEqual((long['opened'],long['closed']),(T,None))
        self.assertEqual((short['coin'],short['side'],short['qty'],short['fills']),('ETH','short',0,2))
        self.assertAlmostEqual(short['price_pnl'],-10.)
        # Four BTC realized at 101 and eleven still marked there.
        self.assertAlmostEqual(long['price_pnl'],15.)
        buy=100*1.00005*1.0001
        sell=101*.99995*.9999
        fees=(15*buy+4*sell)*.00045
        self.assertAlmostEqual(long['fees'],fees)
        self.assertAlmostEqual(long['slippage'],15*(buy-100)+4*(101-sell))
        self.assertAlmostEqual(long['net'],4*sell+11*101-15*buy-fees)
        self.tick(T+180000,101.5,exit_all=True)
        result=self.snapshot()
        self.assertEqual(result['open'],[])
        self.assertEqual(result['closed_count'],2)
        self.assertEqual([x['closed'] for x in result['closed']],[T+180000,T+120000])
        self.assertAlmostEqual(result['closed'][0]['price_pnl'],4+11*1.5)

    def test_late_funding_belongs_to_exited_position(self):
        self.tick(T)
        self.tick(FIRST)
        waiting=self.snapshot()
        self.assertEqual(waiting['pending'],2)
        self.assertIsNone(waiting['net'])
        self.assertEqual(waiting['closed_count'],2)
        for row in waiting['closed']:
            self.assertEqual((row['closed'],row['pending'],row['net']),(FIRST,1,None))
        for dt in (60000,120000):
            self.tick(FIRST+dt,101.,model='second',rates={FIRST:.001})
        result=self.snapshot()
        self.assertEqual(result['pending'],0)
        self.assertEqual(result['net'],result['known_net'])
        self.assertAlmostEqual(result['closed_known_net'],waiting['known_net']-.5)
        self.assertEqual({x['coin']:x['funding'] for x in result['closed']},{'BTC':-1.5,'ETH':1.})
        self.assertEqual(result['open_count'],2)
        for row in result['open']:
            self.assertEqual((row['opened'],row['funding']),(FIRST+60000,0))
            self.assertEqual(row['qty']<0,row['coin']=='ETH')

    def test_inconsistent_checkpoint_fails_closed(self):
        self.tick(T)
        self.tick(FIRST)
        with self.db:
            self.db.execute('BEGIN')
            for key in ('cash','fees','qty','pending'):
                with self.subTest(key=key):
                    state=journal.read(self.db)
                    if key=='qty':
                        state['a']['pos']['BTC']['qty']=1.
                    elif key=='pending':
                        state['obligations']=[x for x in state['obligations'] if x['name']!='Example']
                    else:
                        state['a'][key]+=1.
                    with self.assertRaises(ValueError):
                        position_report.report(self.db,state)
                    self.assertFalse(position_report.screen(self.db,state)['ok'])
