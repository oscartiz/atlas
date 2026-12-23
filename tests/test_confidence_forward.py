from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import confidence as c
import confidence_forward as f
import confidence_study as study
import journal
from history import DAY, HOUR, BAR, COINS, canonical, digest, save
from model import EXPERTS


class ForwardScoring(TestCase):
    """Synthetic timestamps and midpoints only. Never access a running account."""

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.files = self.root/f.FOLDER
        self.db = self.enterContext(closing(journal.connect(self.root)))
        self.cfg = f.config()
        self.day = self.cfg['start']
        self.at = self.day+BAR
        self.first = self.at+f.DELAY
        self.last = self.first+DAY
        self.prev = '0'*64
        self.event(self.day-DAY, 'start', {})
        self.rates = {s:[dict(t=self.at+i*BAR,rates=[.00001]*4) for i in range(6*90)]
                      for s in COINS}
        save(self.root/'rolling.gz',self.rates)
        self.assertEqual(self.tick(self.day-1000)['phase'],'scheduled')

    def event(self,t,kind,data):
        raw = canonical(data)
        h = digest([self.prev,t,kind,'','',raw])
        self.db.execute("INSERT INTO ledger(t,kind,coin,message,body,prev,hash) VALUES(?,?,?,?,?,?,?)",
                        (t,kind,'','',raw,self.prev,h))
        self.prev = h

    def tick(self,t):
        with patch.object(f,'now',return_value=t):
            return f.advance(self.db,self.root)

    def mark(self,t,mid=100,missed=0,unsettled=False):
        self.event(t,'mark',dict(model=self.model['id'],policy=self.cfg['policy'],
                   covered=t-self.day-missed,markets={s:dict(mid=mid,oracle=100) for s in COINS},
                   degraded=False, unsettled=unsettled))

    def issue(self,i):
        day = self.day+i*DAY
        m = dict(asof=day,name=c.FAMILY,weights=[1/len(EXPERTS)]*len(EXPERTS),
                 legs={s:dict(confidence=.4,features=dict.fromkeys(EXPERTS,.4),fraction=.1)
                       for s in COINS})
        m['id'] = digest(m)[:16]
        self.model = m
        self.event(day+BAR+1000,'model',m)
        self.mark(day+BAR+1000)
        return self.tick(day+BAR+2000)

    def path(self,omit=-1,unsettled=False):
        self.issue(0)
        self.mark(self.first,100)
        for j in range(1,24):
            if j!=omit:
                self.mark(self.at+j*HOUR,unsettled=unsettled and j==3)
        return self.issue(1)

    def test_live_issue_no_backfill_and_no_writes_to_paper(self):
        self.issue(0)
        prior = self.db.total_changes
        self.db.execute('PRAGMA query_only=ON')
        saved = self.tick(self.at+3000)
        self.assertEqual(saved['issued'],1)
        self.assertEqual(self.db.total_changes,prior)
        self.assertFalse(saved['trading_enabled'])
        self.assertEqual(self.tick(self.first+DAY)['phase'],'invalid')
        self.assertEqual(len(list(self.files.glob('*forecast.json'))),1)
        self.assertEqual(self.tick(self.first+DAY+1)['issued'],1)

    def test_issued_before_price_and_eligible_only_after_maturity(self):
        day_two = self.path()
        self.assertEqual(day_two['latest']['data']['training'],digest(c.fit(self.cfg['rows'],self.day+DAY)))
        self.mark(self.last,110)
        self.assertEqual(self.tick(self.last+f.GRACE-1)['days'],0)
        scored = self.tick(self.last+f.GRACE)
        self.assertEqual(scored['issued'],2)
        self.assertEqual(scored['days'],1)
        net = c.label(1,100,110,[(.00001,100)]*24)['net']
        self.assertEqual(scored['observed']['active']['wins'],2)
        self.assertAlmostEqual(scored['observed']['active']['mean'],net)
        day_three = self.issue(2)
        new = [dict(coin=s,day=self.day,band=3,net=net) for s in COINS]
        fitted = c.fit(self.cfg['rows']+new,self.day+2*DAY)
        self.assertEqual(day_three['latest']['data']['training'],digest(fitted))
        report = f._inspect(self.db,self.root,self.at+2*DAY+3000,self.cfg,verify=True)
        self.assertEqual(report['head'],day_three['head'])
        self.rates['BTC'][2]['rates'][1] = .0001
        save(self.root/'rolling.gz',self.rates)
        with self.assertRaisesRegex(ValueError,'replay mismatch'):
            f._inspect(self.db,self.root,self.at+2*DAY+3000,self.cfg,verify=True)

    def test_hole_rejects_entire_day(self):
        self.path(omit=12)
        self.mark(self.last,110)
        with self.assertRaisesRegex(ValueError,'reference'):
            self.tick(self.last+f.GRACE)
        self.assertEqual(self.tick(self.at+2*DAY+f.DELAY)['phase'],'invalid')

    def placeholder(self,degraded):
        model = dict(name=c.FAMILY,asof=self.day,id=f'protect-{self.day}',legs={
            s:dict(fraction=0.,confidence=0.,regime='Unavailable',reason='Protective exit')
            for s in COINS})
        self.event(self.at,'model',model)
        self.event(self.at,'mark',dict(model=model['id'],policy=self.cfg['policy'],degraded=degraded))

    def test_recovered_forecast_follows_protective_placeholder(self):
        self.placeholder(True)
        with self.assertRaises(ValueError):
            self.tick(self.at+1)
        report = self.issue(0)
        self.assertEqual(report['issued'],1)
        self.assertEqual(report['latest']['data']['model'],self.model['id'])
        self.assertEqual(f._inspect(self.db,self.root,self.first,self.cfg,verify=True)['issued'],1)

    def test_competing_forecast_is_not_ignored(self):
        self.placeholder(False)
        with self.assertRaisesRegex(ValueError,'competing'):
            self.issue(0)
        self.assertEqual(self.tick(self.first)['phase'],'invalid')

    def test_low_coverage_cannot_be_credited(self):
        self.path()
        self.mark(self.last,101,missed=HOUR)
        with self.assertRaisesRegex(ValueError,'coverage'):
            self.tick(self.last+f.GRACE)

    def test_unsettled_reference_is_not_replaced(self):
        self.path(unsettled=True)
        self.mark(self.last,101)
        with self.assertRaisesRegex(ValueError,'reference'):
            self.tick(self.last+f.GRACE)

    def test_altered_record_and_wrong_trial_rejected(self):
        self.issue(0)
        target = next(self.files.glob('*forecast.json'))
        with self.assertRaises(FileExistsError):
            f._put(target,{'replacement':True})
        target.write_text('{"id":"different"}')
        self.assertEqual(f.display(self.db,self.root,self.first)['phase'],'unavailable')
        self.db.execute("UPDATE ledger SET hash='other' WHERE kind='start'")
        with self.assertRaisesRegex(ValueError,'binding'):
            self.tick(self.first)

    def test_cutoff_passed_during_write_and_future_evidence(self):
        with patch.object(f,'_put',side_effect=OSError):
            with self.assertRaises(OSError):
                self.issue(0)
        with patch.object(f,'now',side_effect=[self.at+3000,self.first]):
            with self.assertRaisesRegex(ValueError,'deadline'):
                f.advance(self.db,self.root)
        self.assertEqual(self.tick(self.at+4000)['issued'],1)
        with self.assertRaisesRegex(ValueError,'future observation'):
            self.tick(self.at-1)

    def test_90_day_synthetic_clock_includes_all_observations(self):
        self.issue(0)
        self.mark(self.first,100)
        for i in range(90):
            for j in range(1,24):
                self.mark(self.at+DAY*i+j*HOUR)
            if i<89:
                self.issue(i+1)
            else:
                self.mark(self.at+DAY*90)
            self.mark(self.last+DAY*i,100+(i+1)%2)
            t = self.last+DAY*i+f.GRACE
            self.tick(t)
        complete = f._inspect(self.db,self.root,t,self.cfg,verify=True)
        self.assertEqual(complete['phase'],'complete')
        self.assertEqual(complete['observed']['active']['n'],180)
        self.assertFalse(complete['trading_enabled'])

    def test_disk_delay_and_interrupted_publication_are_never_credited(self):
        with patch.object(f,'_put',side_effect=OSError):
            with self.assertRaises(OSError):
                self.issue(0)
        early = self.at+3000
        with patch.object(f,'now',side_effect=[early,early,self.first]):
            with self.assertRaisesRegex(ValueError,'publication deadline'):
                f.advance(self.db,self.root)
        self.assertFalse(list(self.files.glob('*forecast.json')))
        with patch.object(f,'now',side_effect=[early,early,early,self.first]):
            with self.assertRaisesRegex(ValueError,'late publication'):
                f.advance(self.db,self.root)
        self.assertEqual(f.display(self.db,self.root,self.first+1)['phase'],'unavailable')
        receipt = next(self.files.glob('*forecast.receipt'))
        receipt.rename(receipt.with_suffix('.interrupted'))
        self.assertEqual(f.display(self.db,self.root,self.first+1)['phase'],'unavailable')


class HistoricalScoring(TestCase):
    def test_24_payments_start_after_entry_and_include_terminal_hour(self):
        bars = [dict(t=BAR+i*HOUR,o=99 if i else 100,c=101 if i==23 else 100,
                     rates=[.0001 if i==23 else 0]) for i in range(25)]
        bars[24]['rates']=[.001]
        long = study.observation(bars,0,24,1)
        self.assertAlmostEqual(long['funding'],-.000101)
        self.assertAlmostEqual(long['gross'],.01)
        with self.assertRaises(ValueError):
            study.observation(bars[:-2],0,24,1)

    def test_protocol_seed_and_incumbent_locked(self):
        cfg = f.config()
        self.assertEqual(cfg['plan'],study.protocol()['id'])
        self.assertEqual(len(cfg['rows']),358)
        self.assertEqual(len({(x['day'],x['coin']) for x in cfg['rows']}),358)
        self.assertLess(max(x['day'] for x in cfg['rows']),cfg['start']-2*DAY)
        self.assertEqual(cfg['historical']['active']['n'],213)
