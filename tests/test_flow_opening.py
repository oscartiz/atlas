"""Crossing quotes anchor a UTC cutoff without entering pre-boundary equity."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import flow_opening as opening
import flow_service
import flow_study as study
import journal
import matched_drill
import matched_review as matched
from history import digest, load


class Boundary(TestCase):
    def test_real_opening_uses_published_time_and_no_forward_label(self):
        saved=load(opening.DATA)
        proof=opening.run()
        report=opening.PAGE.read_text().split('const data=',1)[1]
        view,_=json.JSONDecoder().raw_decode(report)
        self.assertFalse(view['synthetic'])
        self.assertEqual(view['checked'],saved['observer']['latest.json']['checked'])
        self.assertLessEqual(proof['publication'],view['checked'])
        self.assertLessEqual(view['checked'],saved['t'])
        self.assertEqual(proof['publication'],view['data'][0]['published'])
        self.assertEqual((proof['training_labels'],proof['scored_forecasts']),(0,0))
        self.assertTrue(all(row['target'] is None for row in view['data'][0]['rows'].values()))

    def test_daily_execution_cannot_be_replaced_by_the_later_ledger(self):
        saved=load(opening.DATA)
        root=Path(self.enterContext(TemporaryDirectory()))
        opening.restore(root,saved)
        db=self.enterContext(closing(opening.flow_feed.open_read(root)))
        self.assertEqual(opening.daily(db,saved)['head'],saved['daily']['head'])
        saved['daily_state']='{}'
        with self.assertRaises((ValueError,KeyError)):
            opening.daily(db,saved)

    def test_only_final_mark_before_midnight_values_existing_positions(self):
        p=matched.registration()
        cut=p['start']
        root=Path(self.enterContext(TemporaryDirectory()))
        db=self.enterContext(closing(journal.connect(root)))
        matched_drill.generate(root,db,p,cut)
        x=opening.baseline(db,p)
        self.assertEqual(x['asof'],cut-matched_drill.STEP)
        self.assertEqual(len(x['accounts']),10)
        self.assertEqual(x['holds'],{})
        anchor=matched.pointers(db,cut)
        self.assertEqual(anchor['crossing'][1],cut)
        at_cut=anchor['crossing'][0]
        # A corrupt crossing will fail the ledger audit but must have no influence on past equity.
        with db:
            db.execute("UPDATE ledger SET body='{}' WHERE id=?",(at_cut,))
        self.assertEqual(x,opening.baseline(db,p))
        with self.assertRaises(ValueError):
            journal.verify(db)
        prior=anchor['anchor'][0]
        mark=json.loads(db.execute('SELECT body FROM ledger WHERE id=?',(prior,)).fetchone()[0])
        mark['shadow_net'][p['primary']]+=.0001
        with db:
            db.execute('UPDATE ledger SET body=? WHERE id=?',(json.dumps(mark),prior))
        with self.assertRaisesRegex(ValueError,'Closing equity mismatch'):
            opening.baseline(db,p)

    def test_enrollment_and_schedule_bind_only_observer_sources(self):
        cfg=study.config()
        proof=study.log.read(opening.ENROLLMENT)
        self.assertTrue(cfg['created']<=proof['created']<cfg['start'])
        self.assertEqual(proof['study'],cfg['id'])
        self.assertEqual(cfg['policy'],matched.registration()['code'])
        self.assertFalse(set(flow_service.files()) & {'atlas.py','gateway.py','paper.py','supervisor.py'})
        schedule=flow_service.schedule()
        self.assertEqual(schedule['ProgramArguments'][-1],'observe')
        self.assertEqual(set(e['Minute'] for e in schedule['StartCalendarInterval']),
                         {a+b for a in range(0,60,15) for b in (0,1,2,4)})
        self.assertNotIn('EnvironmentVariables',schedule)
        self.assertEqual(cfg['id'],digest({k:v for k,v in cfg.items() if k!='id'}))

