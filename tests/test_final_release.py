from argparse import Namespace
from contextlib import closing
import json
from math import exp
from pathlib import Path
import shutil
import sqlite3

import pytest

from elite_next.models import corners_forecast
from elite_next.storage import Store
from elite_next.temporal_v32 import tactical_ft_projection
from elite_next.timing_shadow import estimate_horizons
from tools import manage
from tools.release_integrity import build, verify

ROOT=Path(__file__).resolve().parents[1]


def test_known_openai_cost_releases_reservation_and_unknown_stays_counted(tmp_path):
    store=Store(tmp_path/'live.sqlite')
    call,_=store.claim_ai_attempt(1,'one','gpt-4.1-mini',.06,6,.10)
    assert call is not None
    assert store.claim_ai_attempt(2,'two','gpt-4.1-mini',.06,6,.10)[1]=='LOCAL_USD_BUDGET'
    store.finish_ai_attempt(call,'SUCCESS',input_tokens=1000,output_tokens=100,estimated_usd=.02)
    second,_=store.claim_ai_attempt(2,'two','gpt-4.1-mini',.06,6,.10)
    assert second is not None
    store.finish_ai_attempt(second,'ERROR',error_code='TIMEOUT')
    budget=store.ai_budget_status()
    assert budget['local_reserved_usd']==0 and budget['unknown_attempt_bound_usd']==.06
    assert budget['local_estimated_usd']==.08
    assert store.claim_ai_attempt(3,'three','gpt-4.1-mini',.03,6,.10)[1]=='LOCAL_USD_BUDGET'


def test_corner_short_window_uses_verified_field_and_measured_two_count_tail():
    observed={'home':{'corners':5},'away':{'corners':2}}
    window={'verified':True,'exposure_minutes':5,
            'verified_fields':{'corners':True},'deltas':{'home':{'corners':1},'away':{'corners':1}}}
    disputed={**window,'verified_fields':{'corners':False}}
    fc=corners_forecast(70,observed,{'5':window,'10':disputed})
    assert fc['recent_corners_window_minutes']==5
    assert fc['recent_corners_team_rates']=={'home':.2,'away':.2}
    assert not corners_forecast(70,observed,{'5':disputed})['verified_recent_corners_used']
    p=fc['market_lines']['8.5']['p_over']
    report=estimate_horizons('CORNERS',{'forecast':fc,'probability':p,'event_contract':{'additional_events_required':2}},70)
    mu=fc['remaining_distribution'][0]['mu']*.25
    assert report['method']=='POISSON_CORNER_COUNT_WINDOW'
    assert report['probability_next_5']==pytest.approx(1-exp(-mu)*(1+mu),abs=1e-6)
    assert report['probability_next_5']<report['probability_next_10']<report['probability_next_15']<p


def test_tactical_projection_requires_two_measured_teams_and_keeps_reference():
    reference={'p_no_more_goals':exp(-1),'remaining_distribution':[{'weight':1.0,'home':.6,'away':.4}]}
    context={'state':'BILATERAL_CHANCE_ACTIVITY','events_current':True,'teams':{
        'home':{'adjacent_5_rate_change':{'shots_on':.1,'shots_inside':.2}},
        'away':{'adjacent_5_rate_change':{'shots_on':0.,'shots_inside':0.}},
    }}
    comparison=tactical_ft_projection(reference,context)
    assert comparison['mode']=='SHADOW' and comparison['calibrated'] is False
    assert 0<comparison['p_stays']<reference['p_no_more_goals']<comparison['p_at_most_one_more_goal']<=1
    context['teams']['away']['adjacent_5_rate_change']['shots_on']=None
    assert tactical_ft_projection(reference,context)['p_stays'] is None


def test_import_committed_wal_without_touching_original(tmp_path):
    source=tmp_path/'original'
    root=tmp_path/'release'
    data=source/'data'
    data.mkdir(parents=True)
    root.mkdir()
    (source/'.env').write_text('JE_MODE=live\nJE_API_FOOTBALL_KEY=private-test-value\n')
    writer=sqlite3.connect(data/'next_live.sqlite')
    try:
        writer.execute('PRAGMA journal_mode=WAL')
        writer.execute('CREATE TABLE fixture_sample (id INTEGER PRIMARY KEY)')
        writer.execute('INSERT INTO fixture_sample VALUES (1570053)')
        writer.commit()
        original=(data/'next_live.sqlite').read_bytes()
        assert manage.import_state(source,root)==1
        with closing(sqlite3.connect(root/'data'/'next_live.sqlite')) as clone:
            assert clone.execute('SELECT id FROM fixture_sample').fetchone()==(1570053,)
        assert (data/'next_live.sqlite').read_bytes()==original
        assert (root/'.env').read_text().endswith('JE_DATA_DIR=data\n')
        assert (source/'.env').read_text()=='JE_MODE=live\nJE_API_FOOTBALL_KEY=private-test-value\n'
        with pytest.raises(ValueError,match='ya tiene'):
            manage.import_state(source,root)
    finally:
        writer.close()


def test_full_update_and_rollback_preserve_untracked_user_state(tmp_path, monkeypatch):
    active=tmp_path/'active'
    newer=tmp_path/'newer'
    def copy_release(destination):
        shutil.copytree(ROOT,destination,ignore=shutil.ignore_patterns(
            '.git','.env','.venv','.runtime','.pytest_cache','data','reports','backups','__pycache__'))
    copy_release(active)
    copy_release(newer)
    baseline=build(active,tmp_path/'baseline.zip')
    (active/'.env').write_text('JE_MODE=demo\n')
    (active/'data').mkdir()
    monkeypatch.setenv('JE_DATA_DIR',str(active/'data'))
    with closing(sqlite3.connect(active/'data'/'next_demo.sqlite')) as db:
        db.execute('CREATE TABLE kept (x)')
        db.execute('INSERT INTO kept VALUES (42)')
        db.commit()
    data_before=(active/'data'/'next_demo.sqlite').read_bytes()
    version_file=newer/'VERSION.json'
    old_version=json.loads(version_file.read_text())
    parts,_,suffix=old_version['version'].partition('-')
    major,minor,patch=map(int,parts.split('.'))
    updated_version=f'{major}.{minor}.{patch+1}-{suffix}'
    version_file.write_text(json.dumps({**old_version,'version':updated_version}))
    (newer/'elite_next/version.py').write_text(f"VERSION = {updated_version!r}\n")
    archive=tmp_path/'next.zip'
    build(newer,archive)
    replace=manage.replace_bytes
    failed=False
    def interrupt_once(path,data):
        nonlocal failed
        if path.name=='version.py' and not failed:
            failed=True
            raise OSError('test interrupt')
        return replace(path,data)
    with monkeypatch.context() as interrupt:
        interrupt.setattr(manage,'replace_bytes',interrupt_once)
        with pytest.raises(OSError,match='test interrupt'):
            manage.update(active,archive)
    assert verify(active)==baseline
    assert not (active/'.runtime/pending-update.json').exists()
    manage.update(active,archive)
    assert verify(active)['version']==updated_version
    assert (active/'.env').read_text()=='JE_MODE=demo\n'
    assert (active/'data'/'next_demo.sqlite').read_bytes()==data_before
    assert list((active/'backups'/'software').glob('*/sqlite/next_demo.sqlite'))
