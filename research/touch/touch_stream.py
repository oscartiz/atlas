"""Unprivileged public WebSocket observer, with no REST, signing or order API."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import copy
import fcntl
import os
from pathlib import Path
import secrets
import signal
import sqlite3
import sys
import threading

if __name__=='__main__' and sys.flags.isolated:
    sys.path.insert(0,str(_ATLAS_ROOT))
import touch_feed as f
import touch_tape as tape
from touch_exit import evaluate


class Public:
    def __init__(self):
        import websocket
        f.require(websocket.__version__=='1.9.2','expected pinned public feed client')
        self.client=websocket
        self.s=websocket.create_connection(f.ENDPOINT,timeout=5,redirect_limit=0,
                                           enable_multithread=False)
        try:
            f.require(self.s.getstatus()==101,'no WebSocket upgrade')
            self.s.settimeout(.75)
            for coin in f.COINS:
                self.s.send(f.canonical(dict(method='subscribe',subscription=dict(type='bbo',coin=coin))))
        except BaseException:
            self.s.shutdown()
            raise

    def read(self):
        try:
            row=self.s.recv()
        except self.client.WebSocketTimeoutException:
            return None
        if not row:
            raise ConnectionError('closed public connection')
        return row

    def ping(self):
        self.s.send('{"method":"ping"}')

    def close(self):
        self.s.shutdown()


class Recorder:
    def __init__(self,store,read,clock,callback):
        self.store,self.read,self.clock,self.callback=store,read,clock,callback
        last=store.latest()
        self.state=f.blank()
        self.stamp=0
        if last:
            payload=last['payload']
            f.replay(payload)
            self.state=payload['after']
            self.stamp=payload['t']
        self.reset()
        if last:
            self.record(self.clock(),['lost','restart'])
            self.flush()

    def reset(self):
        self.before=copy.deepcopy(self.state)
        self.events,self.paths,self.pending=[],[],{}
        try:
            self.base=self.read()
            if self.base is not None:
                f.verify_account(self.base)
        except (ValueError,ArithmeticError,TypeError,KeyError,IndexError,sqlite3.Error,OSError):
            self.base=None
        self.start=self.clock()
        f.require(self.start>=self.stamp,'local clock reversal')
        if self.base and not 0<=self.start-self.base['through']<=f.PAPER_AGE:
            self.base=None

    def record(self,t,event):
        f.require(t>=max(self.start,self.stamp),'local clock reversal')
        pair=f.advance(self.state,t,event,self.pending)
        self.events.append([t,*event])
        self.stamp=t
        if pair is not None:
            times,books=pair
            usable=f.account_ok(self.base,t,times)
            metrics=evaluate(self.base['account'],books) if usable else None
            self.paths.append(dict(t=t,times=times,books=books,metrics=metrics,
                                   session=self.state['session']))
        if (len(self.events)>=f.LIMIT or t-self.start>=f.PERIOD or event[0]=='lost'):
            self.flush()
        return pair is not None

    def flush(self):
        if not self.events:
            return
        payload=dict(version=1,start=self.start,t=self.stamp,before=self.before,
                     after=copy.deepcopy(self.state),base=self.base,events=self.events,
                     pairs=len(self.paths),result=f.digest(self.paths))
        f.replay(payload)
        row=self.store.append(payload)
        self.callback(row,self.paths)
        self.reset()


def drive(store,*,source=f.checkpoint,connect=Public,clock=f.now,mono=f.elapsed,
          stop=None,sleep=None,duration=None,drop_after=None,callback=lambda *_:None,watch=None):
    """Re-open a new socket after faults. Never replay a quote on the new connection."""
    if stop is None:
        stop=threading.Event()
    sleep=sleep or stop.wait
    log=Recorder(store,source,clock,callback)
    start=mono()
    attempts=reconnections=deliberate=0
    socket=None
    backoff=2
    final=False
    def due():
        return stop.is_set() or duration is not None and mono()-start>=duration
    try:
        while not due():
            if watch:
                watch()
            attempts+=1
            try:
                socket=connect()
            except Exception:
                log.record(clock(),['lost','connect'])
                sleep(backoff)
                backoff=min(backoff*2,60)
                continue
            joined=mono()
            wall=clock()
            log.record(wall,['join',secrets.token_hex(12)])
            latest=last_ping=joined
            ping_at=None
            reason='transport'
            while not due():
                if watch:
                    watch()
                if drop_after is not None and not deliberate and mono()-start>=drop_after:
                    reason='planned'
                    deliberate+=1
                    break
                try:
                    raw=socket.read()
                except Exception:
                    break
                t,m=clock(),mono()
                if abs((t-wall)-(m-joined))>1500 or t<log.stamp:
                    reason='clock'
                    break
                if m-latest>f.PAIR_TIMEOUT:
                    reason='timeout'
                    break
                if ping_at is not None and m-ping_at>5000:
                    reason='heartbeat'
                    break
                if raw is not None:
                    try:
                        event=f.message(raw)
                        # A wire event is either accepted atomically or it ends the session.
                        f.advance(copy.deepcopy(log.state),t,event,copy.deepcopy(log.pending))
                    except (ValueError,ArithmeticError,TypeError,IndexError,KeyError):
                        reason='invalid'
                        break
                    paired=log.record(t,event)
                    if paired:
                        latest=m
                        if m-joined>=15000:
                            backoff=2
                    if event[0]=='pong':
                        ping_at=None
                if m-last_ping>=15000 and ping_at is None:
                    try:
                        socket.ping()
                    except Exception:
                        break
                    log.record(clock(),['ping'])
                    last_ping=ping_at=m
            try:
                socket.close()
            except Exception:
                pass
            socket=None
            final=due()
            log.record(clock(),['lost','stop' if final else reason])
            if not final:
                reconnections+=1
                sleep(backoff)
                backoff=min(60,backoff*2)
        log.flush()
    finally:
        if socket is not None:
            socket.close()
    return dict(attempts=attempts,reconnections=reconnections,planned=deliberate)


def run(directory,*,duration=None,drop_after=None,callback=lambda *_:None):
    os.umask(0o077)
    f.require(directory.is_dir() and not directory.is_symlink() and
              not (directory/'writer.lock').is_symlink(),'unsafe archive location')
    stop=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:stop.set())
    with (directory/'writer.lock').open('a') as writer:
        fcntl.flock(writer,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with tape.Writer(directory/f.ARCHIVE.name) as store:
            try:
                return drive(store,stop=stop,duration=duration,drop_after=drop_after,
                             callback=callback,watch=lambda:signal.alarm(35))
            finally:
                signal.alarm(0)


if __name__=='__main__':
    if sys.argv[1:]==['observe'] and f.ROOT==f.WORKER:
        from touch_service import runtime
        from touch_view import Live
        runtime()
        run(f.HOME,callback=Live())
    elif sys.argv[1:] in (['drill'],['resume-drill']):
        folder=f.ROOT.parents[1]/'work'/'touch-incident'
        if sys.argv[1]=='drill':
            folder.mkdir(mode=0o700,exist_ok=False)
        else:
            prev=tape.tail(folder/f.ARCHIVE.name,1)[0]
            f.require(prev['payload']['after']['session'] is not None,'no interrupted drill')
        def display(row,paths):
            a=row['payload']
            kinds=[x[1:] for x in a['events'] if x[1] in ('join','lost','ping','pong')]
            print(row['seq'],len(paths),bool(a['base']),kinds,flush=True)
        print(run(folder,duration=150000,drop_after=60000,callback=display))
    else:
        raise SystemExit('Use the installed observer or the separate public quote drill.')

