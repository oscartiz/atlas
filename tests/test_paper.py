import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import json

import journal
import lab
import model
import liquidations
import paper
import risk
import history
import research
from history import BAR, DAY, HOUR, COINS

T = 20000*DAY + BAR+90000


def book(t,px=100.):
    return {c:dict(t=t,mark=px,oracle=px,bids=[[px*.99995,5000]],asks=[[px*1.00005,5000]],
               volume=1e9,oi=1e5,funding=0,decimals=5) for c in COINS}


def proposal(t,weight=.15):
    d = (t-BAR)//DAY*DAY
    return {'Example':dict(name='Example',id=str(d),asof=d,legs={
        c:dict(fraction=weight,confidence=.7,regime='Range',reason='test') for c in COINS})}


class Engine(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = journal.connect(self.root)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def tick(self,t,price=100.,weight=.15,events=None,**kw):
        return paper.apply(self.db,t,proposal(t,weight),book(t,price),events or {},None,t,**kw)

    def count(self,kind):
        return self.db.execute('SELECT COUNT(*) FROM ledger WHERE kind=?',(kind,)).fetchone()[0]

    def test_restart_and_idempotence(self):
        self.tick(T)
        self.assertEqual(self.count('fill'),2)
        self.db.close()
        self.db = journal.connect(self.root)
        self.tick(T+60000)
        self.assertEqual(self.count('fill'),2)
        with self.assertRaises(ValueError):
            self.tick(T+60000)
        journal.verify(self.db)

    def test_mid_commit_crash(self):
        def crash():
            raise OSError('simulated disk failure')
        with self.assertRaises(OSError):
            self.tick(T,fault=crash)
        self.assertEqual(self.count('fill'),0)
        self.assertFalse(journal.read(self.db)['started'])
        self.tick(T+60000)
        journal.verify(self.db)

    def test_halt_stays_flat(self):
        self.tick(T)
        journal.stop(self.db)
        with self.assertRaises(ValueError):
            journal.stop(self.db,True)
        self.assertEqual(self.tick(T+30000)['gross'],0)
        self.assertEqual(self.tick(T+50000)['gross'],0)
        journal.stop(self.db,True)
        self.assertEqual(self.tick(T+70000)['gross'],0)

    def test_reconnect_and_gap(self):
        self.tick(T)
        journal.error(self.db,TimeoutError('feed timeout'))
        self.tick(T+60000)
        self.tick(T+600000)
        self.assertEqual(journal.read(self.db)['covered'],0)
        self.assertEqual(self.count('gap'),1)
        self.assertEqual(self.count('recovery'),1)
        self.tick(T+660000)
        self.assertEqual(journal.read(self.db)['covered'],60000)

    def test_funding_after_exit(self):
        self.tick(T)
        self.assertEqual(self.tick(T+HOUR)['gross'],0)
        self.assertEqual(len(journal.read(self.db)['obligations']),2)
        rates = {c:{T//HOUR*HOUR+HOUR:.001} for c in COINS}
        self.tick(T+HOUR+60000,events=rates)
        self.tick(T+HOUR+120000,events=rates)
        self.assertEqual(self.count('funding'),2)
        self.assertAlmostEqual(journal.read(self.db)['a']['funding'],-3.)
        journal.verify(self.db)

    def test_historical_funding_catchup(self):
        self.tick(T)
        rates = {c:{T//HOUR*HOUR+i*HOUR:.001 for i in (1,2,3)} for c in COINS}
        self.tick(T+3*HOUR,events=rates)
        self.assertEqual(self.count('funding'),6)
        self.assertAlmostEqual(journal.read(self.db)['a']['funding'],-9.)
        journal.verify(self.db)

    def test_loss_stop(self):
        self.tick(T)
        self.assertEqual(self.tick(T+60000,92)['gross'],0)
        self.assertTrue(journal.read(self.db)['a']['daily_stop'])

    def test_corruption(self):
        self.tick(T)
        with self.db:
            self.db.execute("UPDATE ledger SET message='modified' WHERE id=1")
        with self.assertRaises(ValueError):
            journal.verify(self.db)

    def test_stale_and_recovery(self):
        with self.assertRaises(ValueError):
            paper.apply(self.db,T,proposal(T),book(T-99999),{},None,T)
        self.assertEqual(self.count('fill'),0)
        self.tick(T)
        self.assertEqual(self.count('fill'),2)

    def test_entry_deferral_on_bad_depth(self):
        snap = book(T)
        snap['BTC']['asks'] = [[100.10,500]]
        paper.apply(self.db,T,proposal(T),snap,{},None,T)
        self.assertEqual(self.count('fill'),1)
        self.tick(T+60000)
        self.assertEqual(self.count('fill'),2)

    def test_simultaneous_incumbent_and_shadow(self):
        fc = proposal(T)
        fc['challenger'] = proposal(T,-.1)['Example']
        fc['challenger']['name'] = 'challenger'
        paper.apply(self.db,T,fc,book(T),{},None,T)
        s = journal.read(self.db)
        self.assertLess(s['shadows']['challenger']['a']['pos']['BTC']['qty'],0)
        self.assertGreater(s['a']['pos']['BTC']['qty'],0)
        journal.verify(self.db)

    def test_large_liquidations(self):
        liq = dict(t=T,totals={c:dict(long=4e6,short=0.) for c in COINS})
        self.assertEqual(paper.apply(self.db,T,proposal(T),book(T),{},liq,T)['gross'],0)

    def test_optional_liquidation_data(self):
        raw=dict(asOf='2024-01-01T00:00:00Z',window='1h',complete=True,
                 byCoin=[dict(coin='BTC',longUsd=50,shortUsd=60)])
        z=liquidations.parse(raw,1704067200000)
        self.assertEqual(z['totals']['BTC']['short'],60)
        with self.assertRaises(ValueError):
            liquidations.parse(raw,T)

    @unittest.skipUnless(research.REPORT.exists(),'requires frozen evaluation')
    def test_pretrained_daily_forecast(self):
        data = history.load()
        xs = lab.forecasts(data,paper.evidence()['selected'])
        self.assertEqual(len(xs),7)
        for name in lab.PRIORS:
            self.assertEqual(xs[name],model.current(data,name))

    def test_atomic_extension_after_second_instrument_failure(self):
        feed = paper.Feed.__new__(paper.Feed)
        feed.data = {c:[dict(t=T)] for c in COINS}
        feed.path = self.root/'test.gz'
        feed.report = dict(selected='Example')
        def fail(c,start,end):
            if c=='ETH':
                raise TimeoutError('second market missing')
            return [dict(t=start)]
        with patch('history.download',side_effect=fail):
            with self.assertRaises(TimeoutError):
                feed.refresh(T+BAR)
        self.assertEqual(len(feed.data['BTC']),1)
        self.assertFalse(feed.path.exists())
        with patch('history.download',return_value=[dict(t=T+BAR)]),patch('lab.forecasts',return_value=proposal(T)):
            feed.refresh(T+BAR)
        self.assertEqual(feed.data['BTC'],feed.data['ETH'])
        self.assertEqual(len(feed.data['ETH']),2)

    def test_independent_risk_exit(self):
        self.tick(T)
        feed = paper.Feed.__new__(paper.Feed)
        feed.report = dict(selected='Example')
        feed.fc = None
        journal.stop(self.db)
        with patch.object(feed,'refresh',side_effect=TimeoutError('history')),patch(
                'paper.now',return_value=T+30000),patch('market.snapshots',return_value=book(T+30000)):
            self.assertEqual(feed.step(self.db)['gross'],0)
        self.assertIn('Forecast unavailable',journal.read(self.db)['error'])
        self.assertTrue(journal.read(self.db)['a']['halt'])
        journal.verify(self.db)

    def test_emergency_exit_precedes_spread(self):
        self.tick(T)
        snap = book(T+60000)
        snap['BTC'].update(bids=[[99.95,5000]],asks=[[100.055,5000]],funding=.001)
        paper.apply(self.db,T+60000,proposal(T),snap,{},None,T)
        self.assertEqual(journal.read(self.db)['a']['pos']['BTC']['qty'],0)

    def test_pending_stop_persists_past_new_day_and_new_model(self):
        self.tick(T)
        start = T+DAY-120000
        snap = book(start)
        snap['BTC'].update(bids=[[99.,5000]],funding=.001)
        rates = {c:{T//HOUR*HOUR+i*HOUR:0. for i in range(1,25)} for c in COINS}
        paper.apply(self.db,start,proposal(T),snap,rates,None,T)
        self.assertIn('BTC',journal.read(self.db)['exits'])
        self.tick(T+DAY,events=rates)
        self.assertEqual(journal.read(self.db)['a']['pos']['BTC']['qty'],0.)

    def test_curve_index_tamper(self):
        self.tick(T)
        with self.db:
            self.db.execute('UPDATE curve SET covered=covered+800000')
        with self.assertRaises(ValueError):
            journal.verify(self.db)

    def test_archive_and_empty_dashboard(self):
        import atlas
        report = paper.evidence()
        self.assertFalse(atlas.status(self.db,report)['healthy'])
        self.tick(T)
        atlas.archive(self.db,report,self.root)
        with journal.sqlite3.connect(self.root/'daily.sqlite3') as backup:
            self.assertEqual(journal.verify(self.db),journal.verify(backup))
        backup.close()
        self.assertFalse((self.root/'paper-720h.json').exists())

    def test_forward_credits_delayed_funding_to_prior_episode(self):
        import forward
        self.tick(T)
        self.tick(T+HOUR)
        interim = forward.summarize(self.db,journal.read(self.db),T+HOUR)
        self.assertIsNone(interim['net_per_closed_trade'])
        rates = {c:{T//HOUR*HOUR+HOUR:.001} for c in COINS}
        self.tick(T+HOUR+60000,events=rates)
        s = journal.read(self.db)
        result = forward.summarize(self.db,s,T+HOUR+60000)
        self.assertEqual(result['closed_trades'],2)
        self.assertAlmostEqual(result['closed_net'],s['a']['cash']-10000)
        self.assertEqual(result['open_cash_flow'],0.)
        self.assertIsNone(result['primary']['sharpe'])

    def test_independent_shadow_replay(self):
        fc = proposal(T)
        fc['new'] = dict(proposal(T,-.10)['Example'],name='new')
        paper.apply(self.db,T,fc,book(T),{},None,T)
        rates = {c:{T//HOUR*HOUR+HOUR:.001} for c in COINS}
        paper.apply(self.db,T+HOUR,fc,book(T+HOUR),rates,None,T)
        self.assertEqual(journal.verify(self.db)['accounts_verified'],2)
        with journal.transaction(self.db,T+HOUR+1) as (s,emit):
            s['shadows']['new']['a']['cash']+=1.
        with self.assertRaisesRegex(ValueError,'new cash reconciliation failed'):
            journal.verify(self.db)

    def test_new_shadow_cannot_inherit_prior_uptime(self):
        self.tick(T)
        self.tick(T+60000)
        fc = proposal(T)
        fc['new'] = dict(proposal(T,-.10)['Example'],name='new')
        paper.apply(self.db,T+120000,fc,book(T+120000),{},None,T)
        review = journal.read(self.db)['review']
        self.assertAlmostEqual(review['rows'][0]['hours'],2/60)
        self.assertEqual(review['rows'][1]['hours'],0)
        self.assertEqual(journal.verify(self.db)['accounts_verified'],2)

    def test_journal_rejects_extra_coverage_even_with_valid_checkpoint(self):
        self.tick(T)
        with journal.transaction(self.db,T+1) as (s,emit):
            s['covered'] = 100000000000
        with self.assertRaisesRegex(ValueError,'uptime'):
            journal.verify(self.db)
