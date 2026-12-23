"""Check the saved incident outcomes against a fresh run without a wallet."""
from decimal import Decimal as D
import json
import unittest

import hold_drill


class HoldDrill(unittest.TestCase):
    def test_saved_exercise_fails_closed(self):
        proof = hold_drill.run()
        self.assertEqual(proof,json.loads(hold_drill.PROOF.read_text()))
        cases = {row['case']:row for row in proof['cases']}
        self.assertEqual(set(cases),set(hold_drill.CASES))
        self.assertEqual(cases['commit']['hold_checks'],2)
        self.assertEqual(cases['expiry']['stop_ms'],90_001)
        self.assertEqual(cases['funding']['stop_ms'],2000)
        self.assertEqual([row['case'] for row in proof['cases']
                          if row['accounting']['state']!='reconciled'],['late_payment'])
        for key,row in cases.items():
            with self.subTest(case=key):
                first,*exits=row['orders']
                self.assertFalse(first['reduce_only'])
                self.assertTrue(row['flat'])
                self.assertEqual(len(exits),2 if key=='partial' else 1)
                self.assertTrue(all(x['reduce_only'] and x['side']!=first['side'] for x in exits))
                self.assertEqual(sum(D(x['size']) for x in exits),D(first['size']))
                self.assertEqual(exits[0]['at_ms']-row['stop_ms'],
                                 2020 if key=='disconnected' else 20)
