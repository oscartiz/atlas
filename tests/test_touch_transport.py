"""Drive the public quote observer with scripted wire messages and a disposable tape."""
from collections import deque
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase

import touch_feed as feed
from touch_stream import drive
import touch_tape as tape


ACK = [(0, json.dumps(dict(channel='subscriptionResponse',
                           data=dict(method='subscribe', subscription=dict(type='bbo',coin=c)))))
       for c in ('BTC','ETH')]
PAIR = [(100,'BTC'),(100,'ETH')]
END = [(0,'stop')]


def quote(coin, stamp):
    prices = ('50000','50001') if coin=='BTC' else ('1999.9','2000.1')
    levels = [dict(px=v,sz='1',n=1) for v in prices]
    return json.dumps(dict(channel='bbo', data=dict(coin=coin,time=stamp,bbo=levels)))


class Socket:
    def __init__(self, script, clock, stop):
        self.frames = deque(script)
        self.clock, self.stop = clock, stop
        self.pings = self.closes = 0

    def read(self):
        delta, frame = self.frames.popleft()
        self.clock.ms += delta
        if frame=='drop':
            raise ConnectionError('simulated loss')
        if frame=='stop':
            self.stop.set()
            return None
        if frame in ('BTC','ETH'):
            return quote(frame,self.clock.ms)
        return frame

    def ping(self):
        self.pings += 1

    def close(self):
        self.closes += 1


class TouchTransport(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))/'public.sqlite3'
        self.ms = 50000
        self.waits = []

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.ms += 1000*seconds

    def play(self, *scripts):
        stop = Event()
        sockets = [Socket(s,self,stop) for s in scripts]
        queue = iter(sockets)
        with tape.Writer(self.path) as store:
            result = drive(store,source=lambda:None,connect=lambda:next(queue),
                           clock=lambda:self.ms,mono=lambda:self.ms,stop=stop,
                           sleep=self.sleep,duration=60000)
        self.assertEqual(result['attempts'],len(sockets))
        self.assertEqual(result['reconnections'],len(sockets)-1)
        self.assertTrue(stop.is_set())
        self.assertTrue(all(not s.frames and s.closes==1 for s in sockets))
        rows = tape.tail(self.path)
        self.events = [e for r in rows for e in r['payload']['events']]
        self.losses = [e[2] for e in self.events if e[1]=='lost']
        self.pairs = [p for r in rows for p in feed.replay(r['payload'])]
        self.assertTrue(all(p['metrics'] is None for p in self.pairs))
        return sockets

    def test_transport_drop_discards_unpaired_quote_and_subscription_receipts(self):
        self.play(ACK+PAIR+[(100,'BTC'),(0,'drop')], [(100,'ETH')],
                  ACK+[(100,'ETH'),(100,'BTC')]+END)
        self.assertEqual(self.losses,['transport','invalid','stop'])
        self.assertEqual(self.waits,[2,4])
        self.assertEqual([p['times'] for p in self.pairs],[[50100,50200],[56600,56500]])
        self.assertNotEqual(self.pairs[0]['session'],self.pairs[1]['session'])

    def test_one_active_market_cannot_keep_the_pair_alive(self):
        self.play(ACK+[(1000,'BTC')]*7, ACK+PAIR+END)
        self.assertEqual(self.losses,['timeout','stop'])
        self.assertEqual([p['times'] for p in self.pairs],[[59100,59200]])

    def test_lost_pong_forces_reconnect_despite_continued_quotes(self):
        active = [(900,'BTC'),(100,'ETH')]*20
        sockets = self.play(ACK+active+[(1,None)], ACK+PAIR+END)
        self.assertEqual([s.pings for s in sockets],[1,0])
        self.assertEqual(self.losses,['heartbeat','stop'])
        self.assertEqual(self.pairs[-1]['times'],[72101,72201])
        self.assertEqual(len(set(p['session'] for p in self.pairs)),2)

    def test_timely_pong_preserves_session(self):
        active = [(900,'BTC'),(100,'ETH')]
        self.play(ACK+active*15+[(150,'{"channel":"pong"}')]+active*8+END)
        self.assertEqual(self.losses,['stop'])
        self.assertEqual([e[1] for e in self.events if e[1] in ('ping','pong')],['ping','pong'])
        self.assertEqual(len(set(p['session'] for p in self.pairs)),1)

    def test_restart_rejects_duplicate_within_freshness_window(self):
        self.play(ACK+PAIR+END)
        self.play(ACK+[(10,quote('BTC',50100))], ACK+PAIR+END)
        self.assertEqual(self.losses,['stop','restart','invalid','stop'])
        self.assertEqual([p['times'] for p in self.pairs],[[50100,50200],[52310,52410]])
        self.assertEqual([e[3] for e in self.events if e[1]=='quote'],[50100,50200,52310,52410])
