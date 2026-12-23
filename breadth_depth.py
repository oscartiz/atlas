"""Measure whether the registered slippage assumption fits current public books.

The original paired quote diagnostic runs in its own module. Its public market
reader, order-size rounding, paper sweeps and timestamp checks stay unchanged.
"""
import importlib.util
from types import SimpleNamespace
import sys

from history import ROOT, EVIDENCE
import breadth_data as panel


def monitor():
    spec = importlib.util.spec_from_file_location('breadth_book_observer',ROOT/'residual_depth.py')
    source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(source)
    source.study = SimpleNamespace(FRESH={n:panel.LOTS[n] for n in panel.FRESH},
                                   registered=lambda:dict(id=panel.registered()['id'],
                                                          time=panel.registered()['created']))
    source.SAMPLES = EVIDENCE/'breadth-books.json.gz'
    source.RESULT = EVIDENCE/'breadth-depth.json'
    source.WORK = ROOT.parents[1]/'work'/'breadth-depth'
    design = source.design

    def identified():
        return dict(design(),adapter=panel.past.fingerprint(['breadth_depth.py','risk.py','market.py']))
    source.design = identified
    return source


if __name__=='__main__':
    observer = monitor()
    if sys.argv[1:]==['collect']:
        observer.collect()
    elif sys.argv[1:]:
        raise SystemExit('Usage: python3 breadth_depth.py [collect]')
    observer.run()
