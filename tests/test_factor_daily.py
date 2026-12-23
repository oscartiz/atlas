from datetime import datetime, UTC
from unittest import TestCase
from factor_daily import verify
from factor_data import p, HOUR


class DailyCheck(TestCase):
    def setUp(self):
        q=dict(coin='JTO',start_ms=p.RATES+HOUR//2,end_ms=p.END+HOUR//2-1000)
        self.raw={'rates':{'JTO':[dict(coin='JTO',time=p.RATES+(i+1)*HOUR,fundingRate='-.00025')
                                  for i in range(47)]}}
        self.rows=[dict(date=datetime.fromtimestamp(t/1000,UTC).date().isoformat(),
                        funding_rate=str(-n*.00025),n_events=n)
                   for t,n in ((p.RATES,23),(p.RATES+24*HOUR,24))]
        self.doc=dict(query=q,rows=self.rows)

    def test_partial_utc_days(self):
        self.assertEqual(verify(self.raw,self.doc),(2,1))
        self.rows[1]['n_events']=23
        with self.assertRaises(ValueError):
            verify(self.raw,self.doc)

    def test_changed_counts_rates_or_dates(self):
        for variant in [[self.rows[0]]*2,self.rows[:-1],self.rows[::-1],
                        [self.rows[0],dict(self.rows[1],funding_rate=0)]]:
            with self.assertRaises(ValueError):
                verify(self.raw,dict(self.doc,rows=variant))
        self.raw['rates']['JTO'][0]['coin']='BTC'
        with self.assertRaises(ValueError):
            verify(self.raw,self.doc)
