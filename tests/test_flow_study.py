"""Fault injection with simulated clocks and disposable records."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
from unittest import TestCase
from unittest.mock import patch

import book_tape as tape
from flow_alpha import MINUTE
import flow_feed as feed
import flow_rehearsal as fake
import flow_score as score
import flow_study as study
import flow_trade as trade
from history import HOUR, COINS, digest
import journal


class Publication(TestCase):
    def setUp(self):
        self.cfg=fake.fixture()
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.start=self.cfg['start']
        self.t=self.start-MINUTE
        self.state=dict(trial=self.cfg['trial'],policy=self.cfg['policy'],paused=False,
                        through=self.start+30_000)
        self.opts=dict(clock=lambda:self.t,reader=fake.fake,status=lambda:self.state)
        with patch.object(study,'now',return_value=self.t):
            study.enrollment(self.root,self.cfg,create=True)
        self.assertEqual(self.observe()['events'],0)

    def observe(self,verify=False):
        return study.observe(self.root,self.cfg,verify=verify,**self.opts)

    def at(self,n,lag=45_000):
        self.t=self.start+n*HOUR+lag
        self.state['through']=self.start+n*HOUR+30_000

    def test_first_post_boundary_mark_required_before_claiming(self):
        self.at(0,5000)
        self.state['through']=self.start-5000
        self.assertIsNone(self.observe())
        self.assertFalse(study.path(self.root,0).exists())
        self.at(0)
        first=self.observe()
        self.assertEqual(first['events'],1)
        self.assertTrue(first['latest']['valid'])
        self.assertIsNone(first['latest']['outcome'])
        self.assertEqual(first['head'],self.observe()['head'])
        self.at(1)
        self.assertEqual(self.observe()['training_hours'],1)
        self.assertEqual(self.observe(verify=True)['events'],2)

    def test_late_ticks_never_generate_backdated_decisions(self):
        self.at(0)
        self.observe()
        self.at(4)
        row=self.observe()
        events=study.records(self.root,self.cfg,self.t).events
        self.assertEqual([e['valid'] for e in events],[True,False,False,False,True])
        self.assertTrue(all(e['forecast'] is None for e in events[1:4]))
        self.assertEqual(row['report']['issues'],3)
        self.assertFalse(row['report']['valid_to_date'])
        self.assertFalse(row['report']['screen'])
        self.assertEqual(row['latest']['forecast']['hours'],0)
        self.assertEqual(self.observe(verify=True)['head'],row['head'])

    def test_delayed_receipt_remains_late_after_restart(self):
        self.at(0)
        ledger=study.Ledger(self.cfg)
        ticks=iter([self.t]*4+[self.start+study.DELAY]*2)
        event=study.record(self.root,ledger,lambda:next(ticks),fake.fake,lambda:self.state)
        self.assertEqual(event['issue'],'late publication')
        self.at(1)
        self.assertEqual(self.observe()['training_hours'],0)
        self.assertFalse(self.observe(verify=True)['report']['screen'])

    def test_process_exit_before_receipt_never_gets_credit(self):
        self.at(0)
        real=study.log.publish
        def interrupt(p,*args,**kw):
            if p.suffix=='.receipt':
                raise OSError('interrupted')
            return real(p,*args,**kw)
        with patch.object(study.log,'publish',side_effect=interrupt):
            with self.assertRaises(OSError):
                self.observe()
        row=self.observe()
        self.assertEqual(row['latest']['issue'],'publication interrupted')
        self.at(1)
        self.assertEqual(self.observe()['training_hours'],0)
        self.assertFalse(self.observe(verify=True)['report']['valid_to_date'])

    def test_withheld_input_replay_and_recovery_after_publication(self):
        self.at(0)
        with patch('flow_display.save',side_effect=OSError('power')):
            with self.assertRaises(OSError):
                self.observe()
        p=study.path(self.root,0)
        old=p.read_bytes()
        self.assertEqual(self.observe()['events'],1)
        self.assertEqual(p.read_bytes(),old)
        def changed(cfg,t):
            anchor,frames=fake.fake(cfg,t)
            frames[0]['markets']['ETH']['mid']*=1.1
            anchor['inputs']=digest(frames)
            return anchor,frames
        self.opts['reader']=changed
        with self.assertRaisesRegex(ValueError,'different source'):
            self.observe(verify=True)

    def test_check_cached_tail_and_missing_final_review(self):
        self.at(0)
        self.observe()
        p=study.path(self.root,0).with_suffix('.receipt')
        old=p.read_bytes()
        p.write_text('{}')
        with self.assertRaises((ValueError,KeyError)):
            self.observe()
        p.write_bytes(old)
        p.unlink()
        with self.assertRaisesRegex(ValueError,'cached'):
            self.observe()

    def test_frozen_checkpoint_rechecked_after_clock_reaches_end(self):
        with patch.object(score,'MILESTONES',(0,)),patch.object(study,'CALIBRATION',1):
            self.at(0)
            self.observe()
            self.at(1)
            self.observe()
            p=self.root/'review-0.json'
            self.assertTrue(p.exists())
            study.log.publish(p,dict(changed=True),replace=True)
            with self.assertRaisesRegex(ValueError,'fixed'):
                self.observe()
            with self.assertRaisesRegex(ValueError,'fixed'):
                self.observe(verify=True)

    def test_pause_invalidates_record_even_after_status_recovers(self):
        self.at(0)
        self.state['paused']=True
        self.assertFalse(self.observe()['latest']['valid'])
        self.state['paused']=False
        self.at(1)
        self.assertFalse(self.observe()['report']['valid_to_date'])
        self.assertEqual(self.observe(verify=True)['training_hours'],0)

    def test_observer_does_not_overwrite_unrelated_or_missing_records(self):
        self.at(0)
        self.observe()
        self.at(1)
        self.observe()
        first=study.path(self.root,0)
        first.unlink()
        self.at(2)
        with self.assertRaisesRegex(ValueError,'receipt'):
            self.observe()
        self.assertFalse(first.exists())


class Inputs(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.start=fake.fixture()['start']
        self.db=self.enterContext(closing(journal.connect(self.root)))

    def seed(self,halted=(),skip=None):
        cfg=fake.fixture()
        t=self.start
        _,hour=fake.fake(cfg,t)
        frames=[fake.fake(cfg,t-HOUR)[1][-1],*hour,fake.fake(cfg,t+HOUR)[1][0]]
        for n,f in enumerate(frames):
            when=f['t']
            for c in COINS:
                book=f['books'][c]
                a,b=(sum(p*q for p,q in book[side]) for side in ('bids','asks'))
                f['markets'][c]['imbalance']=(a-b)/(a+b)
                mid=f['markets'][c]['mid']
                f['markets'][c]['spread_bps']=10000*(book['asks'][0][0]-book['bids'][0][0])/mid
            with journal.transaction(self.db,when) as (s,emit):
                s.update(started=cfg['trial'],last_ok=when,obligations=[])
                emit('mark','test',body=dict(markets=f['markets'],halted=halted,policy=cfg['policy'],
                                              degraded=False,unsettled=False))
            if n!=skip:
                tape.append(self.root,self.db,f['books'])
        anchor=feed.anchor(self.root)
        return dict(cfg,first=anchor['first'],anchor=anchor['latest'],incumbent='Carry blend')

    def test_book_reader_is_read_only_and_independent_of_shadow_stops(self):
        cfg=self.seed(halted=['Benchmark'])
        head=journal.head(self.db)
        info,hour=feed.read_hour(self.root,cfg,self.start)
        self.assertFalse(info['issue'])
        self.assertEqual(len(hour),60)
        self.assertLess(hour[-1]['t'],self.start+HOUR)
        self.assertGreaterEqual(info['after'][3],self.start+HOUR)
        self.assertEqual(head,journal.head(self.db))
        self.assertFalse(feed.state(self.root)['paused'])
        (self.root/'operator-stop').write_text('stop')
        self.assertTrue(feed.state(self.root)['paused'])
        with closing(feed.open_read(self.root)) as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.execute('CREATE TABLE dummy (id INTEGER)')

    def test_missing_interior_capture_is_rejected(self):
        cfg=self.seed(skip=21)
        with self.assertRaisesRegex(ValueError,'missing paper books'):
            feed.read_hour(self.root,cfg,self.start)

    def test_reject_unknown_trial_and_tape_integrity_change(self):
        cfg=self.seed(halted=['Carry blend'])
        self.assertTrue(feed.read_hour(self.root,cfg,self.start)[0]['issue'])
        with self.assertRaises(ValueError):
            feed.read_hour(self.root,dict(cfg,trial=cfg['trial']+1),self.start)
        with closing(sqlite3.connect(self.root/tape.FOLDER/tape.DATA)) as db, db:
            db.execute("UPDATE books SET snapshot='{}' WHERE seq=12")
        with self.assertRaises(ValueError):
            feed.read_hour(self.root,cfg,self.start)

    def test_duplicate_exchange_stamp_invalidates_labels_even_for_cash(self):
        _,frames=fake.fake(fake.fixture(),self.start)
        for k in (5,50):
            altered=[dict(f,books={c:dict(b) for c,b in f['books'].items()}) for f in frames]
            ref=altered[k-1]
            altered[k]['t']=ref['t']+10000
            for c in COINS:
                altered[k]['books'][c]['t']=ref['books'][c]['t']
            with self.assertRaisesRegex(ValueError,'delayed label'):
                trade.labels(self.start,altered)

