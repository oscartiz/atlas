"""Measure whether the registered slippage assumption fits current public books.

The original paired quote diagnostic runs in its own module. Its public market
reader, order-size rounding, paper sweeps and timestamp checks stay unchanged.
"""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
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
        raise SystemExit('Usage: python3 research/breadth/breadth_depth.py [collect]')
    observer.run()
