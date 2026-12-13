"""The new evaluation counts only new admissions; previous settlements are archived."""
from datetime import datetime, timezone
from elite_next.storage import Store, jd, utcnow
from elite_next.evaluation_v32 import start, read
from elite_next.audit_v32 import overview, audit_temporal, read_source
from elite_next.event_ledger import report


def add(store, key, fid, status, brain='FT'):
    with store.conn() as c:
        return c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json,status) VALUES(?,?,?,?,?,?,?,?)', (key,fid,brain,'NO_MORE_GOALS','REGULATION_90_PLUS',utcnow(),jd({'entry_minute':77}),status)).lastrowid


def test_clean_boundary_preserves_history_and_restarts(tmp_path):
    store=Store(tmp_path/'db.sqlite')
    add(store,'old-won',1,'WON')
    old_pending=add(store,'old-pending',2,'PENDING')
    cohort=start(store)
    assert cohort['previous_max_id']==old_pending
    with read_source(store.path) as c:
        assert read(c)==cohort
        current=overview(c,cohort=cohort,cohort_scope='current')
        for p in current['periods'].values():
            assert p['summary']['total']==0
            assert p['summary']['won']==p['summary']['lost']==p['summary']['pending']==0
            assert p['summary']['hit_rate'] is None
        assert audit_temporal(c,cohort=cohort,cohort_scope='current')['total_contracts']==0
        assert overview(c,cohort=cohort,cohort_scope='archive')['periods']['all']['summary']['total']==2
    with store.conn() as c:
        c.execute("UPDATE decision_event_v3 SET status='WON' WHERE id=?",(old_pending,))
    new_id=add(store,'new',3,'PENDING')
    assert new_id>old_pending
    assert start(Store(store.path))==cohort
    r=report(store,cohort=cohort,cohort_scope='current')
    assert r['matching_events']==1 and r['events'][0]['id']==new_id
    assert r['groups'][0]['status']=='PENDING'
    r=report(store,cohort=cohort,cohort_scope='archive')
    assert r['matching_events']==2 and all(x['status']=='WON' for x in r['events'])
    with store.conn() as c:
        c.execute("UPDATE decision_event_v3 SET status='LOST' WHERE id=?",(new_id,))
    with read_source(store.path) as c:
        current=overview(c,cohort=cohort,cohort_scope='current')['periods']['all']['summary']
        assert current['lost']==1 and current['won']==0 and current['pending']==0
        assert current['hit_rate']==0
        assert audit_temporal(c,cohort=cohort,cohort_scope='current')['total_contracts']==1
        assert overview(c)['periods']['all']['summary']['total']==3


def test_missing_cohort_fails_closed(tmp_path):
    import pytest
    store=Store(tmp_path/'db.sqlite')
    add(store,'old',1,'WON')
    with pytest.raises(ValueError):
        report(store,cohort_scope='current')
    with read_source(store.path) as c:
        with pytest.raises(ValueError):overview(c,cohort_scope='current')
