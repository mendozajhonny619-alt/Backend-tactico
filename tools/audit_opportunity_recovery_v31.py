"""Offline read-only laboratory. Run with a stopped-system SQLite copy."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import zlib
import os
from datetime import date, datetime, time, timedelta, timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from elite_next.opportunity_recovery import BRAINS, HORIZON, classify, contract_ok, digest, label, timestamp, valid_score
from elite_next.datatruth import normalize_stats
from elite_next.match_clock import normalize_clock
from elite_next.storage import decode_decision_payload, jd

from elite_next.version import VERSION
BOLIVIA=timezone(timedelta(hours=-4))
REQUIRED={'decision','snapshot','observation_v3','decision_event_v3','final_verification','next2_scan_trace','call_log','result_revision_v3','event_log'}

def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()

def cohort(date_from=None,date_to=None):
    start=datetime.combine(date.fromisoformat(date_from),time.min,BOLIVIA) if date_from else None
    end=datetime.combine(date.fromisoformat(date_to)+timedelta(days=1),time.min,BOLIVIA) if date_to else None
    if start and end and start>=end: raise ValueError('Invalid cohort dates')
    return start,end

def within(stamp,bounds):
    t=timestamp(stamp); start,end=bounds
    return bool(t and (start is None or t>=start) and (end is None or t<end))

def verify(c, row, a):
    if digest(jd(a))!=row['analysis_hash'] or a.get('fixture_id')!=row['fixture_id']:
        return 'DECISION_HASH_OR_ID_MISMATCH'
    p=a.get('data_provenance') or {}; f=a.get('fixture') or {}; t=timestamp(row['decided_at'])
    s=c.execute('SELECT * FROM snapshot WHERE id=? AND fixture_id=?',(p.get('snapshot_id'),row['fixture_id'])).fetchone()
    if not s: return 'MISSING_SNAPSHOT'
    sp=json.loads(s['provenance_json']); st=timestamp(s['received_at']); clock=timestamp(sp.get('clock_received_at'))
    if not t or not st or not clock or not (0<=(t-st).total_seconds()<=180 and clock<=st and (st-clock).total_seconds()<=180): return 'RECEIPT_OR_CLOCK_UNSAFE'
    if not sp.get('session_id') or sp.get('session_id')!=p.get('session_id') or sp.get('source_fresh') is not True or sp.get('origin')!='API_FOOTBALL_HTTP' or sp.get('cache_hit') is True: return 'SESSION_OR_FRESHNESS_UNVERIFIED'
    if f.get('period') not in ('1H','2H') or sp.get('period')!=f.get('period') or type(f.get('minute')) is not int or type(s['minute']) is not int or abs(f['minute']-s['minute'])>3 or f.get('score')!={'home':s['score_home'],'away':s['score_away']}: return 'PHASE_SCORE_OR_MINUTE_MISMATCH'
    if not valid_score(f.get('score')) or not normalize_clock(f)['valid'] or not normalize_clock({'period':sp.get('period'),'minute':s['minute'],'extra':sp.get('extra')})['valid']: return 'PHASE_SCORE_OR_MINUTE_MISMATCH'
    current_clock=timestamp(((a.get('quality') or {}).get('clock') or {}).get('clock_received_at'))
    if not current_clock or not 0<=(t-current_clock).total_seconds()<=180: return 'FIXTURE_CLOCK_UNSAFE'
    if timestamp(p.get('stats_received_at'))!=st or timestamp(a.get('data_observed_at'))!=st or timestamp(sp.get('received_at'))!=st: return 'RECEIPT_LINK_MISMATCH'
    if digest(s['stats_json'])!=s['fingerprint'] or s['fingerprint']!=a.get('snapshot_fingerprint') or json.loads(s['stats_json'])!=a.get('observed_stats'): return 'SNAPSHOT_HASH_MISMATCH'
    oid=sp.get('observation_id')
    if not oid or oid!=p.get('observation_id'): return 'OBSERVATION_LINK_MISSING'
    o=c.execute('SELECT * FROM observation_v3 WHERE id=?',(oid,)).fetchone()
    if not o or o['fixture_id']!=row['fixture_id'] or o['endpoint']!='fixtures/statistics' or digest(o['payload_json'])!=o['content_hash'] or timestamp(o['received_at'])!=st: return 'RAW_OBSERVATION_UNVERIFIED'
    identity=sp.get('fixture_identity') or {}
    if identity.get('fixture_id')!=row['fixture_id'] or not timestamp(identity.get('kickoff')) or timestamp(identity['kickoff'])>t or identity.get('home_team_id')==identity.get('away_team_id') or any(identity.get(k) is None or identity.get(k)!=f.get(k) for k in ('league_id','season','kickoff','home_team_id','away_team_id')): return 'FIXTURE_IDENTITY_UNVERIFIED'
    raw=json.loads(o['payload_json']); op=json.loads(o['provenance_json']);
    if not isinstance(raw,list) or op.get('source_fresh') is not True or op.get('origin')!='API_FOOTBALL_HTTP' or op.get('cache_hit') is True or normalize_stats(raw,identity['home_team_id'],identity['away_team_id'])!=json.loads(s['stats_json']): return 'RAW_STATS_MISMATCH'
    windows=a.get('momentum') or {}; adjacent=windows.get('adjacent_5') or {}
    for w in [windows.get(x) or {} for x in ('5','10','15')]+[adjacent.get('prior') or {}]:
        if not any((w.get('verified_fields') or {}).values()): continue
        refs=w.get('snapshot_ids') or []; obs=w.get('observation_ids') or []
        if not refs or len(refs)!=len(set(refs)) or len(obs)!=len(refs) or len(set(obs))!=len(obs) or refs[0]!=w.get('start_snapshot_id') or refs[-1]!=w.get('end_snapshot_id'): return 'WINDOW_REFERENCE_UNSAFE'
        if any(type(ref) is not int or ref>s['id'] for ref in refs): return 'WINDOW_REFERENCE_UNSAFE'
        last=None
        for ref,expected in zip(refs,obs):
            wr=c.execute('SELECT received_at,provenance_json FROM snapshot WHERE id=? AND fixture_id=?',(ref,row['fixture_id'])).fetchone()
            if not wr: return 'WINDOW_REFERENCE_UNSAFE'
            wp=json.loads(wr['provenance_json']); wt=timestamp(wr['received_at'])
            if not wt or wt>st or (last and wt<=last) or wp.get('session_id')!=sp.get('session_id') or wp.get('period')!=sp.get('period') or str(wp.get('observation_id'))!=str(expected): return 'WINDOW_REFERENCE_UNSAFE'
            last=wt
    return 'VERIFIED_LINKS'

def run(db, out, date_from=None, date_to=None):
    bounds=cohort(date_from,date_to)
    db=Path(db).resolve(); out=Path(out).resolve()
    if not db.is_file() or db.suffix.lower()=='.zip': raise ValueError('Provide an existing SQLite file, not ZIP')
    # New directory only; no output in production data or source directory.
    if out.exists() or db.parent in (out,*out.parents) or Path(__file__).resolve().parents[1] in (out,*out.parents) or any(p.name.lower()=='data' for p in (out,*out.parents)): raise ValueError('Output must be a new directory outside source and data')
    if any(Path(str(db)+ext).exists() for ext in ('-wal','-shm','-journal')): raise ValueError('Use a clean, stopped-system SQLite copy without sidecars')
    before=sha(db); out.parent.mkdir(parents=True,exist_ok=True)
    counts=Counter(); funnel=defaultdict(set); seen=set(); seen_obs=set(); issues=Counter(); ledger=Counter(); history=defaultdict(list); scan_reasons=defaultdict(set); brain_states=Counter(); group_labels=Counter(); ledger_reconciliation=Counter()
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='.recovery-') as tmp:
        dest=Path(tmp)/'report'; dest.mkdir()
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True)) as c:
            c.row_factory=sqlite3.Row; c.execute('PRAGMA query_only=ON'); c.execute('BEGIN')
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            missing=REQUIRED-tables
            if missing: raise ValueError('Missing source tables: '+', '.join(sorted(missing)))
            for r in c.execute('SELECT * FROM next2_scan_trace ORDER BY id'):
                if not within(r['created_at'],bounds): continue
                try:
                    rows=json.loads(zlib.decompress(r['compressed_rows'])); summary=json.loads(r['summary_json'])
                    if summary.get('version') not in ('NEXT3_COVERAGE_AND_EVIDENCE_SCAN','NEXT3_TEMPORAL_CONTINUITY_SCAN_V2'): counts['non_v3_scan_rows']+=1; continue
                    if summary.get('total_discovered',0)>len(rows): issues['TRUNCATED_SCAN_TRACE']+=1
                    for s in rows:
                        fid=s.get('fixture_id')
                        if type(fid) is not int: continue
                        funnel['discovered'].add(fid)
                        scan_reasons[fid].update(str(code) for code in (s.get('reasons') or []))
                        if s.get('status') not in ('EXCLUDED_OR_REVIEW',None): funnel['eligible_scan_record'].add(fid)
                        if s.get('selected') is True: funnel['selected_for_probe'].add(fid)
                except (ValueError,TypeError,AttributeError,zlib.error): issues['INVALID_SCAN_TRACE']+=1
            for r in c.execute("SELECT fixture_id,called_at,status FROM call_log WHERE endpoint='fixtures/statistics' AND fixture_id IS NOT NULL AND provider='api-football'"):
                if within(r['called_at'],bounds):
                    funnel['statistics_call_recorded'].add(r['fixture_id'])
                    if r['status']=='SUCCESS': funnel['statistics_success_recorded'].add(r['fixture_id'])
            for r in c.execute('SELECT * FROM decision_event_v3 ORDER BY id'):
                try: e=json.loads(r['entry_json'])
                except (ValueError,TypeError): issues['INVALID_LEDGER_JSON']+=1; continue
                if not isinstance(e,dict): issues['INVALID_LEDGER_JSON']+=1; continue
                if e.get('mode')!='LIVE_SHADOW': counts['non_live_ledger_rows']+=1; continue
                history[(r['fixture_id'],r['brain'])].append((r['entry_at'],e))
                if not within(r['entry_at'],bounds): continue
                ledger[(r['brain'],r['status'])]+=1; funnel['frozen'].add(r['fixture_id'])
                if r['status'] in ('WON','LOST'):
                    funnel['settled_ledger'].add(r['fixture_id'])
                    # Audit only the final label, not retrospective features.
                    try:
                        outcome=json.loads(r['outcome_json'] or '{}'); con=e.get('event_contract') or {}; old=e.get('entry_score'); new=outcome.get('final_score'); typ=r['brain']; line=con.get('line')
                        if not valid_score(old) or not valid_score(new) or any(new[k]<old[k] for k in ('home','away')): raise ValueError('score')
                        if typ=='CORNERS':
                            actual=outcome.get('final_corners'); baseline=con.get('entry_corners_total'); good=type(actual) is int and type(baseline) in (int,float) and actual>=baseline and line==baseline+1.5 and con.get('event_type')=='CORNERS_OVER'; hit=good and actual>line
                        else:
                            good=line==sum(old[k] for k in ('home','away'))+.5 and con.get('event_type')==BRAINS[typ][0]; hit=(new==old) if typ=='FT' else sum(new[k] for k in ('home','away'))>line
                        if not good: raise ValueError('contract')
                        ledger_reconciliation['outcome_agrees' if ('WON' if hit else 'LOST')==r['status'] else 'outcome_mismatch']+=1
                    except (ValueError,TypeError,KeyError,AttributeError): ledger_reconciliation['unverifiable']+=1
            with (dest/'states.csv').open('w',encoding='utf-8',newline='') as f:
                writer=csv.writer(f); writer.writerow(['fixture_id','decision_id','decided_at','brain','event_type','minute','score','line','probability','snapshot_id','classification','reason_codes','label','first_group_state','matching_contract_in_ledger'])
                for row in c.execute('SELECT * FROM decision ORDER BY decided_at,id'):
                    if not within(row['decided_at'],bounds): continue
                    counts['decision_rows_total_in_window']+=1; fid=row['fixture_id']
                    try:
                        a=decode_decision_payload(c,row)
                        if (a.get('versions') or {}).get('engine')!=VERSION or (a.get('fixture') or {}).get('demo'): counts['legacy_or_demo_decisions_excluded']+=1; continue
                        counts['decision_rows']+=1; funnel['analyzed'].add(fid); prov=verify(c,row,a)
                        if prov!='VERIFIED_LINKS': issues[prov]+=1
                        else: funnel['linked_capture'].add(fid)
                        if (a.get('scout') or {}).get('state')=='PRE_CANDIDATE': funnel['pre_candidate_record'].add(fid)
                        final=c.execute('SELECT * FROM final_verification WHERE fixture_id=?',(fid,)).fetchone(); final=dict(final) if final else None
                        revised=bool(c.execute('SELECT 1 FROM result_revision_v3 WHERE fixture_id=? LIMIT 1',(fid,)).fetchone())
                        for brain in BRAINS:
                            d=(a.get('brains') or {}).get(brain) or {}; con=d.get('event_contract') or {}; p=a.get('data_provenance') or {}; fx=a.get('fixture') or {}
                            strong=d.get('state')=='CANDIDATE' and d.get('strength')=='STRONG'
                            if strong: counts['strong_evaluations']+=1; funnel['strong'].add((fid,brain))
                            if strong and (a.get('candidate_lifecycle') or {}).get('ready') is True: funnel['research_ready'].add((fid,brain))
                            # Freeze links require the same recorded snapshot AND entry contract; no inferred capacity.
                            matches=[(t,e) for t,e in history[(fid,brain)] if e.get('event_contract')==con and con]
                            exact=any((e.get('provenance') or {}).get('snapshot_id')==p.get('snapshot_id') and p.get('snapshot_id') is not None and e.get('entry_minute')==fx.get('minute') and timestamp(t) and timestamp(row['decided_at']) and 0<=(timestamp(t)-timestamp(row['decided_at'])).total_seconds()<=30 and e.get('probability')==d.get('probability') for t,e in matches)
                            # Durable recheck evidence is matched to the current reviewed dossier, origin, and interval. It is not proof of in-memory queue state.
                            wait=None
                            review=a.get('openai') or {}; details=review.get('detail') or {}; ds=details.get('snapshot_hash'); dt=timestamp(row['decided_at'])
                            if strong and ds and review.get('valid_for_current_snapshot') is True and 'ai_recheck' in tables:
                                for rr in c.execute('SELECT * FROM ai_recheck WHERE fixture_id=? AND dossier_hash=?',(fid,ds)):
                                    rq=json.loads(rr['request_json']); ct=timestamp(rr['created_at']); ft=timestamp(rr['finished_at'])
                                    if ct and dt and ct<=dt and (not ft or dt<ft) and rq.get('origin_minute')==fx.get('minute') and rq.get('origin_score')==fx.get('score') and rq.get('origin_period')==fx.get('period'):
                                        wait='RECHECK'; break
                            state,reasons=classify(a,brain,prov,frozen=exact,wait=wait)
                            obskey=(fid,brain,p.get('observation_id'),fx.get('minute'),json.dumps(fx.get('score'),sort_keys=True),state)
                            if p.get('observation_id') is not None and obskey in seen_obs: counts['duplicate_states']+=1; continue
                            if p.get('observation_id') is not None: seen_obs.add(obskey)
                            counts['state:'+state]+=1; brain_states[(brain,state)]+=1
                            group=(fid,brain,con.get('event_type'),con.get('horizon'),con.get('line'),json.dumps(con.get('entry_score'),sort_keys=True))
                            usable=prov=='VERIFIED_LINKS' and state not in ('UNRECONSTRUCTABLE','TEMPORAL_UNSAFE','NO_VALID_DATA','NO_FORECAST','COVERAGE_POLICY_BLOCK') and contract_ok(a,brain,d)
                            first=usable and group not in seen
                            outcome=label(a,brain,d,final,row['decided_at'],revised) if usable else 'UNKNOWN'
                            if first: seen.add(group); counts['first_group:'+outcome]+=1; group_labels[(brain,state,outcome)]+=1
                            writer.writerow([fid,row['id'],row['decided_at'],brain,con.get('event_type'),fx.get('minute'),json.dumps(fx.get('score')),d.get('line'),d.get('probability'),p.get('snapshot_id'),state,'|'.join(reasons),outcome,int(first),int(bool(matches))])
                            if brain=='FT' and usable:
                                sec=d.get('secondary_under') or {}
                                if contract_ok(a,brain,sec,True):
                                    sc=sec['event_contract']; g=(fid,brain,'UNDER_LINE',HORIZON,sc['line'],json.dumps(sc['entry_score'],sort_keys=True)); first2=g not in seen
                                    if first2: seen.add(g); counts['secondary_group:'+label(a,brain,sec,final,row['decided_at'],revised)]+=1
                # Missing or incomplete evidence remains a separate count.
                    except (ValueError,TypeError,KeyError,AttributeError) as err: issues['MALFORMED_DECISION']+=1
            with (dest/'fixtures.csv').open('w',encoding='utf-8',newline='') as ff:
                ww=csv.writer(ff); stages=('discovered','eligible_scan_record','selected_for_probe','statistics_call_recorded','statistics_success_recorded','linked_capture','analyzed','pre_candidate_record','frozen','settled_ledger'); ww.writerow(['fixture_id',*stages,'discovery_classification','scan_reasons_json'])
                all_ids=set().union(*(funnel[k] for k in stages))
                for fid in sorted(all_ids):
                    kind=('COVERAGE_POLICY_BLOCK' if fid in funnel['discovered'] and fid not in funnel['eligible_scan_record'] else 'NO_PROBE_RECORDED_UNKNOWN_DATA' if fid in funnel['discovered'] and fid not in funnel['statistics_call_recorded'] and fid not in funnel['linked_capture'] else 'NO_LINKED_CAPTURE_IN_WINDOW' if fid not in funnel['linked_capture'] else 'LINKED_CAPTURE_IN_WINDOW')
                    ww.writerow([fid,*[int(fid in funnel[k]) for k in stages],kind,json.dumps(sorted(scan_reasons[fid]),ensure_ascii=False)])
            c.rollback()
        if sha(db)!=before or any(Path(str(db)+ext).exists() for ext in ('-wal','-shm','-journal')): raise RuntimeError('Source changed during audit; report not published')
        unprobed=funnel['discovered']-funnel['statistics_call_recorded']
        summary={'schema':'NEXT31_RECOVERY_1A_PREVIEW','policy':'OFFLINE_DIAGNOSTIC_NO_AUTHORITY','cohort':{'date_from':date_from,'date_to':date_to,'timezone':'America/La_Paz'},'source_sha256':before,'source_unchanged':True,'funnel':{k:len(v) for k,v in sorted(funnel.items())},'discovered_without_recorded_statistics_call':len(unprobed),'counts':dict(counts),'source_issues':dict(issues),'ledger':{'/'.join(k):v for k,v in ledger.items()},'ledger_outcome_reconciliation':dict(ledger_reconciliation),'brain_states':{'/'.join(k):v for k,v in brain_states.items()},'first_group_labels':{'/'.join(k):v for k,v in group_labels.items()},'limitations':['Cohort uses Bolivia dates; labels and ledger matching may come from later observations. Funnel stages may not be nested. Strong/research counts are fixture-brain pairs.','No recorded call is not proof of no probe. Durable recheck records do not certify in-memory state. No inference of capacity or cooldown from absent evidence.','Recorded links and hashes do not certify provider event time or independently replay every feature.','First-group labels are diagnostic, not prospective validation; repeated fixtures are correlated.','No challenger policy, no production changes, no recovery signal.']}
        (dest/'summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf-8')
        (dest/'README.md').write_text('# OpportunityRecoveryAI - 1A preview\n\n'+ '\n'.join(f'- {x}' for x in summary['limitations'])+'\n\n## Funnel\n'+ '\n'.join(f'- {k}: {v}' for k,v in summary['funnel'].items())+'\n\n## Source issues\n'+json.dumps(dict(issues),indent=2)+'\n',encoding='utf-8')
        os.rename(dest,out)
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--db',required=True); p.add_argument('--out',required=True); p.add_argument('--date-from'); p.add_argument('--date-to'); args=p.parse_args()
    try: print(json.dumps(run(args.db,args.out,args.date_from,args.date_to),indent=2))
    except (ValueError,RuntimeError,OSError,sqlite3.Error) as e: p.exit(2,str(e)+'\n')
if __name__=='__main__': main()
