"""Both socket timelines are made in memory. No capture or account access."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from history import digest
import queue_match as q
import touch_feed as f

START=1_800_000_000_000
END=START+480_000
PLAN=dict(t=START-5000,start=START,id='example')
BOOK=['46000','0.1','46001','0.2']
OTHER=['1450','2','1451','2']


def quote(offset,coin='BTC',book=BOOK,lag=20):
    return [START+offset+lag,'q',coin,START+offset,*book]


def observer(rows,events):
    prior=rows[-1] if rows else None
    state=deepcopy(prior['payload']['after']) if prior else f.blank()
    before=deepcopy(state)
    pending={}
    for t,*action in events:
        assert f.advance(state,t,action,pending) is None
    payload=dict(version=1,start=events[0][0],t=events[-1][0],before=before,after=state,
                 events=events,pairs=0,result=digest([]),base=None)
    seq=len(rows)+1
    prev=prior['hash'] if prior else '0'*64
    rows.append(dict(seq=seq,prev=prev,payload=payload,hash=digest([seq,prev,payload])))


def fixture():
    main=[quote(-100),quote(400),quote(4800),quote(6200,'ETH',OTHER),quote(7900),quote(480000)]
    session=dict(start=START-2100,end=END+1600,events=main)
    raw=dict(plan='example',began=START-2500,ended=END+1800,sessions=[session])
    raw['hash']=digest(raw)
    rows=[]
    observer(rows,[[START-2200,'join','a'*24],[START-2100,'ack','BTC'],[START-2000,'ack','ETH']])
    events=[[t+5,'quote',c,stamp,book,[1,1]]
            for t,_,c,stamp,*book in (main[:4]+[quote(7500),quote(480000)])]
    events[1][4][1]='0.1000'
    events[3][4][3]='3'
    observer(rows,events)
    observer(rows,[[END+1500,'ping']])
    return raw,rows


class Comparison(TestCase):
    def test_venue_window_and_both_sides(self):
        raw,rows=fixture()
        result=q.verify(raw,PLAN,rows)
        t=result['total']
        self.assertEqual((t['queue'],t['observer'],t['common'],t['identical']),(4,4,3,2))
        self.assertEqual((t['queue_only'],t['observer_only'],t['conflicts']),(1,1,1))
        self.assertEqual(t['conflict_keys'],[['ETH',START+6200]])
        self.assertEqual(t['median_absolute_ms'],5)
        self.assertEqual(result['markets']['BTC']['conflicts'],0)
        self.assertEqual(len(result['windows']),48)
        self.assertEqual(result['windows'][0]['queue'],4)
        self.assertIsNone(result['windows'][-1]['median_absolute_ms'])
        self.assertEqual(result['windows'][-1]['common'],0)
        self.assertFalse(result['orders'] or result['paper_hours'] or result['approved_for_trading'])
        for r in result['references'].values():
            self.assertEqual((r['references'],r['unique'],r['identical']),(2,1,2))

    def test_route_conflict_and_missing_first_quote(self):
        raw,rows=fixture()
        raw['sessions'][0]['events'][0]=quote(-110)
        raw['sessions'][0]['events'][1][-1]='0.3'
        raw['hash']=digest({k:v for k,v in raw.items() if k!='hash'})
        report=q.verify(raw,PLAN,rows)['references']
        self.assertEqual(report['initial']['missing'],2)
        self.assertEqual(report['arrival']['conflicts'],2)
        self.assertEqual(report['fallback']['identical'],2)

    def test_missing_observer_boundaries_rejected(self):
        raw,rows=fixture()
        for partial in (rows[1:],rows[:-1],rows[::2]):
            with self.assertRaises(ValueError):
                q.verify(raw,PLAN,partial)

    def test_both_original_hashes_checked(self):
        raw,rows=fixture()
        changed=deepcopy(rows)
        changed[1]['payload']['events'][0][4][1]='0.9'
        with self.assertRaises(ValueError):
            q.verify(raw,PLAN,changed)
        raw['sessions'][0]['events'][0][-1]='0.3'
        with self.assertRaises(ValueError):
            q.verify(raw,PLAN,rows)

    def test_duplicate_venue_id_rejected(self):
        with self.assertRaises(ValueError):
            q.index([quote(500),quote(500,lag=23)],'q',PLAN)

    def test_wait_for_sealed_end(self):
        _,rows=fixture()
        with patch.object(q.touch_tape,'tail',side_effect=[rows[:-1],rows]), \
             patch.object(q.time,'sleep') as sleep:
            self.assertEqual(q.capture(PLAN),rows)
        sleep.assert_called_once_with(1)
