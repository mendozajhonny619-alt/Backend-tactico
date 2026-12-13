"""R5.4 additive OpenAI-Master audit; wraps the existing audit without changing its schema."""
import json
from collections import Counter
from .ai_audit import build_daily_impact as _base_build_daily_impact, fixture_impact


def build_daily_impact(store, day=None):
    report=_base_build_daily_impact(store,day=day)
    day=report.get('day_utc')
    with store.lock,store.conn() as c:
        reviews=c.execute('SELECT status,payload_json FROM ai_review_history_v34 WHERE created_at LIKE ?',
                          (str(day)+'%',)).fetchall()
        collaborations=c.execute('SELECT phase,master_before,master_after,details_json FROM ai_collaboration WHERE created_at LIKE ?',
                                  (str(day)+'%',)).fetchall()
        dispatch=c.execute('SELECT reason,COUNT(*) n FROM next22_ai_dispatch WHERE created_at LIKE ? GROUP BY reason',
                           (str(day)+'%',)).fetchall()
    verdicts=Counter();valid_refs=invalid_refs=0;sizes=[]
    for row in reviews:
        payload=json.loads(row['payload_json'] or '{}')
        answer=payload.get('answer') or {}
        if answer.get('status'):verdicts[answer['status']]+=1
        validation=payload.get('reference_validation') or {}
        if validation.get('valid') is True:valid_refs+=1
        elif validation:invalid_refs+=1
        size=payload.get('dossier_bytes')
        if isinstance(size,int):sizes.append(size)
    official_changed=0;candidate_changed=0;actions=Counter();considered=0;phase_counts=Counter()
    for row in collaborations:
        phase=row['phase'];phase_counts[phase]+=1
        if phase!='REVIEW_CONSIDERED_BY_MASTER':continue
        considered+=1
        if row['master_before'] is not None and row['master_after'] is not None and row['master_before']!=row['master_after']:
            official_changed+=1
        details=json.loads(row['details_json'] or '{}')
        if details.get('changed_candidate_stage'):candidate_changed+=1
        if details.get('master_action'):actions[details['master_action']]+=1
    stale=phase_counts.get('STALE_REVIEW',0)
    report.update({
        'review_verdicts':dict(verdicts),
        'reviews_considered_by_master':considered,
        'official_master_status_changes':official_changed,
        'candidate_review_state_changes':candidate_changed,
        'master_actions':dict(actions),
        'master_review_decisions':phase_counts.get('MASTER_REVIEW_DECISION',0),
        'stale_reviews':stale,
        'stale_review_rate':round(stale/max(1,considered+stale),4),
        'reference_validation':{'valid_reviews':valid_refs,'invalid_reviews':invalid_refs},
        'dossier_size_bytes':{'samples':len(sizes),'max':max(sizes) if sizes else None,
                              'mean':round(sum(sizes)/len(sizes),1) if sizes else None},
        'openai_dispatch_reasons':{r['reason']:int(r['n']) for r in dispatch},
        'official_status_note':'NO_BET puede mantenerse correctamente por el gate de calibracion/mercado; los cambios de candidate_review se miden por separado.',
        'genuine_improvement_proven':False,
    })
    return report
