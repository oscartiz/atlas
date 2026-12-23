"""Write-once event files. A receipt times publication after the evidence is durable."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import contextmanager
import fcntl
import json
import os
from tempfile import NamedTemporaryFile

from history import canonical,digest,now
from unit_data import check


@contextmanager
def writer(root):
    with (root/'recorder.lock').open('a') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


def publish(path,body,*,replace=False):
    item=dict(body,id=digest(body))
    with NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
        name=tmp.name
        try:
            tmp.write(canonical(item).encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            if replace:
                os.replace(name,path)
            else:
                os.link(name,path)
            fd=os.open(path.parent,os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    return item


def read(path):
    check(not path.is_symlink() and path.is_file(),'Missing or redirected research record')
    item=json.loads(path.read_text())
    h=item.pop('id')
    check(h==digest(item),'Invalid research record digest')
    return dict(item,id=h)


def commit(path,parent,slot,payload):
    key,opens,closes=slot
    created=now()
    check(opens<=created and (payload is None)==(created>=closes),'Missed publication window')
    item=publish(path,dict(prev=parent,slot=key,created=created,data=payload))
    # An interruption between the two links leaves a permanently unscored event.
    published=now()
    publish(path.with_suffix('.receipt'),dict(record=item['id'],published=published))
    return published


def inspect(path,parent,slot,t):
    key,opens,closes=slot
    item=read(path)
    check(item['prev']==parent and item['slot']==key and type(item['created']) is int
          and opens<=item['created']<=t,'Mislinked or misdated observation')
    receipt=path.with_suffix('.receipt')
    if not receipt.exists():
        return item,'publication interrupted',digest([item['id'],None])
    ack=read(receipt)
    stamp=ack['published']
    check(ack['record']==item['id'] and type(stamp) is int
          and item['created']<=stamp<=t,'Invalid receipt')
    if item['data'] is None:
        check(item['created']>=closes,'Premature missed event')
        issue='missed window'
    elif stamp>=closes:
        issue='late publication'
    else:
        issue=None
    return item,issue,digest([item['id'],ack['id']])
