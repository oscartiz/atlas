"""Synthetic inputs only. Reconcile each pair against decision and bar evidence."""
from copy import deepcopy
import json
import unittest

from history import BAR,DAY,digest
import pair_model as model
import pair_sim
from tests.test_pair_research import sample
from unit_audit import audit


def simulate(bars,policy=model.ALWAYS,stress=1):
    end=len(bars)//6
    points={}
    for d in range(end):
        point=dict(asof=d*DAY,last_label_before=(d-1)*DAY+BAR,missing=0,
                   liquidity=3e6,basis=0.,edge=.02,trailing7=.001,rate1=.0001,vol=.03)
        point['id']=digest(point)[:16]
        points[d]=point
    summary,events=pair_sim.simulate(bars,points,policy,0,end,stress=stress)
    return dict(bars=bars,points=points,policy=policy,first=0,end=end,
                events=events,summary=summary,decimals=2,stress=stress)


class UnitAudit(unittest.TestCase):
    def test_funding_cash_and_volume(self):
        bars=sample(1,rate=.0001)
        bars[1]['spot']['v']=10.
        bars[-1]['perp']['v']=0.
        args=simulate(bars,model.MODEL)
        result=audit(**json.loads(json.dumps(args)))
        self.assertEqual(result['breaches'],0)
        self.assertEqual(result['paired_fills'],2)
        self.assertEqual(result['settlements'],20)
        self.assertEqual(result['peak_gross'],3400.)
        self.assertAlmostEqual(result['min_spot_cash'],3500-17*100.04*1.0007)
        self.assertAlmostEqual(result['min_perp_equity'],6500+17*(99.98*.99955-100))
        self.assertEqual(result['filled_bars'],2)
        self.assertEqual(result['max_nonzero_volume_fraction'],1.7)
        self.assertEqual(result['above_volume_fill_bars'],2)
        self.assertEqual(result['zero_volume_fill_bars'],1)

    def test_counts_closing_and_next_open_exposure_before_reduction(self):
        bars=sample(1,rate=0.)
        for side in ('spot','perp'):
            bars[1][side].update(c=150.,h=150.)
            for b in bars[2:]:
                b[side].update(o=150.,h=150.,c=150.)
        args=simulate(bars,stress=2)
        report=audit(**args)
        self.assertEqual(report['peak_gross'],5100.)
        self.assertEqual(report['breaches'],2)
        self.assertEqual(report['by_phase'],dict(open=1,close=1,post_fill=0))
        self.assertEqual(report['paired_fills'],3)
        # Both closing tranches buy back at 150.06 and pay the stressed fee.
        self.assertAlmostEqual(report['min_perp_equity'],6500+17*(99.96*.9991-150.06*1.0009))
        with self.assertRaisesRegex(ValueError,'cost'):
            audit(**dict(args,stress=1))

    def test_midnight_risk_exit_and_flat_benchmark(self):
        bars=sample(2)
        bars[5]['perp'].update(c=106.,h=106.)
        args=simulate(bars)
        self.assertEqual(args['summary']['risk_exits'],1)
        self.assertEqual(audit(**args)['settlements'],20)
        cash=audit(**simulate(bars,model.CASH))
        self.assertEqual(cash['paired_fills'],0)
        self.assertEqual(cash['min_perp_equity'],6500.)
        self.assertEqual(cash['min_spot_cash'],3500.)

    def test_source_and_settlement_tampering(self):
        original=simulate(sample(1))
        changes=[lambda a:a['bars'][2]['spot'].update(o=101.),
                 lambda a:a['bars'][3]['perp'].update(c=99.),
                 lambda a:a['bars'][4]['spot'].update(t=5*BAR),
                 lambda a:a['bars'][1].update(rates=[0.]*4),
                 lambda a:a['bars'][3].update(rates=[None]*4),
                 lambda a:a['points'][0].update(edge=-.02),
                 lambda a:a['points'][0].update(last_label_before=DAY),
                 lambda a:a['summary']['curve'][1].update(equity=10000),
                 lambda a:a['summary']['daily'].__setitem__(0,.01),
                 lambda a:a['events'].pop(5),
                 lambda a:a['events'].__delitem__(slice(-2,None)),
                 lambda a:a['events'].append(dict(kind='mark',t=DAY))]
        for i,change in enumerate(changes):
            args=deepcopy(original)
            change(args)
            with self.subTest(case=i),self.assertRaises(ValueError):
                audit(**args)

    def test_unlinked_decisions_and_fills(self):
        original=simulate(sample(1))
        for kind,fields in [('decision',dict(target=16)),('decision',dict(forecast='other')),
                            ('decision',dict(policy=model.CASH)),('decision',dict(reason='flat')),
                            ('fill',dict(spot=101.)),('fill',dict(dq=17.001)),
                            ('funding',dict(oracle=101.)),('funding',dict(unpublished=True)),
                            ('mark',dict(equity=9999.))]:
            args=deepcopy(original)
            next(e for e in args['events'] if e['kind']==kind).update(fields)
            with self.subTest(event=kind,fields=fields),self.assertRaises(ValueError):
                audit(**args)

    def test_generated_forecasts_reconcile_for_all_policies(self):
        bars=sample(122)
        points=dict(model.generate(bars,120,122))
        for policy in model.POLICIES:
            row,trace=pair_sim.simulate(bars,points,policy,120,122)
            with self.subTest(policy=policy):
                result=audit(bars,points,policy,120,122,trace,row,2,1)
                self.assertEqual(result['paired_fills'],0 if policy==model.CASH else 2)
