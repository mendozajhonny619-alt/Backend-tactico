"""Read-only OpenAI vs NEXUS comparison. Never manufactures impact or accuracy.

Every assertion is about recorded snapshots, not what OpenAI might have done.
No web tools, additional provider calls, or hidden AI model requests here.
"""
from datetime import datetime,timezone

DESKS=('GOLES','FT','CORNERS')
KNOWN_ROOTS=('fixture','coverage','quality','momentum','brains','research',
             'tactics','coverage_matrix','odds','master_initial','snapshot_fingerprint','data_observed_at')


def compare_review(before,after,review):
    """Compact paired before/after record for an accepted current-snapshot review."""
    answer=(review or {}).get('answer') or {}
    def normalized(a):
        result={}
        for name in DESKS:
            desk=((a or {}).get('brains') or {}).get(name) or {}
            result[name]={key:desk.get(key) for key in ('state','reason','line','probability','strength')}
        return result
    base=(before or {}).get('master') or {}
    final=(after or {}).get('master') or {}
    refs=answer.get('evidence_refs') or []
    validation=review.get('reference_validation') or {'valid':None,
                  'scope':'LEGACY_DOSSIER_NOT_RETAINED','semantic_truth_verified':False}
    bad=validation.get('invalid_paths') or []
    before_candidate=(base.get('candidate_review') or {}).get('status')
    after_candidate=(final.get('candidate_review') or {}).get('status')
    return {'policy':'NO_WEB_TOOLS_EXPEDIENT_ONLY',
            'fixture_id':(before or {}).get('fixture_id'),
            'data_snapshot_hash':review.get('snapshot_hash'),
            'before':{'brains':normalized(before),
                      'master_status':base.get('official_status'),
                      'master_reasons':base.get('reason_codes',[])},
            'openai':{'verdict':answer.get('status'),'focus_brain':answer.get('focus_brain'),
                      'explanation':answer.get('explanation'),
                      'contradictions':answer.get('contradictions') or [],
                      'uncertainties':answer.get('uncertainties') or [],
                      'check_requested':answer.get('check'),
                      'evidence_refs':refs,'unrecognized_evidence_refs':bad,
                      'reference_validation':validation},
            'after':{'brains':normalized(after),
                     'master_status':final.get('official_status'),
                     'master_reasons':final.get('reason_codes',[])},
            'changed_master_status':base.get('official_status')!=final.get('official_status'),
            'changed_candidate_review_state':before_candidate!=after_candidate,
            'candidate_review_before':before_candidate,
            'candidate_review_after':after_candidate,
            'outcome_at_review':'PENDING_OR_NOT_PAIRED',
            'claim_improved_accuracy':False,
            'note':'No se atribuyen aciertos a OpenAI sin evaluacion prospectiva pareada.'}


def _date(day):
    if day is None:return datetime.now(timezone.utc).date().isoformat()
    if not isinstance(day,str) or len(day)!=10:
        raise ValueError('Invalid ISO date')
    datetime.strptime(day,'%Y-%m-%d')
    return day


def build_daily_impact(store, day=None):
    """Summarize genuine records (UTC); missing attempts are not successful."""
    day=_date(day)
    with store.lock,store.conn() as c:
        attempts=c.execute('SELECT outcome,COUNT(*) n,COALESCE(SUM(input_tokens),0) input_n, '
            'COALESCE(SUM(output_tokens),0) output_n,COALESCE(SUM(spent_estimated_usd),0) usd '
            'FROM ai_attempt WHERE created_at LIKE ? GROUP BY outcome',(day+'%',)).fetchall()
        logged=c.execute('SELECT COUNT(*) FROM call_log WHERE provider=? AND called_at LIKE ?',('openai',day+'%')).fetchone()[0]
        reviews=c.execute('SELECT COUNT(*) FROM ai_review_history_v34 WHERE status=? AND created_at LIKE ?',
                          ('SUCCESS',day+'%')).fetchone()[0]
        phases=c.execute('SELECT phase, COUNT(*) n FROM ai_collaboration WHERE created_at LIKE ? '
                         'GROUP BY phase',(day+'%',)).fetchall()
        changed=c.execute("SELECT COUNT(*) FROM ai_collaboration WHERE phase='REVIEW_CONSIDERED_BY_MASTER' "
            'AND created_at LIKE ? AND master_before IS NOT NULL AND master_after IS NOT NULL '
            'AND master_before<>master_after',(day+'%',)).fetchone()[0]
        fixtures=c.execute('SELECT COUNT(DISTINCT fixture_id) FROM ai_review_history_v34 WHERE status=? '
                           'AND created_at LIKE ?',('SUCCESS',day+'%')).fetchone()[0]
        checks=c.execute('SELECT status,COUNT(*) n FROM ai_recheck WHERE created_at LIKE ? '
                         'GROUP BY status',(day+'%',)).fetchall()
    by_outcome={r['outcome']:r['n'] for r in attempts}
    phase_counts={r['phase']:r['n'] for r in phases}
    check_counts={r['status']:r['n'] for r in checks}
    tokens_in=sum(r['input_n'] for r in attempts)
    tokens_out=sum(r['output_n'] for r in attempts)
    usd=sum(r['usd'] for r in attempts)
    metered=sum(r['n'] for r in attempts)
    return {'day_utc':day,'web_navigation_enabled':False,
            'all_requests_recorded':logged,
            'legacy_unmetered_requests':max(0,logged-metered),
            'attempts_by_outcome':by_outcome,'verified_reviews':reviews,
            'unique_fixtures_reviewed':fixtures,'master_phase_counts':phase_counts,
            'master_status_changed':changed,
            'checks_by_status':check_counts,
            'master_reconciliations':phase_counts.get('MASTER_RECONCILED_AFTER_CHECK',0),
            'tokens_accounted_input':tokens_in,'tokens_accounted_output':tokens_out,
            'local_cost_estimate_usd':round(usd,6),
            'genuine_improvement_proven':False,
            'limitation':'Para cuantificar aciertos atribuibles a OpenAI se necesitan decisiones pareadas congeladas antes del FT, incluidas las rechazadas.',
            'billing':'ESTIMACION_LOCAL_INCOMPLETA' if logged>metered else 'ESTIMACION_LOCAL_NO_FACTURA'}


def fixture_impact(store,fixture_id):
    fixture=store.fixture(fixture_id)
    if fixture is None:return {'fixture_id':fixture_id,'found':False,'reviews':[],'collaboration':[]}
    with store.lock,store.conn() as c:
        rows=c.execute('SELECT brain,status,entry_minute,entry_home,entry_away,line,selection,final_home,final_away '
                       'FROM candidate_result WHERE fixture_id=? ORDER BY id',(fixture_id,)).fetchall()
    outcomes=[dict(r) for r in rows]
    return {'fixture_id':fixture_id,'found':True,
            'fixture':{'home':((fixture.get('teams') or {}).get('home') or {}).get('name'),
                       'away':((fixture.get('teams') or {}).get('away') or {}).get('name'),
                       'league':(fixture.get('league') or {}).get('name')},
            'reviews':store.reviews_for_fixture(fixture_id,limit=25),
            'collaboration':store.collaborations(fixture_id=fixture_id,limit=100),
            'candidate_results':outcomes,
            'verification_requests':store.ai_recheck_history(fixture_id),
            'conclusion':'NO SE ATRIBUYEN ACIERTOS A OPENAI SIN PRUEBA CONTRAFACTUAL CON EL MISMO EXPEDIENTE.'}
