"""Independent whole-lot and token-unit checks for the paired order planner."""
from decimal import Decimal as D
from unittest import TestCase

from hedge_precision import gross_buy, split_sale


def first_buy(lots,fee,size_dp,wei_dp):
    """Try consecutive integer lots until the buyer receives enough whole wei."""
    lot=10**(wei_dp-size_dp)
    numerator,denominator=fee.as_integer_ratio()
    gross=target=lots*lot
    while True:
        charged,remainder=divmod(gross*numerator,denominator)
        charged+=int(bool(remainder))
        if gross-charged>=target:
            return tuple(D(n).scaleb(-wei_dp) for n in (gross,charged,gross-charged-target))
        gross+=lot


class HedgePrecision(TestCase):
    def test_buy_is_smallest_gross_quantity_covering_fee(self):
        for lots,size_dp,wei_dp in ((4305,2,8),(2642,5,10),(966458,0,6),
                                    (1,8,18),(1,0,0),(119,1,1)):
            for fee in (D(0),D('.0007'),D('.0014')):
                with self.subTest(lots=lots,fee=fee,size_dp=size_dp,wei_dp=wei_dp):
                    quantity=D(lots).scaleb(-size_dp)
                    actual=gross_buy(quantity,fee,size_dp,wei_dp)
                    self.assertTrue(all(type(x) is D for x in actual))
                    self.assertEqual(actual,first_buy(lots,fee,size_dp,wei_dp))

    def test_exact_fee_boundary_and_first_additional_wei(self):
        # 10 lots at 10% pay exactly 1 lot. Even a fraction more costs 2
        # whole token units in this deliberately coarse market.
        self.assertEqual(gross_buy(D(9),D('.1'),0,0),(D(10),D(1),D(0)))
        self.assertEqual(gross_buy(D(9),D('.100001'),0,0),(D(11),D(2),D(0)))
        self.assertEqual(gross_buy(D(1),D('.9999'),0,0),(D(10000),D(9999),D(0)))

    def test_malformed_purchase_is_rejected(self):
        bad=((0,[D(0),D(-1),D('1.001'),D('NaN'),D('Infinity'),1.,True,'1']),
             (1,[D('-.001'),D(1),D('NaN'),D('Infinity'),.0007,False,'0']),
             (2,[-1,9,2.,True]),(3,[1,19,8.,True]))
        for field,values in bad:
            for value in values:
                args=[D(1),D('.0007'),2,10]
                args[field]=value
                with self.subTest(args=args),self.assertRaises(ValueError):
                    gross_buy(*args)

    def test_sale_minimizes_reduction_then_order_count(self):
        # Enumerate all reachable sale totals, retaining the shortest path to
        # each. Include fixed-size tranches, impossible exits and tiny tails.
        for minimum in range(1,9):
            for maximum in range(minimum,9):
                costs={0:0}
                for sold in range(1,21):
                    counts=[1+costs[sold-size] for size in range(minimum,maximum+1)
                            if sold-size in costs]
                    if counts:
                        costs[sold]=min(counts)
                for held in range(1,21):
                    for requested in range(1,held+1):
                        args=(held,requested,minimum,maximum)
                        plan=split_sale(*args)
                        expected=min(((n,costs[n]) for n in range(requested,held+1)
                                      if n in costs and (n==held or held-n>=minimum)),
                                     default=(0,0))
                        self.assertIsInstance(plan,tuple,args)
                        self.assertTrue(all(type(x) is int and minimum<=x<=maximum
                                            for x in plan),args)
                        self.assertEqual((sum(plan),len(plan)),expected,args)

    def test_malformed_sale_is_rejected(self):
        for args in [(0,1,1,2),(1,0,1,2),(1,2,1,2),(1,1,0,2),(2,2,2,1)]:
            with self.subTest(args=args),self.assertRaises(ValueError):
                split_sale(*args)
        for i in range(4):
            for value in (True,1.,D(1),'1'):
                args=[1,1,1,1]
                args[i]=value
                with self.subTest(args=args),self.assertRaises(ValueError):
                    split_sale(*args)
