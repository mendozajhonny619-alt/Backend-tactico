"""Offline self-test for R5.4 OpenAI-Master integration."""
from elite_next.ai_contracts import validate_references
from elite_next.openai_review import current_review_for_digest, validate_review_references
from elite_next.brains import master


def self_test():
    document={'quality':{'state':'HIGH'},'reference_catalog':['quality.state']}
    answer={'status':'CONSISTENT','focus_brain':'GOLES','explanation':'Evidencia coherente.',
            'evidence_refs':['quality.state'],'contradictions':[],'check':'NONE','uncertainties':[]}
    checked=validate_review_references(answer,document)
    assert checked['valid'] is True and checked['reference_catalog_enforced'] is True
    bad={**answer,'evidence_refs':['quality.state','not.transmitted']}
    assert validate_review_references(bad,document)['valid'] is False
    from datetime import datetime,timezone
    stamp=datetime.now(timezone.utc).isoformat()
    rows=[{'status':'SUCCESS','at':stamp,'detail':{'snapshot_hash':'stale'}},
          {'status':'SUCCESS','at':stamp,'detail':{'snapshot_hash':'current'}}]
    def age(_):return 1
    assert current_review_for_digest(rows,'current',age) is rows[1]
    strong={'GOLES':{'state':'CANDIDATE','strength':'STRONG','probability':.7,
                     'model_validation':{'prospective_validated':False}}}
    decision=master({'eligible':True},{'state':'HIGH'},strong,'live',answer,
                    review_meta={'snapshot_current':True,'age_seconds':1,
                                 'reference_validation':checked})
    assert decision['official_status']=='NO_BET'
    assert decision['can_publish'] is False
    assert decision['candidate_review']['master_action']=='REVIEWED_NO_OVERRIDE'
    assert decision['candidate_review']['officially_authorized'] is False
    return True


if __name__=='__main__':
    print('R5.4 OPENAI-MASTER SELF TEST:', 'OK' if self_test() else 'FAILED')
