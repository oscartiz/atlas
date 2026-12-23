"""Offline strategy replay of the ten-account position statement."""
from contextlib import closing
import json
import sqlite3
from unittest import TestCase

import decision_audit
from history import EVIDENCE,canonical,digest,load
import journal
import paper_audit
import position_replay as p


class RecordedDecisions(TestCase):
    def setUp(self):
        self.db=self.enterContext(closing(sqlite3.connect(':memory:')))
        p.base.apply(self.db,'primary',load(p.sample.DATA),True)
        for path in (p.base.DATA,p.previous.DATA,p.DATA):
            p.base.apply(self.db,'primary',load(path)['rows'],False)
        self.data=load()
        for coin,bars in load(EVIDENCE/'decision-bars.json.gz').items():
            self.data[coin].extend(bars)

    def rewrite(self,idx,body):
        """Replace or omit one event in memory, preserving the cash replay."""
        tail=self.db.execute('SELECT t,kind,coin,message,body FROM ledger WHERE id>=? ORDER BY id',
                             (idx,)).fetchall()
        if body is None:
            tail.pop(0)
        else:
            tail[0]=(*tail[0][:-1],canonical(body))
        with self.db:
            self.db.execute('DELETE FROM ledger WHERE id>=?',(idx,))
            prev=journal.head(self.db)
            for row in tail:
                value=digest([prev,*row])
                self.db.execute('INSERT INTO ledger(t,kind,coin,message,body,prev,hash) VALUES(?,?,?,?,?,?,?)',
                                (*row,prev,value))
                prev=value
        self.assertEqual(journal.verify(self.db)['hash'],paper_audit.audit(self.db)['head'])

    def test_replay_prior_to_book_collection(self):
        self.db.execute('PRAGMA query_only=ON')
        result=decision_audit.replay(self.db,self.data)
        self.assertEqual(result['head'],json.loads(p.REPORT.read_text())['positions']['head'])
        self.assertEqual((result['marks'],result['before_capture'],result['book_count']),(224,224,0))
        self.assertFalse(result['approved_for_trading'])
        self.assertEqual(len(result['accounts']),10)
        counts=result['counts']
        self.assertEqual((counts['forecasts'],counts['learned'],counts['variants']),(10,5,15))
        self.assertEqual((counts['decisions'],counts['no_order'],counts['orders']),(214,199,15))
        self.assertEqual(counts['guarded'],98)
        self.assertEqual(result['fills'],15)

    def test_inflated_target_with_unchanged_accepted_fill(self):
        idx,raw=self.db.execute("""SELECT id,body FROM ledger WHERE kind='shadow.decision'
            AND coin='ETH' AND json_extract(body,'$.name')='Capped long'
            AND json_extract(body,'$.data.qty')>0 ORDER BY id LIMIT 1""").fetchone()
        payload=json.loads(raw)
        self.assertEqual(payload['data']['want'],2000.)
        payload['data'].update(want=2300.,allowed_target=2300.)
        self.rewrite(idx,payload)
        with self.assertRaisesRegex(ValueError,'Capped long ETH decision differs'):
            decision_audit.replay(self.db,self.data)

    def test_guarded_no_order_cannot_disappear(self):
        idx,raw=self.db.execute("""SELECT id,body FROM ledger WHERE kind='decision'
            AND coin='BTC' AND message='Adverse order book' ORDER BY id LIMIT 1""").fetchone()
        self.assertEqual(json.loads(raw)['qty'],0)
        self.rewrite(idx,None)
        with self.assertRaisesRegex(ValueError,'missing or misplaced decision'):
            decision_audit.replay(self.db,self.data)

    def test_weekly_winner_must_pass_original_screen(self):
        idx,raw=self.db.execute("SELECT id,body FROM ledger WHERE kind='discovery'").fetchone()
        trial=json.loads(raw)
        self.assertFalse(trial['historical_pass'])
        del trial['id']
        trial['historical_pass']=True
        trial['id']=digest(trial)[:16]
        self.rewrite(idx,trial)
        with self.assertRaisesRegex(ValueError,'weekly strategy selection differs'):
            decision_audit.replay(self.db,self.data)
