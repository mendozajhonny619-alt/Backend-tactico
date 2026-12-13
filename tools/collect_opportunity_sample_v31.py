"""Independent prospective sidecar for NEXT3.0; never creates production candidates."""
import argparse
from collections import Counter
from contextlib import contextmanager, closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elite_next.opportunity_recovery import BRAINS, classify, contract_ok, digest, label, timestamp, valid_score
from elite_next.opportunity_sampling_v31 import (AI_HOLDS, ENGINE, MAX_AGE_SECONDS, MAX_CAPTURE_ROWS,
    MAX_LABEL_ROWS, LIVE_READ_SECONDS, RATES, SCHEMA, canonical, design, draw, group_key, hash_value, stratum)
from tools.audit_opportunity_recovery_v31 import verify

from elite_next.storage import decode_decision_payload, jd
REQUIRED = {'decision', 'snapshot', 'observation_v3', 'fixture', 'decision_event_v3',
            'final_verification', 'result_revision_v3', 'ai_recheck', 'call_log'}
TERMINAL = {'FT','AET','PEN','CANC','ABD','PST','AWD','WO','SUSP'}
DDL = '''
CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE counters (k TEXT PRIMARY KEY, n INTEGER NOT NULL);
CREATE TABLE batches_v31 (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL);
CREATE TABLE seals_v31 (batch_id INTEGER PRIMARY KEY REFERENCES batches_v31(id), sealed_at TEXT NOT NULL);
CREATE TABLE groups_v31 (id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches_v31(id), group_key TEXT NOT NULL UNIQUE,
  fixture_id INTEGER NOT NULL, brain TEXT NOT NULL, decision_id INTEGER NOT NULL,
  decided_at TEXT NOT NULL, captured_at TEXT NOT NULL, analysis_hash TEXT NOT NULL,
  snapshot_id INTEGER NOT NULL, observation_id INTEGER NOT NULL, strata_json TEXT NOT NULL,
  evidence_json TEXT NOT NULL, included INTEGER NOT NULL CHECK(included IN (0,1)),
  inclusion_n INTEGER NOT NULL, inclusion_d INTEGER NOT NULL, draw_hash TEXT NOT NULL);
CREATE INDEX group_sample_idx ON groups_v31(included,id);
CREATE TABLE label_v31 (id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL REFERENCES groups_v31(id),
  recorded_at TEXT NOT NULL, state TEXT NOT NULL, evidence_json TEXT NOT NULL,
  evidence_hash TEXT NOT NULL);
CREATE INDEX label_group_idx ON label_v31(group_id,id);
CREATE TRIGGER seal_no_update BEFORE UPDATE ON seals_v31 BEGIN SELECT RAISE(ABORT,'immutable seals'); END;
CREATE TRIGGER seal_no_delete BEFORE DELETE ON seals_v31 BEGIN SELECT RAISE(ABORT,'immutable seals'); END;
CREATE TRIGGER group_no_update BEFORE UPDATE ON groups_v31 BEGIN SELECT RAISE(ABORT,'immutable groups'); END;
CREATE TRIGGER group_no_delete BEFORE DELETE ON groups_v31 BEGIN SELECT RAISE(ABORT,'immutable groups'); END;
CREATE TRIGGER label_no_update BEFORE UPDATE ON label_v31 BEGIN SELECT RAISE(ABORT,'append-only labels'); END;
CREATE TRIGGER label_no_delete BEFORE DELETE ON label_v31 BEGIN SELECT RAISE(ABORT,'append-only labels'); END;
'''


def utc():
    return datetime.now(timezone.utc)


def checked_time(clock):
    t = clock()
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError('UTC-aware clock required')
    return t.astimezone(timezone.utc)


def paths(db, lab):
    db, lab = Path(db).resolve(), Path(lab).resolve()
    root = db.parent.parent if db.parent.name.lower() == 'data' else db.parent
    project = Path(__file__).resolve().parents[1]
    if not db.is_file() or db == lab or root in (lab, *lab.parents) or project in (lab, *lab.parents):
        raise ValueError('Lab must be an independent file outside source/project directories')
    if lab.suffix.lower() not in ('.sqlite','.db','.sqlite3'):
        raise ValueError('Use a dedicated SQLite file outside the source and project')
    if lab.exists() and os.path.samefile(db,lab):
        raise ValueError('Source alias forbidden')
    return db, lab


@contextmanager
def source(db, live=False):
    side = [Path(str(db)+x) for x in ('-wal','-shm','-journal')]
    if live:
        if not (side[0].is_file() and side[1].is_file()) or side[2].exists():
            raise ValueError('LIVE read requires existing WAL+SHM; otherwise use a clean stopped copy')
        uri = db.as_uri()+'?mode=ro'
    else:
        if any(x.exists() for x in side):
            raise ValueError('Stopped source must have no sidecars')
        uri = db.as_uri()+'?mode=ro&immutable=1'
    with closing(sqlite3.connect(uri,uri=True,timeout=.15)) as c:
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA query_only=ON')
        c.execute('PRAGMA busy_timeout=150')
        deadline=time.monotonic()+LIVE_READ_SECONDS if live else None
        if deadline is not None: c.set_progress_handler(lambda: int(time.monotonic()>=deadline),1000)
        c.execute('BEGIN')
        tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if REQUIRED-tables:
            raise ValueError('Missing source tables: '+', '.join(sorted(REQUIRED-tables)))
        yield c
        if deadline is not None and time.monotonic()>=deadline: raise sqlite3.OperationalError('LIVE_READ_DEADLINE')
        c.set_progress_handler(None,0)
        c.rollback()
    if not live and any(x.exists() for x in side):
        raise RuntimeError('Source no longer stopped')


@contextmanager
def lab_conn(lab):
    if not lab.is_file():
        raise ValueError('Initialize the lab first')
    with closing(sqlite3.connect(lab.as_uri()+'?mode=rw',uri=True,timeout=.15)) as c:
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('BEGIN IMMEDIATE')
        if meta(c,'schema')!=SCHEMA:
            raise ValueError('Unexpected lab schema')
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise


def meta(c,k):
    r=c.execute('SELECT v FROM meta WHERE k=?',(k,)).fetchone()
    if not r:
        raise ValueError('Lab metadata missing: '+k)
    return json.loads(r[0])


def set_meta(c,k,v):
    c.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v',(k,canonical(v)))


def count(c,key,n=1):
    c.execute('INSERT INTO counters VALUES(?,?) ON CONFLICT(k) DO UPDATE SET n=n+excluded.n',(key,n))


def anchor(c,ident):
    if ident==0:
        return None
    r=c.execute('SELECT analysis_hash FROM decision WHERE id=?',(ident,)).fetchone()
    if not r:
        raise ValueError('Source missing watermark; do not reuse lab with reset/replaced DB')
    return r[0]


def check_bound(c,src,db):
    if meta(c,'source_path')!=str(db):
        raise ValueError('Lab bound to a different source path')
    config=meta(c,'design')
    if canonical(config)!=canonical(design(config['seed'])) or meta(c,'design_hash')!=hash_value(config):
        raise ValueError('Sampling design changed; start a new cohort')
    ident=meta(c,'cursor')
    if anchor(src,ident)!=meta(c,'cursor_hash') or anchor(src,meta(c,'initial_cursor'))!=meta(c,'initial_hash'):
        raise ValueError('Source identity/watermark mismatch')
    return config,ident


def init(db,lab,*,live=False,clock=utc):
    db,lab=paths(db,lab)
    if lab.exists():
        raise ValueError('Lab exists; never overwrite an existing cohort')
    with source(db,live) as s:
        last=s.execute('SELECT id,analysis_hash FROM decision ORDER BY id DESC LIMIT 1').fetchone()
        cursor,ah=(last['id'],last['analysis_hash']) if last else (0,None)
    start=checked_time(clock).isoformat()
    config=design(secrets.token_hex(32))
    lab.parent.mkdir(parents=True,exist_ok=True)
    fd=os.open(lab,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600); os.close(fd)
    try:
        with closing(sqlite3.connect(lab)) as c:
            c.executescript(DDL)
            for k,v in {'schema':SCHEMA,'source_path':str(db),'design':config,'design_hash':hash_value(config),
                        'started_at':start,'initial_cursor':cursor,'initial_hash':ah,'cursor':cursor,
                        'cursor_hash':ah,'label_cursor':0}.items():
                set_meta(c,k,v)
            c.commit()
    except BaseException:
        lab.unlink(missing_ok=True)
        raise
    return {'status':'COHORT_FROZEN','initial_cursor':cursor,'started_at':start,
            'design_hash':hash_value(config),'authority':'NONE'}


def raw_final_scores(s,fid,identity):
    """Bounded reuse of individually fetched fixture observations; no new probes."""
    rows=s.execute("SELECT * FROM observation_v3 WHERE fixture_id=? AND endpoint='fixtures' ORDER BY id DESC LIMIT 33",(fid,)).fetchall()
    if len(rows)>32:
        return [], 'RAW_FINAL_SCAN_TRUNCATED'
    verified=[]
    for r in rows:
        p=json.loads(r['provenance_json']); payload=json.loads(r['payload_json']); received=timestamp(r['received_at'])
        if not received or digest(r['payload_json'])!=r['content_hash'] or p.get('origin')!='API_FOOTBALL_HTTP' or p.get('source_fresh') is not True or p.get('cache_hit') is not False or timestamp(p.get('received_at'))!=received or (p.get('params') or {}).get('id')!=fid:
            continue
        call=s.execute('SELECT * FROM call_log WHERE id=?',(p.get('call_id'),)).fetchone()
        if not call or call['provider']!='api-football' or call['endpoint']!='fixtures' or call['fixture_id']!=fid or call['status']!='SUCCESS' or not timestamp(call['called_at']) or timestamp(call['called_at'])>received:
            continue
        if not isinstance(payload,list) or len(payload)!=1 or not isinstance(payload[0],dict): continue
        match=payload[0]; f=match.get('fixture') or {}; teams=match.get('teams') or {}; league=match.get('league') or {}
        if f.get('id')!=fid or league.get('id')!=identity.get('league_id') or league.get('season')!=identity.get('season') or (teams.get('home') or {}).get('id')!=identity.get('home_team_id') or (teams.get('away') or {}).get('id')!=identity.get('away_team_id') or not timestamp(f.get('date')) or timestamp(f['date'])!=timestamp(identity.get('kickoff')):
            continue
        status=(f.get('status') or {}).get('short')
        if status=='FT':
            score=match.get('goals'); origin='API_FOOTBALL_FIXTURE_FT'
        elif status in ('AET','PEN'):
            score=(match.get('score') or {}).get('fulltime'); origin='API_FOOTBALL_REGULAR_FULLTIME'
        else: continue
        if not valid_score(score): continue
        verified.append({'score_verified_at':r['received_at'],'final_home':score['home'],'final_away':score['away'],
                         'score_source':origin,'last_provider_status':status,'last_reason':'RAW_VERIFIED_SCORE',
                         'corners_verified_at':None,'final_corners':None,'observation_id':r['id'],'content_hash':r['content_hash']})
    return verified,None


def already_terminal(s,fid,identity):
    # Guard only: known outcomes are never used to select a group.
    if s.execute('SELECT 1 FROM final_verification WHERE fixture_id=? AND (score_verified_at IS NOT NULL OR corners_verified_at IS NOT NULL)',(fid,)).fetchone():
        return True
    r=s.execute('SELECT raw_json FROM fixture WHERE id=?',(fid,)).fetchone()
    if r:
        f=json.loads(r[0]); status=((f.get('fixture') or {}).get('status') or {}).get('short')
        if status in TERMINAL: return True
    raw,issue=raw_final_scores(s,fid,identity)
    if issue: raise ValueError(issue)
    return bool(raw)


def recorded_recheck(s,row,a):
    ai=a.get('openai') or {}; detail=ai.get('detail') or {}; dh=detail.get('snapshot_hash')
    if not dh or ai.get('valid_for_current_snapshot') is not True:
        return False
    f=a['fixture']; t=timestamp(row['decided_at'])
    for r in s.execute('SELECT * FROM ai_recheck WHERE fixture_id=? AND dossier_hash=?',(row['fixture_id'],dh)):
        start=timestamp(r['created_at']); end=timestamp(r['finished_at']); req=json.loads(r['request_json'])
        if start and start<=t and (not r['finished_at'] or (end and t<end)) and all(req.get('origin_'+x)==f.get(x) for x in ('minute','score','period')):
            return True
    return False


def champion_contract(s,fid,brain,con,as_of):
    # Compare immutable event identity, never the current mutable status or final outcome.
    # Repeated entries are not counted as new independent fixtures.
    key=group_key(fid,brain,con)
    for r in s.execute('SELECT entry_at,entry_json FROM decision_event_v3 WHERE fixture_id=? AND brain=?',(fid,brain)):
        t=timestamp(r['entry_at'])
        if not t or t>as_of:
            continue
        e=json.loads(r['entry_json']); ec=e.get('event_contract') or {}
        if e.get('mode')=='LIVE_SHADOW' and ec and group_key(fid,brain,ec)==key:
            return True
    return False


def extract_evidence(a,b,state,reasons,prov):
    f=a['fixture']; d=a['brains'][b]
    # Store compact evidence only. Full source remains linked via immutable decision hash.
    return {'fixture':{k:f.get(k) for k in ('fixture_id','league_id','season','kickoff','home_team_id','away_team_id','minute','period','extra','score')},
            'contract':d['event_contract'],'probability':d['probability'],'state':state,'reason_codes':reasons,
            'brain_state':d.get('state'),'strength':d.get('strength'),'quality':a['quality']['state'],
            'matrix':(a.get('coverage_matrix') or {}).get(b),'research':(a.get('candidate_lifecycle') or {}).get('state'),
            'master_review':((a.get('master') or {}).get('candidate_review') or {}).get('status'),
            'master_admission':(((a.get('master') or {}).get('shadow_admission') or {}).get('by_brain') or {}).get(b),
            'review_digest':(a.get('openai') or {}).get('current_evidence_digest'),
            'provenance_status':prov,'snapshot_fingerprint':a.get('snapshot_fingerprint'),
            'observed_at':a.get('data_observed_at'),'session_id':(a.get('data_provenance') or {}).get('session_id')}


def capture(db,lab,*,live=False,clock=utc):
    db,lab=paths(db,lab); stats=Counter(); batch=None
    with lab_conn(lab) as c:
        with source(db,live) as s:
            cfg,cursor=check_bound(c,s,db); start=timestamp(meta(c,'started_at'))
            rows=s.execute('SELECT * FROM decision WHERE id>? ORDER BY id LIMIT ?',(cursor,MAX_CAPTURE_ROWS)).fetchall()
            batch_started=checked_time(clock).isoformat() if rows else None
            for row in rows:
                ident=row['id']; stats['DECISIONS_READ']+=1
                try:
                    at=timestamp(row['decided_at']); now=checked_time(clock)
                    if not at or at<=start or not 0<=(now-at).total_seconds()<=MAX_AGE_SECONDS:
                        stats['STALE_PRE_COHORT_OR_FUTURE']+=1; continue
                    a=decode_decision_payload(s,row)
                    if (a.get('versions') or {}).get('engine')!=ENGINE or (a.get('fixture') or {}).get('demo'):
                        stats['LEGACY_OR_DEMO']+=1; continue
                    if already_terminal(s,row['fixture_id'],a.get('fixture') or {}):
                        stats['TERMINAL_ALREADY_KNOWN']+=1; continue
                    prov=verify(s,row,a); wait=recorded_recheck(s,row,a)
                    for b in BRAINS:
                        state,reasons=classify(a,b,prov,wait='RECHECK' if wait else None)
                        if state=='STRONG_NO_FREEZE_UNKNOWN' and (a.get('openai') or {}).get('valid_for_current_snapshot') is True and ((a.get('master') or {}).get('candidate_review') or {}).get('status') in AI_HOLDS:
                            state='STRONG_WAIT_AI_REVIEW'; reasons=[*reasons,'CURRENT_MASTER_AI_HOLD']
                        stats['CLASS:'+b+':'+state]+=1
                        if state not in RATES or not contract_ok(a,b,a['brains'][b]):
                            continue
                        d=a['brains'][b]; con=d['event_contract']; fid=row['fixture_id']; key=group_key(fid,b,con)
                        if c.execute('SELECT 1 FROM groups_v31 WHERE group_key=?',(key,)).fetchone():
                            stats['DUPLICATE_GROUP']+=1; continue
                        now=checked_time(clock)
                        if not 0<=(now-at).total_seconds()<=MAX_AGE_SECONDS:
                            stats['STALE_DURING_CAPTURE']+=1; continue
                        if champion_contract(s,fid,b,con,now):
                            stats['CHAMPION_CONTRACT_ALREADY_RECORDED']+=1; continue
                        st=stratum(a,b,state,reasons); included,n,den,h=draw(cfg['seed'],key,st)
                        p=a['data_provenance']; ev=extract_evidence(a,b,state,reasons,prov)
                        if batch is None:
                            batch=c.execute('INSERT INTO batches_v31(started_at) VALUES(?)',(batch_started,)).lastrowid
                        c.execute('''INSERT INTO groups_v31(batch_id,group_key,fixture_id,brain,decision_id,decided_at,captured_at,analysis_hash,
                            snapshot_id,observation_id,strata_json,evidence_json,included,inclusion_n,inclusion_d,draw_hash)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                            (batch,key,fid,b,ident,row['decided_at'],now.isoformat(),row['analysis_hash'],p['snapshot_id'],p['observation_id'],canonical(st),canonical(ev),int(included),n,den,h))
                        stats['GROUP_INCLUDED' if included else 'GROUP_NOT_INCLUDED']+=1
                except (ValueError,TypeError,AttributeError,KeyError):
                    stats['MALFORMED_OR_UNVERIFIED_DECISION']+=1
            if rows:
                set_meta(c,'cursor',rows[-1]['id']); set_meta(c,'cursor_hash',rows[-1]['analysis_hash'])
        for k,v in stats.items(): count(c,k,v)
    # The groups are already durable before this time is read. If the process
    # fails before sealing, those groups are never enrolled again or graded.
    if batch is not None:
        stamp=checked_time(clock).isoformat()
        with lab_conn(lab) as c:
            c.execute('INSERT INTO seals_v31 VALUES(?,?)',(batch,stamp))
    return dict(stats)


def result_from_verified_row(s,group,now):
    fid=group['fixture_id']; ev=json.loads(group['evidence_json']); enrolled=timestamp(group['sealed_at'])
    if not enrolled or enrolled<timestamp(group['captured_at']):
        return 'UNKNOWN',{'reason':'UNSEALED_OR_INVALID_CAPTURE_BATCH'}
    r=s.execute('SELECT * FROM final_verification WHERE fixture_id=?',(fid,)).fetchone()
    revised=s.execute('SELECT 1 FROM result_revision_v3 WHERE fixture_id=? LIMIT 1',(fid,)).fetchone() is not None
    if revised:
        return 'UNKNOWN',{'reason':'RESULT_REVISION_PRESENT'}
    raw,issue=raw_final_scores(s,fid,ev['fixture'])
    if issue:
        return 'UNKNOWN',{'reason':issue}
    if any(timestamp(x['score_verified_at'])>now or timestamp(x['score_verified_at'])<=enrolled for x in raw):
        return 'UNKNOWN',{'reason':'RAW_FINAL_NOT_STRICTLY_AFTER_ENROLLMENT_OR_FUTURE'}
    scores={(x['final_home'],x['final_away']) for x in raw}
    if len(scores)>1 or (r and r['score_verified_at'] and scores and (r['final_home'],r['final_away']) not in scores):
        return 'UNKNOWN',{'reason':'CONFLICTING_VERIFIED_SCORES'}
    if r and any(x in str(r['last_reason']) for x in ('CONFLICT','CORRECT')):
        return 'UNKNOWN',{'reason':'FINAL_SOURCE_CONFLICT'}
    if not r or not r['score_verified_at']:
        if not raw or group['brain']=='CORNERS':
            return 'PENDING_LABEL',{'reason':'NO_VERIFIED_FINAL_ROW_OR_POST_FT_CORNERS'}
        final=min(raw,key=lambda x:timestamp(x['score_verified_at'])); source_name='observation_v3/fixtures'
    else:
        final=dict(r); source_name='final_verification'
    score_t=timestamp(final.get('score_verified_at')); corner_t=timestamp(final.get('corners_verified_at'))
    if (score_t and score_t>now) or (corner_t and corner_t>now):
        return 'UNKNOWN',{'reason':'FUTURE_LABEL_TIMESTAMP'}
    if score_t and score_t<=enrolled or corner_t and corner_t<=enrolled:
        return 'UNKNOWN',{'reason':'LABEL_NOT_AFTER_ENROLLMENT'}
    state=label({'fixture':ev['fixture']},group['brain'],{'event_contract':ev['contract']},final,group['captured_at'],False)
    return state,{'source':source_name,'raw_observation_id':final.get('observation_id'),'raw_content_hash':final.get('content_hash'),'score_verified_at':final['score_verified_at'],
                  'corners_verified_at':final['corners_verified_at'],'score_source':final['score_source'],
                  'provider_status':final['last_provider_status'],'final_score':[final['final_home'],final['final_away']],
                  'final_corners':final['final_corners'],'reason':final['last_reason']}


def reconcile(db,lab,*,live=False,clock=utc):
    db,lab=paths(db,lab); stats=Counter()
    with lab_conn(lab) as c:
        with source(db,live) as s:
            check_bound(c,s,db); last=meta(c,'label_cursor')
            rows=c.execute('SELECT g.*,b.sealed_at FROM groups_v31 g LEFT JOIN seals_v31 b ON g.batch_id=b.batch_id WHERE g.included=1 AND g.id>? ORDER BY g.id LIMIT ?',(last,MAX_LABEL_ROWS)).fetchall()
            if not rows:
                set_meta(c,'label_cursor',0)
                return {'LABEL_SCAN_WRAPPED':1}
            for g in rows:
                now=checked_time(clock); state,ev=result_from_verified_row(s,g,now)
                # Match champion contract separately from label, not a reason to remove enrollment.
                try: ev['champion_same_contract_by_label_check']=champion_contract(s,g['fixture_id'],g['brain'],json.loads(g['evidence_json'])['contract'],now)
                except (ValueError,KeyError,TypeError,AttributeError): ev['champion_same_contract_by_label_check']=None
                h=hash_value([state,ev]); prev=c.execute('SELECT evidence_hash FROM label_v31 WHERE group_id=? ORDER BY id DESC LIMIT 1',(g['id'],)).fetchone()
                if not prev or prev[0]!=h:
                    c.execute('INSERT INTO label_v31(group_id,recorded_at,state,evidence_json,evidence_hash) VALUES(?,?,?,?,?)',(g['id'],now.isoformat(),state,canonical(ev),h))
                stats['LABEL:'+state]+=1
            set_meta(c,'label_cursor',rows[-1]['id'])
        for k,v in stats.items(): count(c,k,v)
    return dict(stats)


def report(lab):
    lab=Path(lab).resolve()
    if not lab.is_file(): raise ValueError('Missing lab')
    with closing(sqlite3.connect(lab.as_uri()+'?mode=ro',uri=True)) as c:
        c.row_factory=sqlite3.Row; c.execute('PRAGMA query_only=ON'); c.execute('BEGIN')
        if meta(c,'schema')!=SCHEMA: raise ValueError('Unexpected lab schema')
        counts=Counter(); strata=Counter(); fixtures=set(); included_fixtures=set()
        for r in c.execute('''SELECT g.fixture_id,g.brain,g.strata_json,g.included,b.sealed_at,
            (SELECT state FROM label_v31 l WHERE l.group_id=g.id ORDER BY id DESC LIMIT 1) label
            FROM groups_v31 g LEFT JOIN seals_v31 b ON g.batch_id=b.batch_id'''):
            st=json.loads(r['strata_json']); fixtures.add(r['fixture_id']); counts['groups_seen']+=1
            key=canonical(st); strata[(key,'seen')]+=1
            if r['included']:
                included_fixtures.add(r['fixture_id']); counts['included']+=1; state=(r['label'] or 'NOT_CHECKED') if r['sealed_at'] else 'UNSEALED'; counts[state]+=1
                strata[(key,state)]+=1
            else: counts['not_included']+=1; strata[(key,'not_included')]+=1
        return {'schema':SCHEMA,'authority':'NONE','design':meta(c,'design'),'design_hash':meta(c,'design_hash'),
                'started_at':meta(c,'started_at'),'initial_cursor':meta(c,'initial_cursor'),'cursor':meta(c,'cursor'),
                'counts':dict(counts),'unique_fixtures_seen':len(fixtures),'unique_fixtures_included':len(included_fixtures),
                'strata':[{'stratum':json.loads(k),'status':st,'count':v} for (k,st),v in sorted(strata.items())],
                'diagnostics':dict(c.execute('SELECT k,n FROM counters')),
                'limitations':['Prospective relative to stored observation/receipt, not certified event time. First observed eligible group only; missed states visible in counters.',
                 'No retrospective enrollment; no imputation; labels reuse verified finals or individual verified fixture observations; missingness may be non-random.',
                 'Contracts sharing fixtures are correlated. No policy or hit-rate superiority claim. No extra network or slots.']}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('command',choices=('init','capture','watch','reconcile','report'))
    p.add_argument('--db'); p.add_argument('--lab',required=True); p.add_argument('--live-read',action='store_true'); p.add_argument('--interval',type=int,default=15)
    args=p.parse_args()
    try:
        if args.command=='report': print(json.dumps(report(args.lab),indent=2,ensure_ascii=False)); return
        if not args.db: raise ValueError('--db is required')
        if args.command=='watch':
            if not args.live_read or args.interval<15: raise ValueError('Watch requires explicit --live-read and interval >=15 seconds')
            while True:
                try: print(json.dumps(capture(args.db,args.lab,live=True)),flush=True)
                except sqlite3.OperationalError as err:
                    if not any(k in str(err).lower() for k in ('locked','busy','interrupted','live_read_deadline')): raise
                    print('SOURCE_BUSY_OR_DEADLINE: skipped this cycle',flush=True)
                time.sleep(args.interval)
        else:
            fn={'init':init,'capture':capture,'reconcile':reconcile}[args.command]
            print(json.dumps(fn(args.db,args.lab,live=args.live_read),indent=2,ensure_ascii=False))
    except KeyboardInterrupt: print('LAB_STOPPED; production unchanged')
    except (ValueError,RuntimeError,OSError,sqlite3.Error) as e: p.exit(2,str(e)+'\n')

if __name__=='__main__': main()
