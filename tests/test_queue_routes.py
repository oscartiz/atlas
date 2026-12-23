"""Synthetic feed integrity and symmetric execution tests. Never opens a socket."""
from copy import deepcopy
from decimal import Decimal as D
import json
from unittest import TestCase
from unittest.mock import patch

import queue_capture as c
import queue_model as m
import queue_score as s
from history import digest

T=1_800_000_000_000


def quote(when,coin='BTC',levels=('46000','0.003','46001','0.005')):
    return [T+when+20,'q',coin,T+when,*levels]


def execution(events=None):
    book=[quote(-100),quote(500),quote(5000,levels=('45995','0.005','45996','0.005'))]
    if events is not None:
        book+=events
    return m.row(T,'BTC','buy',sorted(book))


def trades(**edits):
    r=dict(coin='BTC',side='A',px='46000',sz='0.01',tid=12,time=T,
           users=['unneeded1','unneeded2'],hash='unneeded3')
    return json.dumps(dict(channel='trades',data=[dict(r,**edits)]))


class Feed(TestCase):
    def test_deduplicates_without_persisting_users(self):
        p=c.Parse(T-300)
        got=p.parse(T+100,trades())
        self.assertEqual(got,[[T+100,'p','BTC',T,'A','46000','0.01',12]])
        self.assertFalse(p.parse(T+300,trades()))
        self.assertEqual(p.ignored['duplicate'],1)
        self.assertNotIn('unneeded',json.dumps(got))
        with self.assertRaises(ValueError):
            p.parse(T+350,trades(sz='0.02'))

    def test_identity_has_symbol_and_time(self):
        p=c.Parse(T-300)
        self.assertTrue(p.parse(T+100,trades()))
        self.assertTrue(p.parse(T+110,trades(coin='ETH')))
        self.assertTrue(p.parse(T+130,trades(time=T+100)))
        self.assertFalse(p.parse(T+140,trades(time=T-20000)))
        self.assertEqual(p.ignored['preconnection'],1)

    def test_malformed_print_rejected(self):
        for edit in [dict(side='sell'),dict(side=''),dict(tid=True),dict(tid=-2),
                     dict(px='NaN'),dict(px='46000.3'),dict(sz='0.000001'),
                     dict(time=T+501),dict(coin='BTC-USD')]:
            with self.subTest(edit=edit),self.assertRaises(ValueError):
                c.Parse(T-300).parse(T+100,trades(**edit))
        with self.assertRaises(ValueError):
            c.Parse(T).parse(T+100,'{"channel":"trades","data":[],"data":[]}')

    def test_ack_and_quote_identity(self):
        p=c.Parse(T-100)
        ack=json.dumps(dict(channel='subscriptionResponse',data=dict(method='subscribe',
                       subscription=dict(type='bbo',coin='BTC'))))
        self.assertEqual(p.parse(T,ack),[])
        with self.assertRaises(ValueError):
            p.parse(T,ack)
        def msg(bid):
            return json.dumps(dict(channel='bbo',data=dict(coin='BTC',time=T,
                      bbo=[dict(px=bid,sz='1',n=2),dict(px='46001',sz='0.2',n=1)])))
        self.assertEqual(len(p.parse(T+25,msg('46000'))),1)
        self.assertEqual(p.parse(T+30,msg('46000')),[])
        with self.assertRaises(ValueError):
            p.parse(T+35,msg('45999'))

    def test_changed_resealed_session_fails(self):
        raw=dict(plan='abc',began=T-2000,ended=T+480000,
                 sessions=[dict(start=T-1000,end=T+5000,events=[quote(-100),quote(400)])])
        plan=dict(id='abc',t=T-5000,start=T)
        c.verify(dict(**raw,hash=digest(raw)),plan)
        for new in (quote(400),quote(-500)):
            copy=deepcopy(raw)
            copy['sessions'][0]['events'].append(new)
            with self.assertRaises(ValueError):
                c.verify(dict(**copy,hash=digest(copy)),plan)

    def test_no_read_from_another_session(self):
        sessions=[dict(start=T-5000,end=T+3000,events=[quote(-100),quote(500)]),
                  dict(start=T+4000,end=T+10000,events=[quote(5000)])]
        rows=m.replay(dict(sessions=sessions),dict(start=T))
        self.assertTrue(all(r['reason']=='session' for r in rows))
        result=m.summarize(rows)
        self.assertFalse(result['further_study'] or result['approved_for_trading'])
        self.assertIsNone(result['total']['paths']['Queue']['savings_bp'])

    def test_ws_exception_never_leaves_open_session(self):
        class Client:
            def read(self):
                raise ConnectionError('disconnected')
        with patch.object(c,'now',return_value=T):
            self.assertIsNone(c.observe(Client(),T+5000))


class Routes(TestCase):
    def test_immediate_cost_has_no_delay_component(self):
        r=execution()
        self.assertNotEqual(r['arrival'][6],r['fallback'][6])
        self.assertEqual(set(s.cost_change(r,'Cross').values()),{0.})
        self.assertEqual(s.diagnostics([r],dict(total=m.results([r])))['Cross']
                         ['attribution_bp']['delayed_price'],0.)

    def test_partial_passive_decomposition(self):
        x=execution([[T+920,'p','BTC',T+900,'A','46000','0.004',9]])
        self.assertEqual(D(x['paths']['Through']['maker']),0)
        self.assertEqual(D(x['paths']['Queue']['maker']),D('.001'))
        self.assertEqual(D(x['paths']['Front']['maker']),D('.002'))
        benefit=s.cost_change(x,'Queue')
        self.assertGreater(benefit['fees'],0)
        self.assertGreater(benefit['passive_price'],0)
        self.assertGreater(benefit['delayed_price'],0)
        self.assertAlmostEqual(benefit['net'],m.basis(x,'Cross')-m.basis(x,'Queue'))
        self.assertLess(s.post_fill(x,'Queue'),0)
        self.assertIsNone(s.post_fill(x,'Through'))

    def test_no_changed_touch_fill(self):
        x=m.row(T,'BTC','buy',[quote(-100),quote(500,levels=('45999','0.003','46001','0.005')),
                           [T+940,'p','BTC',T+900,'A','45998','0.09',9],quote(5000)])
        self.assertFalse(x['joined'])
        self.assertTrue(all(D(v['maker'])==0 for v in x['paths'].values()))

    def test_five_bp_collar_inclusive_and_crossing_size(self):
        touch=('45999','1','46000','1')
        for price,volume,why in [('46023','1',None),('46024','1','price'),('46023','0.001','depth')]:
            x=m.row(T,'BTC','buy',[quote(-100,levels=touch),quote(500,levels=touch),
                    quote(5000,levels=('45999','0.003',price,volume))])
            self.assertEqual(s.shortfall(x,'Queue'),why)
            if why:
                with self.assertRaises(ValueError):
                    s.cost_change(x,'Queue')
                self.assertIsNone(m.results([x])['paths']['Queue']['savings_bp'])
                self.assertEqual(m.results([x])['paths']['Queue']['misses'],1)

    def test_fills_never_exceed_requested_quantity(self):
        r=execution([[T+3520,'p','BTC',T+3500,'A','45999','9',23]])
        self.assertEqual(D(r['late']),9)
        for k,v in r['paths'].items():
            self.assertEqual(sum(D(v[x]) for x in ('maker','taker','left')),D('.002'))
            if k!='Cross':
                self.assertEqual(D(v['maker']),D('.002'))
                self.assertFalse(D(v['taker']))

    def test_missing_clock_quotes(self):
        for events,reason in [([], 'initial'),([quote(-1600)],'initial'),
                     ([quote(-100),quote(1881)],'arrival'),
                     ([quote(-100),quote(500),quote(6381)],'fallback')]:
            self.assertEqual(m.row(T,'BTC','buy',events)['reason'],reason)

    def test_reconciliation_catches_changed_cost(self):
        r=execution()
        r['paths']['Queue']['cost']='0'
        with self.assertRaises(ValueError):
            s.cost_change(r,'Queue')

    def test_rejects_missing_slots_and_never_approves(self):
        all_rows=m.replay(dict(sessions=[]),dict(start=T))
        with self.assertRaises(ValueError):
            m.summarize(all_rows[:-1])
        checks=m.summarize(all_rows)
        self.assertEqual(checks['paper_hours'],0)
        self.assertFalse(checks['approved_for_trading'] or checks['orders'] or checks['signed'])
