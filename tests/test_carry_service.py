"""Installation boundary, health projection and recorded data preflight."""
from pathlib import Path
import json
import plistlib
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import carry_service as service
import carry_view as view
import carry_forward as cf
import carry_proof as proof
from history import DAY,digest


class Observer(TestCase):
    def test_portable_enrollment_is_bound_to_an_empty_study(self):
        plan=cf.config()
        bundle=cf.log.read(proof.ARCHIVE)
        self.assertEqual(proof.verify(bundle,plan)['initial_forecasts'],0)
        for change in (dict(issued=1),dict(approved_for_trading=True),
                       dict(updated=cf.BEGIN),dict(head='other')):
            initial=dict(bundle['initial'],**change)
            del initial['id']
            initial['id']=digest(initial)
            with self.assertRaises(ValueError):
                proof.verify(dict(bundle,initial=initial),plan)

    def test_collection_matches_a_known_day_without_credit(self):
        proof=json.loads((cf.EVIDENCE/'carry-feed-check.json').read_text())
        self.assertIs(proof['contributes_to_study'],False)
        self.assertEqual((proof['start'],proof['end']),(cf.u.END-DAY,cf.u.END))
        self.assertLess(proof['recorded'],cf.BEGIN)
        seed=cf.history_seed()
        self.assertEqual(set(proof['rows']),set(cf.COINS))
        for c,row in proof['rows'].items():
            h=digest(seed[c][-6:])
            self.assertEqual(row,dict(source=h,observed=h,same=True,spot=6,perp=6,rates=24))

    def test_agent_only_runs_the_isolated_observer(self):
        job=plistlib.loads(plistlib.dumps(service.schedule()))
        self.assertEqual(job['ProgramArguments'],[sys.executable,'-B','-u',
                         str(cf.WORKER/'carry_forward.py'),'observe'])
        self.assertTrue(job['RunAtLoad'])
        self.assertEqual(job['StartInterval'],300)
        self.assertFalse(set(service.files()) & {'paper.py','journal.py','service.py','atlas.py',
                                                   'pair_forward.py','pair_service.py','testnet.py'})

    def test_isolated_enrollment_detects_stale_and_unbound_records(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            planpath=base/'protocol.json'
            root=base/'private'
            t=cf.BEGIN-3600000
            self.assertIsNone(view.display(t,root,planpath))
            root.mkdir()
            p=cf.log.publish(planpath,dict(created=t-1,study=cf.spec()))
            with patch.object(cf,'now',return_value=t),patch.object(cf.log,'now',return_value=t):
                cf.enrollment(root,p,create=True)
                state=cf.tick(root,p)
            self.assertEqual(view.display(t,root,planpath)['phase'],'scheduled')
            self.assertEqual(view.display(t+900001,root,planpath)['phase'],'stale')
            for changes in (dict(approved_for_trading=True),dict(study='other'),dict(samples=181)):
                cf.log.publish(root/'latest.json',dict(state,**changes),replace=True)
                self.assertEqual(view.display(t,root,planpath)['phase'],'unavailable')
