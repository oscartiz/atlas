"""Check the online allocator against closed-form synthetic weekly returns."""
from math import sqrt
from unittest import TestCase

from history import DAY
import policy_mix as mix


WEEK=7*DAY
SUNDAY=3*DAY+2900*WEEK
SHORT,CARRY,TREND,HEDGE=('Downtrends only','Funding spread','Crossover','Dollar hedge 12')
EXPERTS=(SHORT,CARRY,TREND,HEDGE)


def curve(returns,capital=10000.):
    rows=[dict(t=SUNDAY-26*WEEK,equity=capital)]
    for r in returns:
        rows.append(dict(t=rows[-1]['t']+WEEK,equity=rows[-1]['equity']*(1+r)))
    return rows


def inputs():
    targets={SHORT:{'A':-.12},CARRY:{'A':.06,'B':-.06},
             TREND:{'B':.12},HEDGE:{'BTC':.06,'A':-.06}}
    return targets,{name:curve([0.]*26) for name in EXPERTS}


class PolicyMix(TestCase):
    def test_distinct_net_returns_drive_allocations_and_matched_control(self):
        targets,curves=inputs()
        # For 13 pairs of +/- a around m, sample variance is 26*a^2/25.
        # The fourth expert only earns its return at the last available cutoff.
        curves[SHORT]=curve([-.008,.012]*13,5000.)
        curves[CARRY]=curve([.004,-.003]*13,27000.)
        curves[TREND]=curve([-.001]*26)
        curves[HEDGE]=curve([0.]*25+[.01])
        scores={SHORT:sqrt(26)*.002/sqrt(.01**2*26/25+.0025**2),
                CARRY:sqrt(26)*.0005/sqrt(.0035**2*26/25+.0025**2),
                TREND:0.,HEDGE:.01/sqrt(.01**2+26*.0025**2)}
        cash=1/(1+sum(scores.values()))
        out=mix.combine(SUNDAY,targets,curves)
        self.assertEqual(set(out['scores']),set(EXPERTS))
        self.assertAlmostEqual(out['cash'],cash,places=11)
        for name,score in scores.items():
            self.assertAlmostEqual(out['scores'][name],score,places=11)
            self.assertAlmostEqual(out['allocations'][name],score*cash,places=11)
        self.assertAlmostEqual(sum(out['allocations'].values())+out['cash'],1.)
        self.assertAlmostEqual(out['weights']['A'],cash*(-.12*scores[SHORT]+.06*scores[CARRY]-.06*scores[HEDGE]))
        self.assertAlmostEqual(out['weights']['B'],-.06*cash*scores[CARRY])
        self.assertAlmostEqual(out['weights']['BTC'],.06*cash*scores[HEDGE])
        for coin,total in dict(A=-.12,B=.06,BTC=.06).items():
            self.assertAlmostEqual(out['matched'][coin],total*(1-cash)/4)
        self.assertLessEqual(sum(map(abs,out['weights'].values())),.12*(1-cash)+1e-12)

    def test_losing_and_flat_histories_reserve_everything(self):
        targets,curves=inputs()
        curves[SHORT]=curve([-.005]*26)
        curves[CARRY]=curve([.002,-.003]*13)
        out=mix.combine(SUNDAY,targets,curves)
        self.assertEqual(out['cash'],1.)
        for key in ('scores','allocations','weights','matched'):
            self.assertFalse(any(out[key].values()))

    def test_tiny_constant_gain_is_regularized(self):
        targets,curves=inputs()
        curves[TREND]=curve([1e-7]*26)
        out=mix.combine(SUNDAY,targets,curves)
        score=sqrt(26)*1e-7/.0025
        self.assertAlmostEqual(out['scores'][TREND],score,places=11)
        self.assertAlmostEqual(out['weights']['B'],.12*score/(1+score),places=11)
        self.assertGreater(out['cash'],.999)

    def test_capped_votes_net_before_trading_and_idle_weight_stays_idle(self):
        targets={SHORT:{'A':-.12},CARRY:{'A':.12},TREND:{},HEDGE:{'B':.12}}
        curves={name:curve([gain]*26) for name,gain in zip(EXPERTS,(.01,.02,.03,.04))}
        out=mix.combine(SUNDAY,targets,curves)
        self.assertEqual(out['scores'],dict.fromkeys(EXPERTS,2.))
        self.assertAlmostEqual(out['cash'],1/9)
        self.assertAlmostEqual(out['allocations'][TREND],2/9)
        for key in ('weights','matched'):
            self.assertAlmostEqual(out[key].get('A',0.),0.)
            self.assertAlmostEqual(out[key]['B'],.12*2/9)

    def test_malformed_history_or_cutoff_is_rejected(self):
        for case in ('missing curve','missing target','missing week','duplicate week','late mark',
                     'early mark','shifted cutoff','not Sunday'):
            targets,curves=inputs()
            cutoff=SUNDAY
            if case=='missing curve':
                del curves[CARRY]
            elif case=='missing target':
                del targets[HEDGE]
            elif case=='missing week':
                curves[TREND].pop(4)
            elif case=='duplicate week':
                curves[SHORT][9]['t']=curves[SHORT][8]['t']
            elif case=='late mark':
                curves[HEDGE][-1]['t']+=1
            elif case=='early mark':
                curves[HEDGE][-1]['t']-=1
            elif case=='shifted cutoff':
                cutoff+=WEEK
            else:
                cutoff+=DAY
                for history in curves.values():
                    for row in history:
                        row['t']+=DAY
            with self.subTest(case=case),self.assertRaises(ValueError):
                mix.combine(cutoff,targets,curves)

    def test_invalid_equity_and_gross_exposure_fail_even_on_abstention(self):
        for value in (0.,-1.,float('nan'),float('inf')):
            targets,curves=inputs()
            curves[SHORT][4]['equity']=value
            with self.subTest(equity=value),self.assertRaises(ValueError):
                mix.combine(SUNDAY,targets,curves)
        for value in (-.060001,float('nan'),float('inf')):
            targets,curves=inputs()
            targets[CARRY]['B']=value
            with self.subTest(weight=value),self.assertRaises(ValueError):
                mix.combine(SUNDAY,targets,curves)

    def test_halted_expert_is_removed_from_all_three_combined_books(self):
        targets,curves=inputs()
        curves[HEDGE]=curve([.01]*26)
        signal=dict(asof=SUNDAY,last_label=SUNDAY,policies=targets,id='synthetic')
        before=mix.decision(signal,curves,[])
        after=mix.decision(signal,curves,[HEDGE])
        self.assertNotEqual(before['id'],after['id'])
        for name in (mix.NAME,mix.MATCHED,mix.FIXED):
            self.assertGreater(before['policies'][name]['BTC'],0.)
            self.assertEqual(after['policies'][name].get('BTC',0.),0.)
        self.assertFalse(any(after['policies'][mix.NAME].values()))
        self.assertAlmostEqual(after['policies'][mix.FIXED]['A'],-.06/4)
        with self.assertRaises(ValueError):
            mix.decision(dict(signal,last_label=SUNDAY+1),curves,[])
