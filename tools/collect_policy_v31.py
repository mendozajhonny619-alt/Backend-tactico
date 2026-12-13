"""Prospective phase 1C. Separate cohort and first qualifying fixture only."""
import json
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
from elite_next.opportunity_policy_v31 import POLICY, eligible
from elite_next.opportunity_recovery import digest, number, timestamp
from elite_next.datatruth import normalize_stats
from elite_next.storage import decode_decision_payload
from elite_next.opportunity_sampling_v31 import ENGINE, AI_HOLDS, MAX_AGE_SECONDS, MAX_CAPTURE_ROWS, canonical, hash_value, group_key
from tools.audit_opportunity_recovery_v31 import verify
from tools.collect_opportunity_sample_v31 import (init, source, lab_conn, meta, set_meta, check_bound, paths, count, checked_time, utc, already_terminal, recorded_recheck, champion_contract, extract_evidence, reconcile)


def policy_init(db, lab, *, live=False, clock=utc):
    result=init(db,lab,live=live,clock=clock)
    with lab_conn(Path(lab).resolve()) as c:
        set_meta(c,'policy',POLICY); set_meta(c,'policy_hash',hash_value(POLICY))
        c.execute('CREATE UNIQUE INDEX policy_one_per_fixture ON groups_v31(fixture_id)')
    return {**result,'policy_hash':hash_value(POLICY)}


def check_policy(c):
    if meta(c,'policy')!=POLICY or meta(c,'policy_hash')!=hash_value(POLICY):
        raise ValueError('Frozen challenger policy mismatch; no automatic migration')


def window_counts(s,row,a):
    """Recompute corner differences from referenced snapshots; reject gaps/corrections."""
    w=a['momentum']['10']; p=a['data_provenance']; refs=w.get('snapshot_ids') or []
    if not 2<=len(refs)<=100 or refs[-1]!=p['snapshot_id']:
        return False
    values=[]; mins=[]; last=None
    for ref in refs:
        r=s.execute('SELECT * FROM snapshot WHERE id=? AND fixture_id=?',(ref,row['fixture_id'])).fetchone()
        if not r or digest(r['stats_json'])!=r['fingerprint']: return False
        stats=json.loads(r['stats_json']); sp=json.loads(r['provenance_json'])
        t=timestamp(r['received_at']); minute=r['minute']
        if not t or (last and (t-last).total_seconds()>POLICY['maximum_observation_gap_seconds']) or (last and t<=last) or type(minute) is not int or (mins and minute<mins[-1]): return False
        if sp.get('period')!='1H' or sp.get('session_id')!=p.get('session_id') or sp.get('source_fresh') is not True or sp.get('cache_hit') is not False: return False
        o=s.execute('SELECT * FROM observation_v3 WHERE id=? AND fixture_id=?',(sp.get('observation_id'),row['fixture_id'])).fetchone()
        if not o or o['endpoint']!='fixtures/statistics' or digest(o['payload_json'])!=o['content_hash'] or timestamp(o['received_at'])!=t: return False
        op=json.loads(o['provenance_json']); f=a['fixture']
        if op.get('source_fresh') is not True or op.get('origin')!='API_FOOTBALL_HTTP' or op.get('cache_hit') is not False or normalize_stats(json.loads(o['payload_json']),f['home_team_id'],f['away_team_id'])!=stats: return False
        pair=[(stats.get(k) or {}).get('corners') for k in ('home','away')]
        if not all(number(v) and v>=0 and int(v)==v for v in pair) or (values and any(v<old for v,old in zip(pair,values[-1]))): return False
        values.append(pair); mins.append(minute); last=t
    delta=[b-a for a,b in zip(values[0],values[-1])]
    return mins[-1]-mins[0]==w['exposure_minutes'] and delta==[w['deltas'][k]['corners'] for k in ('home','away')]


def policy_capture(db,lab,*,live=False,clock=utc):
    db,lab=paths(db,lab); stats=Counter(); batch=None
    with lab_conn(lab) as c:
        check_policy(c)
        with source(db,live) as s:
            _,cursor=check_bound(c,s,db); start=timestamp(meta(c,'started_at'))
            rows=s.execute('SELECT * FROM decision WHERE id>? ORDER BY id LIMIT ?',(cursor,MAX_CAPTURE_ROWS)).fetchall()
            for row in rows:
                stats['DECISIONS_READ']+=1; now=checked_time(clock); at=timestamp(row['decided_at'])
                if not at or at<=start or not 0<=(now-at).total_seconds()<=MAX_AGE_SECONDS:
                    stats['STALE_PRE_COHORT_OR_FUTURE']+=1; continue
                try:
                    a=decode_decision_payload(s,row); f=a.get('fixture') or {}; b=(a.get('brains') or {}).get('CORNERS') or {}
                    if (a.get('versions') or {}).get('engine')!=ENGINE or f.get('demo') or f.get('period')!='1H' or type(f.get('minute')) is not int or not POLICY['minimum_minute']<=f['minute']<=POLICY['maximum_minute']:
                        continue
                    stats['WINDOW_STATES']+=1
                    if b.get('reason')!='CORNER_WAIT_MINUTE_SAMPLE': continue
                    fid=row['fixture_id']
                    if c.execute('SELECT 1 FROM groups_v31 WHERE fixture_id=?',(fid,)).fetchone():
                        stats['DUPLICATE_FIXTURE']+=1; continue
                    prov=verify(s,row,a)
                    if not eligible(a,prov) or not window_counts(s,row,a):
                        stats['EVIDENCE_NOT_CERTIFIED']+=1; continue
                    if already_terminal(s,fid,f) or recorded_recheck(s,row,a) or ((a.get('master') or {}).get('candidate_review') or {}).get('status') in AI_HOLDS:
                        stats['SAFETY_OR_RECHECK_HOLD']+=1; continue
                    con=b['event_contract']; now=checked_time(clock)
                    if not 0<=(now-at).total_seconds()<=MAX_AGE_SECONDS: stats['STALE_DURING_CAPTURE']+=1; continue
                    if champion_contract(s,fid,'CORNERS',con,now): stats['CHAMPION_ALREADY_RECORDED']+=1; continue
                    if batch is None: batch=c.execute('INSERT INTO batches_v31(started_at) VALUES(?)',(now.isoformat(),)).lastrowid
                    key=group_key(fid,'CORNERS',con); p=a['data_provenance']; w=a['momentum']['10']
                    ev=extract_evidence(a,'CORNERS','EXPERIMENTAL_POLICY_MATCH',[b['reason']],prov)
                    ev.update(policy=POLICY['id'],exposure=w['exposure_minutes'],window_corners=b['observed_evidence']['corners_10m'],window_snapshot_ids=w['snapshot_ids'],scope='PRE_CANDIDATE_ONLY',champion_reason=b['reason'])
                    st={'brain':'CORNERS','league_id':f['league_id'],'season':f['season'],'phase':f['period'],'quality':a['quality']['state'],'policy':POLICY['id']}
                    c.execute('''INSERT INTO groups_v31(batch_id,group_key,fixture_id,brain,decision_id,decided_at,captured_at,analysis_hash,snapshot_id,observation_id,strata_json,evidence_json,included,inclusion_n,inclusion_d,draw_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,1,1,?)''',(batch,key,fid,'CORNERS',row['id'],row['decided_at'],now.isoformat(),row['analysis_hash'],p['snapshot_id'],p['observation_id'],canonical(st),canonical(ev),hash_value([POLICY,key])))
                    stats['POLICY_MATCH']+=1
                except (ValueError,TypeError,AttributeError,KeyError): stats['MALFORMED_DECISION']+=1
            if rows:
                set_meta(c,'cursor',rows[-1]['id']); set_meta(c,'cursor_hash',rows[-1]['analysis_hash'])
        for k,v in stats.items(): count(c,k,v)
    if batch is not None:
        with lab_conn(lab) as c:
            c.execute('INSERT INTO seals_v31 VALUES(?,?)',(batch,checked_time(clock).isoformat()))
    return dict(stats)


def policy_report(lab):
    with closing(sqlite3.connect(Path(lab).resolve().as_uri()+'?mode=ro',uri=True,timeout=.15)) as c:
        c.row_factory=sqlite3.Row; c.execute('PRAGMA query_only=ON'); c.execute('BEGIN'); check_policy(c)
        counts=Counter(); comparison=Counter(); squared=0.; n=0
        for r in c.execute('''SELECT g.evidence_json,b.sealed_at,l.state,l.evidence_json AS label_evidence FROM groups_v31 g LEFT JOIN seals_v31 b ON b.batch_id=g.batch_id LEFT JOIN label_v31 l ON l.id=(SELECT MAX(id) FROM label_v31 WHERE group_id=g.id)'''):
            state=(r['state'] or 'NOT_CHECKED') if r['sealed_at'] else 'UNSEALED'; counts[state]+=1
            ev=json.loads(r['label_evidence'] or '{}'); flag=ev.get('champion_same_contract_by_label_check')
            comparison['CHAMPION_SAME_CONTRACT' if flag is True else 'NOT_OBSERVED_BY_LABEL_CHECK' if flag is False else 'UNKNOWN']+=1
            if state in ('WON','LOST'):
                p=json.loads(r['evidence_json'])['probability']; squared+=(p-(state=='WON'))**2; n+=1
        return {'policy':POLICY,'policy_hash':hash_value(POLICY),'started_at':meta(c,'started_at'),'initial_cursor':meta(c,'initial_cursor'),'cursor':meta(c,'cursor'),'fixtures':sum(counts.values()),'counts':dict(counts),'champion_overlap':dict(comparison),'brier_closed_only':squared/n if n else None,'closed_n':n,'diagnostics':dict(c.execute('SELECT k,n FROM counters')),'status':'NOT_VALIDATED_NO_PROMOTION','limitations':['One early pre-candidate per fixture; not full master admission or a cap simulation.','Labels may be missing non-randomly; same contract check is as of last reconciliation, not permanent.','No superiority claim or official signals.']}
