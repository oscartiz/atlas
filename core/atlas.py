#!/usr/bin/env python3
"""Local operator console and supervised paper service. No account authorization path."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import argparse
import fcntl
import json
import os
import signal
import socketserver
import sqlite3
import threading

from contextlib import closing
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cohort
import continuity
import decision_review
import uptime
import forward
import hedge_view
import journal
import paper
import position_report
import risk
import safety
from history import ROOT, STATE, HOUR, canonical, now, write

PORT = 8779


def connect(directory,*,readonly=False):
    primary=continuity.paths('primary')[0]
    if Path(directory).resolve()!=primary.parent.resolve():
        return journal.connect(directory)
    db=continuity.existing(primary,write=not readonly,timeout=10)
    if not readonly:
        db.execute('PRAGMA synchronous=FULL')
    return db


def comparison(db,directory,t):
    try:
        import matched_review
        return matched_review.display(db,directory,t)
    except Exception:
        return dict(phase='invalid',errors=['Matched review unavailable'],rows=[],
                    approved_for_trading=False)


def status(db,report,*,review=None):
    t = now() if review is None else review['t']
    managed = continuity.managed(db,'primary')
    with db:
        db.execute("BEGIN")
        s = journal.read(db)
        a = s['a']
        try:
            if managed:
                matched = comparison(db,STATE,t)
            else:
                matched = cohort.display(db,t)
                # An unbound copy cannot prove the origin of a positive result.
                for row in matched.get('rows',[]):
                    row['eligible'] = False
        except (OSError,ValueError,KeyError,TypeError):
            matched = None
        daily = paper.discovery.assessment(db,t)
        for row in (s.get('review') or {}).get('rows',[]):
            row.update(daily.get(row['name'],dict(days=0,sharpe=None)))
        marks = {x['coin']:x['mark'] for x in s['markets']}
        m = risk.portfolio(a,marks or {c:1 for c in a['pos']})
        events = [dict(t=x,kind=k,coin=c,message=msg) for x,k,c,msg in db.execute(
            """SELECT t,kind,coin,message FROM ledger WHERE
            kind NOT IN ('commit','mark','liquidations') AND kind NOT LIKE 'shadow.%'
            ORDER BY id DESC LIMIT 100""")]
        fills = [dict(t=x,**json.loads(raw)) for x,raw in db.execute(
            "SELECT t,body FROM ledger WHERE kind='fill' ORDER BY id DESC LIMIT 100")]
        step = max(1,((s['last_ok'] or 0)-(s['started'] or 0))//750)
        curve = [dict(t=x,equity=y) for x,y in db.execute(
            'SELECT max(t),equity FROM curve GROUP BY t/? ORDER BY max(t)',(step,))]
        if s['started']:
            curve.insert(0,dict(t=s['started']-1,equity=risk.INITIAL))
        age = t-(s['last_ok'] or 0)
        err = s['error'] or ('Pending hourly settlements' if s.get('obligations') else None)
        healthy = not err and 0<=age<=paper.FRESH
        halt = a['halt'] or ('daily loss limit' if a['daily_stop'] else None)
        if managed:
            try:
                if continuity.stopped('primary'):
                    halt = halt or 'Operator stop requested'
            except OSError:
                halt = halt or 'Cannot confirm operator stop status'
        hours = uptime.view(db,s,t,healthy and not halt,review)
        contribution = position_report.screen(db,s)
        decisions = decision_review.display(db,STATE,s,t) if managed else None
    covered = s['covered']/HOUR
    checks = report['checks']
    gates = [
        ('Independent expectancy',checks['positive_net'] and checks.get('fresh_sample',False),
         'Corrected replay needs a fresh test'),
        ('Risk-adjusted lead',checks['beats_benchmarks'],'Versus cash, passive and trend'),
        ('Robustness',report['passed'],'All historical checks including cost stress and uncertainty'),
        ('30 paper days',hours['passed'],hours['detail']),
        ('Paper operations',bool(healthy and not halt),'Fresh data and risk controls clear'),
        ('Exchange rehearsal',False,'Testnet orders have not been exercised'),
        ('Live authorization',False,'No authorized allocation or mainnet order route')]
    name = s['model']['name'] if s['model'] else report['selected']
    copies=continuity.health(t) if continuity.managed(db,'primary') else None
    calibration = None
    carry = None
    stops = None
    if continuity.managed(db,'primary'):
        try:
            positions=safety.residuals(s)
            stops=dict(primary=continuity.stopped('primary'),hedge=continuity.stopped('hedge'),
                       accounts=len(positions),
                       legs=sum(q!=0 for p in positions.values() for q in p.values()))
        except (KeyError,TypeError,OSError,ValueError):
            stops=None
        try:
            import confidence_forward
            calibration = confidence_forward.display(db,STATE,t)
        except Exception:
            calibration = dict(phase='unavailable',trading_enabled=False)
        try:
            import carry_view
            carry = carry_view.display(t)
        except Exception:
            carry = dict(phase='unavailable',trading_enabled=False,approved_for_trading=False)
    return dict(now=t,**m,last_ok=s['last_ok'],started=s['started'],covered_hours=covered,recovery=copies,
        calibration=calibration,stops=stops,carry=carry,uptime=hours,contribution=contribution,
        decisions=decisions,
        healthy=healthy,error=err,halt=halt,initial=risk.INITIAL,fees=a['fees'],
        funding=a['funding'],slippage=a['slippage'],model=name,version=(s['model'] or {}).get('id'),
        markets=s['markets'],events=events,fills=fills,curve=curve,research=report,
        gates=[dict(name=n,ok=ok,detail=d) for n,ok,d in gates],review=s['review'],trial=s.get('trial'),cohort=matched,hedge=hedge_view.status(db,t),mode='paper')


def export(payload):
    page = (ROOT/'dashboard.html').read_text()
    if '/*SNAPSHOT*/null' not in page:
        raise ValueError('dashboard template missing')
    html = page.replace('/*SNAPSHOT*/null',canonical(payload).replace('<','\\u003c'))
    write(ROOT/'Snapshot.html',html.encode())


def serve(directory,report,port):
    class Handler(BaseHTTPRequestHandler):
        timeout = 6

        def log_message(self,*args):
            pass

        def do_GET(self):
            if self.headers.get('Host') not in (f'127.0.0.1:{port}',f'localhost:{port}'):
                return self.send_error(403)
            path = self.path.split('?')[0]
            if path=='/':
                content = (ROOT/'dashboard.html').read_bytes()
                mime = 'text/html'
            elif path=='/api/status':
                with closing(connect(directory,readonly=True)) as db:
                    content = canonical(status(db,report)).encode()
                mime = 'application/json'
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header('Content-Type',mime+'; charset=utf-8')
            self.send_header('Content-Length',str(len(content)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',
                "default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(content)

    class LocalServer(ThreadingHTTPServer):
        def server_bind(self):
            # Avoid an unnecessary reverse DNS lookup on the loopback address.
            socketserver.TCPServer.server_bind(self)
            self.server_name,self.server_port = self.server_address
    server = LocalServer(('127.0.0.1',port),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server


def archive(db,report,directory):
    """Keep one previous successful backup and one immutable first 720h assessment."""
    t = now()
    path = directory/'daily.sqlite3'
    managed = continuity.managed(db,'primary')
    with db:
        db.execute('BEGIN')
        due = uptime.due(db,directory,t)
        if managed and not due:
            try:
                import matched_review
                due = matched_review.needs_boundary(db,directory,t)
            except Exception:
                # A comparison outage must never disable backups or operating checks.
                pass
    if due:
        snapshot = directory/'next-backup.sqlite3'
        with closing(sqlite3.connect(snapshot)) as backup:
            db.backup(backup,pages=256,sleep=.05)
            t = now()
            try:
                verified = journal.verify(backup)
            except Exception as exc:
                write(directory/uptime.DAILY,uptime.seal(dict(version=uptime.VERSION,t=t,
                      ok=False,error=str(exc)[:160])))
                raise
            # Preserve the original daily archive even if the stricter
            # execution audit flags ambiguous timing or an unexplained fill.
            try:
                execution,proof=uptime.replay(backup,t,verified)
                review=dict(version=uptime.VERSION,t=t,ok=True,head=verified['hash'],
                            audit=execution,uptime=proof)
            except Exception as exc:
                review=dict(version=uptime.VERSION,t=t,ok=False,head=verified['hash'],error=str(exc)[:160])
                # A failed independent audit must supersede the last pass even
                # when an unrelated performance or cohort summary also fails.
                write(directory/uptime.DAILY,uptime.seal(review))
            state = journal.read(backup)
            prospective = forward.summarize(backup,state,t)
            matched = None
            if review['ok'] and not managed:
                matched = cohort.cache(backup,directory,t)
            candidate = review['ok'] and proof['eligible'] and not (directory/uptime.MILESTONE).exists()
            if candidate:
                payload = status(backup,report,review=review)
                if managed:
                    matched = comparison(backup,directory,t)
                payload['cohort'] = matched
            backup.execute('PRAGMA journal_mode=DELETE')
        os.replace(snapshot,path)
        if review['ok']:
            write(directory/uptime.DAILY,uptime.seal(review))
        write(directory/'daily-performance.json',canonical(prospective).encode())
        if candidate and uptime.can_publish(db,review,now()):
            uptime.publish(directory,review,verified,state,payload,prospective)
        if managed and not (directory/'matched.json').exists():
            # Keep the independent daily backup clock separate from the observer.
            write(directory/'matched.json',canonical(dict(phase='pending',approved_for_trading=False)).encode())


def background_archive(directory,report):
    # Keep backups, reconciliation and statistical analysis off the risk cycle.
    with closing(connect(directory)) as db:
        try:
            archive(db,report,directory)
        except Exception as exc:
            with journal.transaction(db,now()) as (_,emit):
                emit('warning','Local backup failed | '+str(exc)[:120])
            continuity.after_commit(db,'primary')
    # The confidence observer owns only its research files. Even an import
    # failure here must never become a portfolio instruction or a ledger write.
    try:
        with closing(connect(directory,readonly=True)) as source:
            if continuity.managed(source,'primary'):
                import confidence_forward
                confidence_forward.advance(source,directory)
    except Exception as exc:
        print('Confidence observation unavailable',type(exc).__name__,str(exc)[:120],flush=True)
    if directory==STATE:
        try:
            if continuity.paths('primary')[0]==directory/'paper.sqlite3':
                decision_review.advance(directory)
        except Exception as exc:
            decision_review.trouble(directory,'verification',exc)
        observer = None
        try:
            if continuity.paths('primary')[0]==directory/'paper.sqlite3':
                import matched_review as observer
                observer.advance(directory)
        except Exception as exc:
            if observer:
                observer.trouble(directory,exc)
            else:
                print('Matched review unavailable',type(exc).__name__,flush=True)


def deadline(*_):
    raise RuntimeError("market cycle exceeded 120 seconds")


class ProtectiveFeed(paper.Feed):
    """Use the existing forecast-outage exit path with fresh books and funding."""
    def __init__(self,primary):
        self.fc=None
        self.report={'selected':primary}

    def refresh(self,cutoff):
        raise RuntimeError('Recovery copy unavailable, reduce only')


def before_step(db,feed):
    if not continuity.managed(db,'primary'):
        return feed
    with continuity.lock('primary','operator'):
        reason=continuity.before_cycle(db,'primary')
        if continuity.stopped('primary') and not journal.read(db)['a']['halt']:
            journal.stop(db)
            continuity.after_commit(db,'primary')
    return ProtectiveFeed(journal.read(db)['model']['name']) if reason else feed


def control(directory,resume):
    primary=continuity.paths('primary')[0]
    if Path(directory).resolve()!=primary.parent.resolve():
        with closing(connect(directory)) as db:
            if resume:
                safety.release(db,now)
            else:
                journal.stop(db)
        return
    with continuity.lock('primary','operator'):
        marked=True
        if not resume:
            try:
                continuity.set_stop('primary')
            except OSError:
                marked=False
        with closing(connect(directory)) as db:
            if resume:
                continuity.publish('primary')
                if journal.read(db)['a']['halt']=='operator halt' and not continuity.stopped('primary'):
                    continuity.set_stop('primary')
                recovered=continuity.drill(continuity.paths('primary')[1],'primary')
                safety.release(db,now,recovered['hash'])
                try:
                    if not continuity.after_commit(db,'primary'):
                        raise OSError('Recovery copy is unavailable')
                    copied=continuity.drill(continuity.paths('primary')[1],'primary')
                    if copied['hash']!=journal.head(db):
                        raise ValueError('Release checkpoint is not current in the recovery copy')
                    continuity.set_stop('primary',False)
                except Exception as exc:
                    journal.stop(db)
                    continuity.after_commit(db,'primary')
                    raise RuntimeError('Resume canceled. Stop could not be safely cleared.') from exc
                return
            journal.stop(db)
            if not continuity.after_commit(db,'primary'):
                raise RuntimeError('Primary stop saved locally. Recovery copy is unavailable.')
            if not marked:
                raise RuntimeError('Stop saved to both ledgers. Independent primary stop marker failed.')


def work(db,once):
    with (STATE/'writer.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another worker owns this paper account")
        print('Ledger verified',journal.verify(db)['records'],flush=True)
        managed=continuity.managed(db,'primary')
        if managed:
            safety.guard_writer(db)
        feed = paper.Feed()
        done = threading.Event()
        signal.signal(signal.SIGALRM,deadline)
        for sig in (signal.SIGTERM,signal.SIGINT):
            signal.signal(sig,lambda *_:done.set())
        server = None
        retry_at = 0
        archival = None
        try:
            while not done.is_set():
                t = now()
                if server is None and not once and t>=retry_at:
                    try:
                        server = serve(STATE,feed.report,PORT)
                    except OSError as exc:
                        print("Dashboard unavailable",exc,flush=True)
                        retry_at = t+300000
                try:
                    active=before_step(db,feed)
                except Exception as exc:
                    print('Trial continuity check failed',type(exc).__name__,str(exc)[:160],flush=True)
                    if once:
                        raise
                    done.wait(30)
                    continue
                try:
                    capture=decision_review.Capture() if managed else None
                    signal.alarm(120)
                    try:
                        result = capture.step(active,db) if capture else active.step(db)
                    finally:
                        signal.alarm(0)
                    continuity.after_commit(db,'primary')
                    if capture:
                        capture.save(db,STATE)
                    if once:
                        print(canonical(result))
                        break
                    if archival is None or not archival.is_alive():
                        archival = threading.Thread(target=background_archive,
                            args=(STATE,feed.report),name='atlas-archive',daemon=True)
                        archival.start()
                    delay = max(5,60-(now()-t)/1000)
                except Exception as exc:
                    journal.error(db,exc)
                    continuity.after_commit(db,'primary')
                    if once:
                        raise
                    delay = min(90,5*2**min(5,journal.read(db)['failures']-1))
                done.wait(delay)
        finally:
            if server:
                server.shutdown()
                server.server_close()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['run','once','halt','resume','status','verify','export','review','research','discovery','matched','uptime','milestone'])
    action = parser.parse_args().command
    if action=='milestone':
        print(canonical(uptime.verify_milestone(STATE/'paper.sqlite3',now())))
        return
    if action=='uptime':
        with closing(continuity.existing(STATE/'paper.sqlite3')) as source:
            print(canonical(uptime.live_check(source,now)))
        return
    if action=='research':
        paper.research.run()
        paper.evaluation.run()
        return paper.hourly.run()
    if action in ('halt','resume'):
        control(STATE,action=='resume')
        print('Halt latched, reduction on fresh books' if action=='halt' else 'Operator halt released')
        return
    with closing(connect(STATE,readonly=action not in ('run','once'))) as db:
        if action in ('once','run'):
            work(db,action=='once')
        elif action=='verify':
            print(canonical(journal.verify(db)))
        else:
            if action in ('matched','export') and continuity.managed(db,'primary'):
                try:
                    import matched_review
                    if now()>=matched_review.registration()['start']:
                        matched_review.verify(STATE)
                except Exception:
                    # A separate CLI process has no trust in a cached score
                    # until its own read-only reconstruction succeeds.
                    pass
            payload = status(db,paper.evidence())
            if action=='export':
                export(payload)
                print(ROOT/'Snapshot.html')
            else:
                keys = ('mode','last_ok','healthy','error','halt','equity','leverage','covered_hours','uptime',
                        'model','version','markets','gates','recovery')
                obj = {'matched':payload['cohort'],'review':payload['review'],'discovery':payload['trial']}.get(action,{k:payload[k] for k in keys})
                print(json.dumps(obj,indent=2))


if __name__=='__main__':
    main()
