"""Offline checks of subscription scope, quote clocks, market precision and pairing."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import touch_feed as f
import touch_analysis as analysis
import touch_proof as proof
import touch_view as view
import touch_service as service

BTC=['46100.0','1','46101.0','0.03001']
ETH=['1540.1','1.0002','1540.2','2']
T=100000


def frame(coin='BTC',stamp=T,values=BTC):
    return dict(channel='bbo',data=dict(coin=coin,time=stamp,bbo=[
        dict(px=values[0],sz=values[1],n=1),dict(px=values[2],sz=values[3],n=2)]))


def quote(c='BTC',t=T):
    return f.message(json.dumps(frame(c,t,BTC if c=='BTC' else ETH)))


def opened():
    s=f.blank()
    for x in [['join','d'*24],['ack','BTC'],['ack','ETH']]:
        f.advance(s,T,x,{})
    return s


class Wire(TestCase):
    def test_bbo_only_on_expected_contracts(self):
        self.assertEqual(quote(),['quote','BTC',T,BTC,[1,2]])
        for value in ('{}','[]',b'{}','null','not json','{"channel":"bbo","channel":"pong"}',
                      '{"channel":"pong"}'+' '*4100,
                      json.dumps(frame('SOL')),json.dumps(frame('BTC',True)),
                      json.dumps(dict(channel='bbo',data=dict(time=T,coin='BTC',bbo=[None,None]))),
                      json.dumps(dict(channel='subscriptionResponse',data=dict(
                            method='subscribe',subscription=dict(type='trades',coin='BTC'))))):
            with self.assertRaises(ValueError):
                f.message(value)

    def test_rejects_crossed_booleans_off_lot_and_bad_ticks(self):
        for i,value in [(0,'46102'),(0,'46100.1'),(1,'1.000009'),(2,'0'),(2,True),
                        (0,'nan'),(1,'-2'),(0,'1e5'),(0,46100.0)]:
            pair=BTC.copy()
            pair[i]=value
            with self.assertRaises(ValueError):
                f.ladder('BTC',pair,[1,1])
        for counts in ([1,0],[True,1],[1,1,2],[1,-2]):
            with self.assertRaises(ValueError):
                f.ladder('BTC',BTC,counts)
        f.ladder('BTC',['101000','1','101001','2'],[1,2])

    def test_skew_retires_older_leg_and_pairs_consume_both_quotes(self):
        s,p=opened(),{}
        self.assertIsNone(f.advance(s,T,quote(),p))
        self.assertIsNone(f.advance(s,T+401,quote('ETH',T+401),p))
        self.assertEqual(set(p),{'ETH'})
        pair=f.advance(s,T+1100,quote('BTC',T+801),p)
        self.assertEqual(pair,([T+801,T+401],{'BTC':BTC,'ETH':ETH}))
        self.assertFalse(p)
        self.assertIsNone(f.advance(s,T+1200,quote('BTC',T+810),p))
        with self.assertRaises(ValueError):
            f.advance(s,T+1200,quote('ETH',T+401),p)

    def test_no_quote_can_predate_ack_or_exceed_age(self):
        s=f.blank()
        with self.assertRaises(ValueError):
            f.advance(s,T,quote(),{})
        f.advance(s,T,['join','a'*24],{})
        with self.assertRaises(ValueError):
            f.advance(s,T,quote(),{})
        s=opened()
        for t in (T-1,T+1501):
            with self.assertRaises(ValueError):
                f.advance(s,t,quote(),{})
        p={}
        f.advance(s,T+1500,quote(),p)
        self.assertIsNone(f.advance(s,T+1501,quote('ETH',T+1),p))
        self.assertNotIn('BTC',p)

    def test_account_stale_out_of_order_and_next_funding_hour(self):
        snap=dict(through=T)
        self.assertTrue(f.account_ok(snap,T+90000,[T+89000,T+89001]))
        self.assertFalse(f.account_ok(snap,T+90001,[T+89000,T+89001]))
        self.assertFalse(f.account_ok(snap,T+500,[T-1,T+1]))
        self.assertFalse(f.account_ok(dict(through=f.HOUR-10),f.HOUR,[f.HOUR-1,f.HOUR]))
        self.assertFalse(f.account_ok(None,T,[T,T]))


class Evidence(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=proof.load(proof.DATA)

    def test_recorded_drill_and_display_match(self):
        summary,v=proof.run()
        self.assertEqual(len(summary['recovery']),2)
        self.assertEqual([r['reason'] for r in summary['recovery']],['restart','planned'])
        self.assertEqual([r['gap_ms'] for r in summary['recovery']],[21937,2708])
        self.assertEqual(summary['links'],4)
        self.assertEqual((v['stats']['pairs'],v['stats']['thin'],v['stats']['costed']),(677,68,609))
        self.assertEqual(analysis.current(v,v['stats']['end']),'Feed unavailable')
        self.assertEqual(view.PAGE.read_bytes(),view.render(view.compact(v)))
        self.assertFalse(summary['orders_sent'] or summary['approved_for_trading'] or summary['paper_hours'])

    def test_valid_cut_then_stale_ledger_and_quote(self):
        data=analysis.inspect(self.raw['rows'][:2])
        t=data['stats']['end']
        self.assertEqual(analysis.current(data,t),'Observing')
        self.assertEqual(analysis.current(data,t+12001),'Feed unavailable')
        data['points'][-1]['metrics']=None
        self.assertEqual(analysis.current(data,t),'Account unavailable')
        data['points'][-1]['t']-=13000
        self.assertEqual(analysis.current(data,t),'Waiting for fresh quotes')

    def test_counterfeit_market_inventory_and_rehashed_quote_rejected(self):
        for field in ('peak','day_open','cash'):
            x=deepcopy(self.raw['rows'][:2])
            item=x[-1]
            body=item['payload']
            body['base']['account'][field]+=1
            item['hash']=f.digest([item['seq'],item['prev'],body])
            if field=='peak' or field=='cash':
                with self.assertRaises(ValueError):
                    analysis.inspect(x)
            else:
                with self.assertRaises(ValueError):
                    f.replay(body)
        row=deepcopy(self.raw['rows'][0])
        event=next(x for x in row['payload']['events'] if x[1]=='quote')
        event[4][0]='1.0'
        row['hash']=f.digest([row['seq'],row['prev'],row['payload']])
        with self.assertRaises(ValueError):
            analysis.inspect([row])

    def test_primary_marker_and_policy(self):
        with TemporaryDirectory() as tmp:
            state=json.loads(self.raw['paper']['checkpoint'][0][1])
            ledger=self.raw['paper']['ledger'][-2:][::-1]
            folder=Path(tmp)
            account=f.extract(state,ledger,folder)
            self.assertEqual(account['seq'],ledger[0][0])
            (folder/'operator-stop').write_text('stop')
            with self.assertRaises(ValueError):
                f.extract(state,ledger,folder)
            (folder/'operator-stop').write_text('clear')
            state['a']['cash']+=1
            with self.assertRaises(ValueError):
                f.extract(state,ledger,folder)

    def test_deployment_lacks_execution_and_trial_writes(self):
        manifest=service.manifest()
        self.assertTrue(manifest and all(k.startswith('websocket') for k in manifest))
        self.assertFalse(set(service.FILES)&{'gateway.py','journal.py','atlas.py','supervisor.py','rehearsal.py'})
        config=service.config()
        self.assertTrue(config['KeepAlive'])
        self.assertIn('-I',config['ProgramArguments'])
        self.assertIn('-S',config['ProgramArguments'])
        self.assertEqual(config['ProgramArguments'][-1],'observe')
        self.assertEqual(config['Umask'],0o077)

