from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import atlas
from history import DAY, HOUR
import journal
import paper


class Readiness(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.db = journal.connect(Path(self.temp.name))
        self.end = 20000*DAY
        self.report = paper.evidence()

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def gates(self,covered,prior=0,age=0,halt=None):
        with journal.transaction(self.db,self.end) as (s,emit):
            s.update(started=self.end-90*DAY,last_ok=self.end-age,covered=covered)
            s['a']['halt'] = halt
            self.db.execute('INSERT OR REPLACE INTO curve VALUES(?,?,?)',(self.end-30*DAY,10000,prior))
        with patch('atlas.now',return_value=self.end):
            report = atlas.status(self.db,self.report)
            return {g['name']:g['ok'] for g in report['gates']}

    def test_coverage_needs_healthy_elapsed_observations(self):
        self.assertFalse(self.gates(0)['30 paper days'])
        self.assertFalse(self.gates(720*HOUR-1)['30 paper days'])
        self.assertFalse(self.gates(720*HOUR,prior=24*HOUR)['30 paper days'])
        self.assertFalse(self.gates(720*HOUR,age=181000)['30 paper days'])
        self.assertFalse(self.gates(720*HOUR,halt='drawdown')['30 paper days'])
        g = self.gates(720*HOUR)
        # A clock value without verified marks and execution evidence earns no credit.
        self.assertFalse(g['30 paper days'])
        self.assertFalse(g['Live authorization'])
        self.assertFalse(g['Exchange rehearsal'])
        self.assertFalse(g['Independent expectancy'])
