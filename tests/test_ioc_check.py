"""Two independent implementations must agree, including on failed observations."""
from copy import deepcopy
from decimal import Decimal
from random import Random
from unittest import TestCase
from unittest.mock import patch

import basket_ioc as engine
import ioc_check as audit
import ioc_samples as samples
import ioc_score as scores


def window():
    frames=[]
    for i in range(5):
        t=1_000_000+i*4000
        books={c:dict(mark=1, oracle=1, oi=100, volume=1000, funding=0, decimals=digits,
                      t=t+50, bids=[[.9999,200],[.999,300]], asks=[[1.0001,200],[1.001,300]])
               for c,digits in samples.LOTS.items()}
        frames.append(dict(started=t, received=t+150, books=books))
    return frames


class Audit(TestCase):
    def test_one_percent_of_midpoint_not_mark_and_veto_verification(self):
        for mark,eligible in ((1.01005,False),(.99005,True),(1.01,True),(.99,True)):
            frames=window()
            frames[0]['books']['TRX']['mark']=mark
            r=engine.run({'TRX':40},frames)
            self.assertEqual(bool(r['orders']),eligible)
            audit.check_path({'TRX':40},frames,r,'Together',100)
            if not eligible:
                r['blocked']['TRX']='wide spread'
                with self.assertRaises(ValueError):
                    audit.check_path({'TRX':40},frames,r,'Together',100)

    def test_bad_lot_blocks_audit_of_the_tape(self):
        frames=window()
        frames[1]['books']['TRX']['bids'][0][1]=10.2
        r=engine.run({'TRX':40},frames)
        self.assertIsNone(r['positions']['TRX'])
        with self.assertRaises(ValueError):
            audit.check_path({'TRX':40},frames,r,'Together',100)

    def test_ledger_rejects_mispriced_or_missing_events(self):
        amounts={'SEI':230, 'DOT':18}
        frames=window()
        original=engine.run(amounts,frames)
        self.assertEqual(audit.check_path(amounts,frames,original,'Together',100)['fills'],4)
        for k,v in dict(qty='-100', frame=1, book=0, mid='1.001', decided=0, filled='-1', limit='0.997',
                        notional='0', fee='0', coin='UNI', levels=0, shortfall='1', observed=0,
                        canceled='12', result='expired',reduce_only=True).items():
            with self.subTest(field=k), self.assertRaises(ValueError):
                r=deepcopy(original)
                r['orders'][0][k]=v
                audit.check_path(amounts,frames,r,'Together',100)
        for k,v in dict(entry='none',flat=False,positions={'SEI':'0'},fees='0',net='0',blocked={'DOT':'test'},
                        orders=original['orders'][1:], rule='Reserve',pct=10).items():
            with self.subTest(field=k), self.assertRaises(ValueError):
                audit.check_path(amounts,frames,dict(original,**{k:v}),'Together',100)

    def test_unknown_is_a_risk_and_never_scored_as_flat(self):
        frames=window()
        frames[2].pop('books')
        frames[2]['failure']='TimeoutError'
        r=engine.run({'TRX':40},frames)
        self.assertEqual(audit.check_path({'TRX':40},frames,r,'Together',100)['unknown'],1)
        self.assertEqual(scores.residual(r),40)
        summary=scores.rollup([r])
        self.assertEqual((summary['first_cover_incomplete'],summary['unresolved'],summary['closed']),(1,1,0))
        self.assertIsNone(summary['closed_cost']['bp'])
        with self.assertRaises(ValueError):
            audit.check_path({'TRX':40},frames,dict(r,flat=True,net='0'),'Together',100)
        r['orders'][-1].update(filled='0')
        with self.assertRaises(ValueError):
            audit.check_path({'TRX':40},frames,r,'Together',100)

    def test_unknown_opening_carries_max_requested_size_as_estimate(self):
        frames=window()
        frames[1]['books']['TRX']['t']=frames[0]['received']
        r=engine.run({'TRX':26,'UNI':22},frames)
        self.assertEqual(scores.residual(r),26)
        self.assertEqual(Decimal(scores.rollup([r])['max_possible_entry_at_initial_mid']),48)
        self.assertEqual(scores.rollup([r])['first_cover_incomplete'],0)
        self.assertEqual(r['positions']['TRX'],None)
        self.assertEqual(Decimal(r['positions']['UNI']),0)

    def test_cost_decomposition_includes_repriced_buy_and_fees(self):
        frames=window()
        frames[2]['books']['TRX'].update(asks=[[1.002,90]])
        frames[3]['books']['TRX'].update(asks=[[1.0014,90]])
        r=engine.run({'TRX':25},frames)
        s=scores.rollup([r])
        self.assertEqual((s['closed'],s['first_cover'],s['later_cover']),(1,0,1))
        v={k:Decimal(value) for k,value in s['closed_cost'].items() if k!='bp'}
        self.assertEqual(v['roundtrip'],v['fees']+v['entry_shortfall']+v['exit_shortfall']+v['drift'])
        self.assertEqual(v['roundtrip']-v['fees'], Decimal('0.0375'))
        self.assertGreater(v['drift'],0)

    def test_full_score_has_no_selection_on_delayed_fill(self):
        frames=window()
        frames[0]['books']['TRX']['bids'][0][0]=.998
        frames[0]['books']['TRX']['bids'].pop()
        frames[1]['books']['SEI']['bids']=[[.998,100]]
        data=dict(id='fixture',windows=[frames])
        sizes=[dict(t=0,amounts={'TRX':50,'DOT':32}),dict(t=100,amounts={'SEI':30})]
        with patch.object(samples,'sizing',return_value=sizes),patch.object(scores,'implementation',return_value='test'):
            r,traces=scores.evaluate(data)
        self.assertEqual(r['audit']['paths'],12)
        self.assertEqual(r['paired']['100']['together_vs_separate']['partial_skipped'],1)
        self.assertEqual(r['policies']['100']['Together']['outcomes'],{'none':2})
        self.assertEqual(r['policies']['100']['Together']['instructions'],1)
        self.assertEqual(r['policies']['100']['Together']['all_blocked'],1)
        self.assertEqual(r['policies']['100']['Separate']['multileg'],
                         dict(paths=1,outcomes={'partial':1},full_closed=0,unresolved=0))
        self.assertFalse(r['approved_for_trading'])
        self.assertEqual(r['paper_hours'],0)
        traces['10']['Reserve'][1]['orders'][0]['qty']='-200'
        with self.assertRaises(ValueError):
            scores.compare(traces['10'])

    def test_fuzz_marginal_levels_tiny_lots_expiry_and_retries(self):
        rng=Random(23891)
        for case in range(160):
            frames=window()
            for frame in frames:
                for c in ('TRX','DOT'):
                    b=frame['books'][c]
                    step=10**b['decimals']
                    shift=10*rng.randint(-3,3)
                    half=rng.choice([10,20,30])
                    for k,sign in [('bids',-1),('asks',1)]:
                        b[k]=[[(100000+shift+sign*(half+offset))/100000,rng.randint(1,600)/step]
                              for offset in (0,10,80,110)]
            if case%7==0:
                f=rng.choice(frames)
                del f['books']
                f['failure']='timeout'
            if case%11==0 and 'books' in frames[1]:
                frames[1]['books']['DOT']['t']=frames[0]['received']
            sizes={'TRX':rng.uniform(12,630),'DOT':rng.uniform(13,225)}
            for rule in samples.RULES:
                for pct in samples.DEPTHS:
                    r=engine.run(sizes,frames,rule,pct)
                    audit.check_path(sizes,frames,r,rule,pct)
                    scores.detail(r)

    def test_sample_chain_cannot_drop_or_reorder_events(self):
        from history import digest
        frames=window()
        start=frames[0]['started']
        link=digest(['test',start])
        for j,f in enumerate(frames):
            f.update(prior=link,index=[0,j])
            link=digest(f)
        r=dict(id='test',windows=[frames],started=start,finished=frames[-1]['received'],head=link)
        with patch.object(samples,'WINDOWS',1),patch.object(samples,'load',return_value=r),\
             patch.object(samples,'registered',return_value=dict(id='test',created=start-1)):
            self.assertEqual(samples.checked(),r)
            frames[1]['books']['TRX']['funding']=.0001
            with self.assertRaises(ValueError):
                samples.checked()
            frames.pop()
            with self.assertRaises(ValueError):
                samples.checked()

