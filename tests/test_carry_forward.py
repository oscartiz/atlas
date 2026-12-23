"""Disposable forward ledger. All clocks, inputs and order books are controlled."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import carry_forward as cf
import carry_records as log
from history import DAY,BAR,digest
from tests.test_pair_research import sample
from tests.test_unit_transfer import synthetic


def quote(coin,stamp):
    row=synthetic(coin)
    row['time']=stamp
    for name in ('initial','spot','later'):
        for key in ('start','received','t'):
            row[name][key]+=stamp
    return row


class Forward(TestCase):
    def setUp(self):
        self.temp=self.enterContext(TemporaryDirectory())
        self.root=Path(self.temp)
        self.begin=121*DAY
        self.clock=self.begin-2000
        self.p=dict(created=self.clock-1000,id='a'*64)
        self.bars=sample(130,rate=.00002)
        self.enterContext(patch.multiple(cf,BEGIN=self.begin,DAYS=4,REVIEWS=()))
        for obj in (cf,log):
            self.enterContext(patch.object(obj,'now',side_effect=lambda:self.clock))
        self.enterContext(patch.object(cf.market,'_info',side_effect=AssertionError('Unexpected network')))
        self.enterContext(patch.object(cf,'history_seed',side_effect=lambda:{
            c:deepcopy(self.bars[:720]) for c in cf.COINS}))
        self.fetch=self.enterContext(patch.object(cf,'fetch',side_effect=lambda a,b:{
            c:deepcopy(self.bars[a//BAR:b//BAR]) for c in cf.COINS}))
        def observe(c):
            row=quote(c,self.clock)
            self.clock+=5000
            return row
        self.probe=self.enterContext(patch.object(cf.depth,'observe',side_effect=observe))
        cf.enrollment(self.root,self.p,create=True)
        self.stages=list(cf.schedule())
        self.tick()

    def tick(self,i=None,verify=False):
        if i is not None:
            self.clock=self.stages[i][1]+1000
        return cf.tick(self.root,self.p,verify=verify)

    def event(self,i=0):
        return self.root/'events'/(self.stages[i][0]+'.json')

    def test_restart_replays_without_reissuing(self):
        row=self.tick(0)
        self.assertEqual(row['issued'],1)
        self.assertEqual(row['samples'],0)
        self.assertEqual(row['days'],0)
        self.assertFalse(row['trading_enabled'])
        original=self.event().read_bytes()
        self.assertEqual(self.tick(),row)
        self.assertEqual(self.fetch.call_count,1)
        self.assertEqual(self.tick(1)['usable'],dict.fromkeys(cf.COINS,1))
        self.assertEqual(self.probe.call_count,6)
        self.tick()
        self.assertEqual(self.probe.call_count,6)
        self.assertEqual(self.tick(2)['days'],1)
        self.assertEqual(self.event().read_bytes(),original)
        self.tick(verify=True)
        self.assertEqual(self.fetch.call_count,2)

    def test_failures_retry_only_while_open(self):
        callback=self.fetch.side_effect
        self.fetch.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            self.tick(0)
        self.assertFalse(self.event().exists())
        self.fetch.side_effect=callback
        self.tick()
        self.assertEqual(self.fetch.call_count,2)
        self.assertEqual(self.tick(2)['phase'],'invalid')
        self.assertEqual(self.probe.call_count,0)

    def test_missed_forecast_is_never_recreated(self):
        r=self.tick(2)
        self.assertIsNone(log.read(self.event())['data'])
        self.assertEqual(len(r['issues']),2)
        self.assertEqual(r['issued'],1)
        self.assertIsNone(r['days'])
        self.assertEqual(self.fetch.call_args.args,(120*DAY,122*DAY))
        self.assertEqual(self.tick(verify=True)['phase'],'invalid')

    def test_no_replace_after_an_interrupted_book_sample(self):
        self.tick(0)
        self.probe.side_effect=RuntimeError('crash')
        with self.assertRaises(RuntimeError):
            self.tick(1)
        self.tick()
        self.assertEqual(self.probe.call_count,1)
        self.assertEqual(self.tick(2)['issues'][0]['slot'],'000-books')
        self.assertIsNone(log.read(self.event(1))['data'])

    def test_missing_receipt_remains_uncredited(self):
        # Model process death just after the durable record and before its receipt.
        self.clock=self.stages[0][1]+10
        first=cf.enrollment(self.root,self.p)
        log.publish(self.event(),dict(prev=first,slot=self.stages[0][0],
                    created=self.clock,data={'truncated':True}))
        r=self.tick()
        self.assertEqual(r['issues'][0]['reason'],'publication interrupted')
        self.assertEqual(r['issued'],0)
        self.assertEqual(self.fetch.call_count,0)
        self.assertEqual(self.tick(2)['phase'],'invalid')

    def test_delayed_receipt_invalidates_a_pre_deadline_timestamp(self):
        self.clock=self.stages[0][2]-1
        start=cf.enrollment(self.root,self.p)
        with patch.object(log,'now',side_effect=[self.clock,self.clock+2]):
            log.commit(self.event(),start,self.stages[0],dict(test=True))
        self.clock+=5
        r=self.tick()
        self.assertEqual(r['issues'][0]['reason'],'late publication')
        self.assertEqual(r['issued'],0)

    def test_published_event_cannot_be_replaced_or_removed(self):
        self.tick(0)
        with self.assertRaises(FileExistsError):
            log.publish(self.event(),dict(fake=True))
        for path in (self.event(),self.event().with_suffix('.receipt')):
            path.rename(path.with_suffix(path.suffix+'.moved'))
        with self.assertRaisesRegex(ValueError,'rolled back'):
            self.tick()

    def test_wrong_publication_fails_even_with_rebuilt_checksums(self):
        self.clock=self.stages[0][1]+10
        first=cf.enrollment(self.root,self.p)
        payload=self.fetch(120*DAY,self.begin)
        series=cf.history_seed()
        cf.extend(series,payload,self.begin)
        forecasts={k:cf.score.forecast(rows) for k,rows in series.items()}
        changed=forecasts['SOL']['adjusted']
        changed['edge']=.4
        changed['id']=digest({k:v for k,v in changed.items() if k!='id'})[:16]
        log.commit(self.event(),first,self.stages[0],dict(bars=payload,forecasts=forecasts))
        with self.assertRaisesRegex(ValueError,'Causal forecast'):
            self.tick(verify=True)

    def test_incomplete_and_future_inputs_rejected(self):
        first=self.begin-DAY
        batch=self.fetch(first,self.begin)
        for bad in (batch['ETH'][1:],batch['ETH']+self.bars[726:732]):
            with self.assertRaises(ValueError):
                cf.extend(cf.history_seed(),dict(batch,ETH=bad),self.begin)
        with self.assertRaises(ValueError):
            cf.enrollment(self.root,self.p,create=True)

    def test_two_writers_cannot_publish_concurrently(self):
        with log.writer(self.root):
            with self.assertRaises(BlockingIOError):
                with log.writer(self.root):
                    self.fail('Second writer admitted')

    def test_entry_before_forecast_window_is_rejected(self):
        with self.assertRaises(ValueError):
            log.commit(self.event(),self.p['id'],self.stages[0],{})
        self.assertFalse(self.event().exists())

    def test_early_event_with_recomputed_ids_is_rejected(self):
        key,a,_=self.stages[0]
        head=cf.enrollment(self.root,self.p)
        row=log.publish(self.event(),dict(prev=head,slot=key,created=a-1,data={}))
        log.publish(self.event().with_suffix('.receipt'),dict(record=row['id'],published=a))
        with self.assertRaisesRegex(ValueError,'misdated'):
            self.tick(0)

    def test_clock_rollback_stops_updates(self):
        self.tick(0)
        first=(self.root/'latest.json').read_bytes()
        self.clock-=10
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual((self.root/'latest.json').read_bytes(),first)

    def test_cannot_score_before_final_settlement(self):
        for i in range(8):
            r=self.tick(i)
        self.assertEqual(r['phase'],'observing')
        self.assertEqual(r['days'],3)
        self.assertEqual(self.tick(8)['days'],4)
        self.assertEqual(self.tick(verify=True)['phase'],'complete')

    def test_quote_request_straddling_deadline_does_not_poison_restart(self):
        self.tick(0)
        close=self.stages[1][2]
        self.clock=close-1
        with self.assertRaisesRegex(ValueError,'Wrong quote window'):
            self.tick()
        r=self.tick(2)
        self.assertEqual(r['issued'],2)
        self.assertEqual(r['issues'],[dict(slot='000-books',reason='missed window')])

    def test_interim_review_cannot_claim_success(self):
        self.tick(0)
        self.tick(1)
        self.tick(2)
        heads,items=cf.read_chain(self.root,self.p,self.clock)
        path=self.root/'reviews'/'day-1.json'
        log.publish(path,dict(days=1,source=heads[-1],approved_for_trading=False,
                    checks=dict(complete=False),passes_statistical_screen=True))
        with self.assertRaisesRegex(ValueError,'Inconsistent'):
            cf.review(self.root,items,heads,1,save=True)

    def test_replaced_or_missing_review_rejected(self):
        self.tick(0)
        self.tick(1)
        self.tick(2)
        heads,items=cf.read_chain(self.root,self.p,self.clock)
        path=self.root/'reviews'/'day-1.json'
        old=log.read(self.root/'latest.json')
        del old['id']
        old['reviews']=[dict(days=1,head='unexpected')]
        log.publish(self.root/'latest.json',old,replace=True)
        with self.assertRaisesRegex(ValueError,'missing'):
            cf.review(self.root,items,heads,1,save=True)
        log.publish(path,dict(days=1,source=heads[-1],approved_for_trading=False,
                    checks=dict(complete=False),passes_statistical_screen=False))
        with self.assertRaisesRegex(ValueError,'changed'):
            cf.review(self.root,items,heads,1,save=True)
