"""Regressions for concurrent evidence, companion markets and persisted authority."""

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import sqlite3
from unittest.mock import patch

import httpx
import pytest

from elite_next.config import Settings
from elite_next.demo import seed
from elite_next.engine import EliteEngine, signed_age
from elite_next.event_ledger import report, settle_events
from elite_next.market_assessment import corner_market_hypothesis
from elite_next.markets import PROVIDER, REGULATION
from elite_next.openai_review import current_review_for_digest
from elite_next.results import freeze
from elite_next.storage import Store, jd, observation_payload_text, utcnow
from elite_next.temporal_runtime_v32 import cycle, init
from elite_next.temporal_v32 import ft_admission_review
from elite_next.version import VERSION
from tools.audit_evidence import trace_fixture
from tools.diagnostic_core_r5 import decode_decision
from tools.manage import import_state, research_databases
from elite_next.recovery_runtime_v31 import folder_for


CASE=1652895


def observed(minute=81,home=2):
    return {'fixture':{'id':CASE,'status':{'short':'2H','elapsed':minute}},
            'goals':{'home':home,'away':0},'teams':{'home':{'id':101},'away':{'id':102}}}


def evidence(origin, comparison=None):
    fix=origin['fixture']
    goals=origin['goals']
    return {'fixture_id':fix['id'],'coverage':{'eligible':True},'quality':{'state':'HIGH'},
            'fixture':{'minute':fix['status']['elapsed'],'period':'2H','score':goals},
            'candidate_lifecycle':{'freezing_authorized':True},'openai':{},
            'master':{'official_status':'SHADOW','candidate_review':{},'reason_codes':[]},
            'brains':{'FT':{'state':'CANDIDATE','strength':'STRONG','probability':.71218,
                           'line':sum(goals.values())+.5,'observed_evidence':{'context_shadow':comparison or {}},
                           'event_contract':{'event_type':'NO_MORE_GOALS'}}},
            'fixture_state_sha256':hashlib.sha256(jd(origin).encode()).hexdigest()}


def test_nacional_potosi_rechecks_measured_acceleration_without_using_final_score(tmp_path):
    store=Store(tmp_path/'events.sqlite')
    engine=EliteEngine(Settings(mode='live'),store)
    current=observed()
    comparison={'recommendation':'REASSESS_FT','teams':{'home':{
        'recent_chance_proxies':['shots_inside','xg'],'adjacent_5_rate_change':{'shots_inside':.5},
        'score_state':'LEADING','rhythm':'MIXED'}}}
    comparison['admission_review']=ft_admission_review(comparison)
    guarded=evidence(current,comparison)
    assert not engine._ready_for_candidate_freeze(current,guarded)
    assert guarded['master']['shadow_admission']['by_brain']['FT']['reasons']==[
        'FT_RECHECK_HOME_CORROBORATED_CHANCE_CHANGE']
    assert guarded['brains']['FT']['probability']==.71218
    comparison['teams']['home']['recent_chance_proxies']=['shots_inside']
    comparison['admission_review']=ft_admission_review(comparison)
    assert engine._ready_for_candidate_freeze(current,evidence(current,comparison))
    asyncio.run(engine.stop())


def test_lineup_network_hold_and_restart_never_roll_back_score(tmp_path):
    asyncio.run(lineup_network_hold(tmp_path))


async def lineup_network_hold(tmp_path):
    store=Store(tmp_path/'state.sqlite')
    engine=EliteEngine(Settings(mode='live'),store)
    start,_=store.provider_fixture(observed(),{'call_id':1,'received_at':utcnow()})
    assert store.queue_ai_recheck(CASE,'playback','CHECK_LINEUPS',
           {'origin_minute':81,'origin_score':start['goals'],'origin_period':'2H'})
    engine._is_eligible=lambda f: True
    engine.analyze_fixture=evidence
    engine._restore_pending_rechecks()
    entered=asyncio.Event()
    release=asyncio.Event()

    async def network(*args,**kwargs):
        entered.set()
        await release.wait()
        return [{'team':{'id':101},'formation':'4-3-3'}]

    with patch.object(engine.provider,'get',side_effect=network) as request:
        task=asyncio.create_task(engine.process_rechecks())
        await asyncio.wait_for(entered.wait(),2)
        assert store.has_pending_ai_recheck(CASE)
        assert not engine._ready_for_candidate_freeze(start,evidence(start))
        await engine.process_rechecks()
        assert request.await_count==1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert store.has_pending_ai_recheck(CASE)
    await engine.stop()

    restarted=EliteEngine(Settings(mode='live'),Store(store.path))
    restarted._is_eligible=lambda f: True
    restarted.analyze_fixture=evidence
    restarted._restore_pending_rechecks()
    entered.clear()
    with patch.object(restarted.provider,'get',side_effect=network):
        task=asyncio.create_task(restarted.process_rechecks())
        await asyncio.wait_for(entered.wait(),2)
        updated,_=store.provider_fixture(observed(82,3),{'call_id':3,'received_at':utcnow()})
        assert updated['goals']['home']==3
        release.set()
        await asyncio.wait_for(task,2)
    assert not store.has_pending_ai_recheck(CASE)
    assert store.fixture(CASE)['fixture']['status']['elapsed']==82
    assert store.fixture(CASE)['goals']=={'home':3,'away':0}
    assert store.fixture(CASE)['_next_research']['lineups']['home']['formation']=='4-3-3'
    assert store.ai_recheck_history(CASE)[0]['status']=='STALE'
    denied,reason=store.provider_fixture(observed(81,2),{'call_id':2,'received_at':utcnow()})
    assert denied is None and reason=='OLDER_CLOCK_REQUEST'
    revised,_=store.provider_fixture(observed(83,2),{'call_id':4,'received_at':utcnow()})
    assert revised['_next_score_conflict_at']
    assert not restarted._ready_for_candidate_freeze(revised,evidence(revised))
    await restarted.stop()


def test_offline_master_consumes_authentic_review_and_records_exact_ids(tmp_path):
    asyncio.run(master_uses_review(tmp_path))


async def master_uses_review(tmp_path):
    store=Store(tmp_path/'engine.sqlite')
    store.enforce_master_shadow=True
    engine=EliteEngine(Settings(mode='live',api_key='TEST',openai_key='TEST',openai_enabled=True),store)
    engine.reviewer.next32_protocol=True
    seed(store)
    fid=900001
    initial=engine.analyze_fixture(store.fixture(fid))
    assert not freeze(store,initial,'GOLES')
    dossier,digest=engine.reviewer.dossier(fid,initial)
    assert digest and dossier
    answer={'status':'CONSISTENT','focus_brain':'GOLES','check':'NONE',
            'explanation':'Respuesta local con evidencia válida.',
            'evidence_refs':['fixture.score','brains.GOLES.probability'],
            'contradictions':[],'uncertainties':[]}
    body={'status':'completed','model':'gpt-4.1-mini','usage':{'input_tokens':100,'output_tokens':30},
          'output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(answer)}]}]}
    sender=httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request:httpx.Response(200,json=body,request=request)))
    with patch('elite_next.openai_review.httpx.AsyncClient',return_value=sender):
        proof=await engine.reviewer.review(fid,initial)
    assert proof['status']=='SUCCESS'
    call=proof['dossier_call_id']
    resolved=engine.analyze_fixture(store.fixture(fid))
    assert resolved['openai']['review_state']=='CURRENT'
    assert engine._freeze_strong(fid,resolved)
    market=report(store,cohort_scope='current',engine_version=VERSION)
    event=next(row for row in market['events'] if row['brain']=='GOLES')
    assert event['entry']['decision_trace']['review_applied']
    assert event['entry']['decision_trace']['review_dossier_call_id']==call
    with store.conn() as connection:
        ledger=[dict(row)|{'engine_version':VERSION} for row in connection.execute('SELECT * FROM decision_event_v3')]
        summary,_=trace_fixture(connection,ledger,ledger,fid,decode_decision)
    assert next(c for c in summary['contracts'] if c['brain']=='GOLES')['openai_application_proven']
    assert report(store,cohort_scope='current',engine_version='3.3.0-FINAL-SHADOW')['matching_events']==0
    future=(datetime.now(timezone.utc)+timedelta(seconds=20)).isoformat()
    assert current_review_for_digest([{'status':'SUCCESS','at':future,'detail':proof}],digest,signed_age) is None
    changed=deepcopy(initial)
    changed['market_assessment']['GOLES']['market']={'odds':2.1,'selection':'OVER','line':2.5}
    assert engine.reviewer.dossier(fid,changed)[1]!=digest
    await engine.stop()


def test_exact_market_and_lossless_archive(tmp_path):
    store=Store(tmp_path/'market.sqlite')
    stamp=utcnow()
    raw=[{'fixture':{'id':n},'odds':[{'description':'Over/Under Corners','line':10.5}]*14} for n in range(100)]
    first=store.record_observation('odds/live',raw)
    store.record_observation('odds/live',raw)
    with store.conn() as c:
        assert c.execute('SELECT COUNT(*) FROM observation_payload_archive_v34').fetchone()[0]==1
        row=c.execute('SELECT * FROM observation_v3 WHERE id=?',(first,)).fetchone()
        assert json.loads(observation_payload_text(c,row))==raw
    match={'fixture_id':CASE,'desk':'CORNERS','market_name':'Total Corners',
           'selection':'OVER','line':10.5,'odds':1.9,'provider':PROVIDER,'horizon':REGULATION,
           'source_updated_at':stamp,'source_timestamp_verified':True,'observation_id':first}
    desk={'state':'CANDIDATE','line':9.5,'forecast':{'current':8,
          'market_lines':{'10.5':{'p_over':.58,'future_corners_required':3}}}}
    shadow=corner_market_hypothesis(desk,[dict(match,fixture_id=1),dict(match,horizon='2H')],CASE)
    assert shadow['offers']==[]
    shadow=corner_market_hypothesis(desk,[match],CASE)
    assert shadow['preferred_market_line']==10.5
    assert shadow['offers'][0]['additional_required']==3


def test_corner_admission_wait_is_bounded_and_specific(tmp_path):
    store=Store(tmp_path/'ledger.sqlite')
    engine=EliteEngine(Settings(mode='live',api_key='TEST'),store)
    fixture=observed()
    analysis=evidence(fixture)
    analysis['brains']['CORNERS']={'state':'CANDIDATE','strength':'STRONG','line':9.5}
    assert engine._ready_for_candidate_freeze(fixture,analysis)
    verdict=analysis['master']['shadow_admission']['by_brain']
    assert verdict['FT']['allowed'] and not verdict['CORNERS']['allowed']
    fixture['_next_odds_at']=utcnow()
    assert engine._ready_for_candidate_freeze(fixture,analysis)
    assert analysis['master']['shadow_admission']['by_brain']['CORNERS']['allowed']
    del fixture['_next_odds_at']
    line,start=engine._corner_market_wait[CASE]
    engine._corner_market_wait[CASE]=(line,start-25)
    assert engine._ready_for_candidate_freeze(fixture,analysis)
    assert analysis['master']['shadow_admission']['by_brain']['CORNERS']['allowed']
    asyncio.run(engine.stop())


def test_temporal_observer_seals_corner_market_before_certified_close(tmp_path):
    store=Store(tmp_path/'state.sqlite')
    seed(store)
    engine=EliteEngine(Settings(),store)
    side=tmp_path/'temporal_v32.sqlite'
    init(store.path,side)
    candidate=engine.analyze_fixture(store.fixture(900003))
    assert candidate['brains']['CORNERS']['state']=='CANDIDATE'
    assert freeze(store,candidate,'CORNERS')
    capture=cycle(store.path,side)
    assert capture['captured_eligible']['CORNERS']==1
    certified={'fixture':{'id':900003,'status':{'short':'FT'}},'goals':{'home':3,'away':0}}
    assert settle_events(store,certified,final_corners=24,source='API_FOOTBALL_FINAL_POST_FT_STATS')==1
    final=cycle(store.path,side)
    assert final['corners']['certified_contracts']==1
    asyncio.run(engine.stop())


def test_new_folder_import_preserves_previous_lab_binding(tmp_path):
    original=tmp_path/'original'; original.mkdir()
    target=tmp_path/'new'; target.mkdir()
    (original/'.env').write_text('JE_MODE=demo\nJE_RESEARCH_DIR=investigacion\n')
    db=Store(original/'data'/'next_demo.sqlite')
    exact=folder_for(db.path,research_dir=original/'investigacion')
    unbound=exact/'3.3.0-FINAL-SHADOW'/'sample_1b.sqlite'
    unbound.parent.mkdir(parents=True)
    connection=sqlite3.connect(unbound)
    connection.execute('CREATE TABLE seals (code)')
    connection.execute("INSERT INTO seals VALUES ('last-existing-seal')")
    connection.commit()
    connection.close()
    assert len(list(research_databases(db.path.parent,original/'investigacion')))==1
    assert import_state(original,target)==1
    preserved=target/'data'/'research-history'/exact.name/unbound.relative_to(exact)
    connection=sqlite3.connect(preserved)
    assert connection.execute('SELECT code FROM seals').fetchone()[0]=='last-existing-seal'
    connection.close()
