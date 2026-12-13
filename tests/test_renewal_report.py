"""Offline audit regression tests with synthetic, disposable SQLite only."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from elite_next.storage import Store, jd
from elite_next.learned_models import SCHEMA, FEATURE_VERSION, HORIZON, artifact_hash
from tools.export_audit_v3 import (export_audit, cohort_bounds, in_cohort,
    Redactor, artifact_summary, TABLES, consistent_snapshot)


def fixture(fid=1):
    return {'fixture':{'id':fid,'status':{'short':'FT','elapsed':90}},
        'league':{'id':128,'name':'Liga Profesional Argentina','country':'Argentina','season':2026,'round':'Regular Season - 20'},
        'teams':{'home':{'id':11,'name':'Local'},'away':{'id':22,'name':'Visitante'}},
        'goals':{'home':2,'away':1}}


def insert_event(store,key,when,*,event='NO_MORE_GOALS',status='LOST',fid=1):
    contract={'event_type':event,'horizon':HORIZON,'maximum_additional_goals':0 if event=='NO_MORE_GOALS' else 1,'line_policy_version':'V3'}
    entry={'fixture_id':fid,'entry_minute':78,'entry_score':{'home':1,'away':1},
        'line':2.5 if event=='NO_MORE_GOALS' else 3.5,'selection':'UNDER',
        'fixture':{'home':'Local','away':'Visitante','league':'Liga Profesional Argentina'},
        'competition_context':{'league_id':128,'season':2026},'mode':'live',
        'event_contract':contract,'model_version':'REFERENCE_UNTRAINED','probability':.72,
        'model_validation':{'status':'BASELINE_UNTRAINED','prospective_validated':False}}
    outcome={'status':status,'source':'API_FOOTBALL_FINAL','verified_at':'2026-11-25T06:00:00+00:00',
        'horizon':HORIZON,'final_score':{'home':2,'away':1}} if status in ('WON','LOST') else None
    with store.conn() as c:
        c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json,status,outcome_json,settled_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
            (key,fid,'FT',event,HORIZON,when,jd(entry),status,jd(outcome) if outcome else None,
             '2026-11-25T06:00:00+00:00' if outcome else None))


class CohortAndRedaction(unittest.TestCase):
    def test_bolivia_boundary_is_entry_time_with_inclusive_final_day(self):
        c=cohort_bounds('2026-11-21','2026-11-21')
        self.assertEqual(c['utc_start_inclusive'],'2026-11-21T04:00:00+00:00')
        self.assertEqual(c['utc_end_exclusive'],'2026-11-22T04:00:00+00:00')
        self.assertFalse(in_cohort('2026-11-21T03:59:59+00:00',c))
        self.assertTrue(in_cohort('2026-11-21T04:00:00+00:00',c))
        self.assertTrue(in_cohort('2026-11-22T03:59:59+00:00',c))
        self.assertFalse(in_cohort('2026-11-22T04:00:00+00:00',c))
        self.assertFalse(in_cohort('2026-11-21T12:00:00',c))
        with self.assertRaises(ValueError):cohort_bounds('2026-11-22','2026-11-21')

    def test_recursive_secrets_redacted_but_token_usage_and_event_identity_preserved(self):
        clean=Redactor().value({'api_key':'KEY_VALUE','nested':[{'token':'TOKEN_VALUE','authorization':'Bearer BEARER_VALUE','password':'PASS_VALUE'}],
            'url':'https://user:pass@example.test/data?season=2026&api_key=QUERY_VALUE&token=QUERY_TOKEN',
            'input_tokens':123,'output_tokens':21,'event_key':'frozen-event-hash','scope_key':'128:2026',
            'analysis':'La presión aumentó y el token conceptual de este texto no es una credencial.'})
        text=json.dumps(clean)
        for secret in ('KEY_VALUE','TOKEN_VALUE','BEARER_VALUE','PASS_VALUE','QUERY_VALUE','QUERY_TOKEN','user:pass'):
            self.assertNotIn(secret,text)
        self.assertEqual(clean['input_tokens'],123)
        self.assertEqual(clean['output_tokens'],21)
        self.assertEqual(clean['event_key'],'frozen-event-hash')
        self.assertIn('season=2026',clean['url'])
        self.assertIn('presión aumentó',clean['analysis'])

    def test_exact_dossier_string_and_hash_remain_checkable_when_safe(self):
        blob='{ "analysis": "Investigar remates; córners no confirmados", "probability": 0.6 }'
        raw={'payload_json':blob,'content_hash':hashlib.sha256(blob.encode()).hexdigest()}
        clean=Redactor().row(raw)
        self.assertEqual(clean['payload_json'],blob)
        self.assertNotIn('_audit_export',clean)
        self.assertEqual(hashlib.sha256(clean['payload_json'].encode()).hexdigest(),clean['content_hash'])

    def test_redacted_dossier_marks_original_hash(self):
        row=Redactor().row({'payload_json':'{"api_key":"DO_NOT_EXPORT","analysis":"Verificar presión"}','content_hash':'original'})
        self.assertNotIn('DO_NOT_EXPORT',row['payload_json'])
        self.assertIn('Verificar presión',row['payload_json'])
        self.assertTrue(row['_audit_export']['stored_hashes_refer_to_original_content'])

    def test_nested_json_envelope_and_session_token_are_redacted(self):
        value={'body':'{"api_key":"NESTED_KEY","analysis":"Conservar texto táctico"}',
               'session_token':'SESSION_VALUE','url':'https://example.test?auth=URL_AUTH'}
        clean=Redactor().value(value)
        text=json.dumps(clean)
        for secret in ('NESTED_KEY','SESSION_VALUE','URL_AUTH'):
            self.assertNotIn(secret,text)
        self.assertIn('Conservar texto táctico',clean['body'])

    def test_valid_artifact_without_calibrator_does_not_claim_fitted(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'model.json'
            artifact={'schema':SCHEMA,'feature_version':FEATURE_VERSION,'horizon':HORIZON,
                'model_version':'TEST','created_at':'2026-01-01T00:00:00+00:00',
                'artifact_available_after':'2026-01-02T00:00:00+00:00',
                'training_scope':['128:2026'],'minute_range':[60,80],'phases':['2H'],
                'heads':{'goals':{'base':{'status':'INSUFFICIENT_SAMPLE'}}}}
            artifact['artifact_id']=artifact_hash(artifact);path.write_text(json.dumps(artifact))
            result=artifact_summary(path)
            self.assertTrue(result['artifact_valid'])
            self.assertFalse(result['calibration_fitted'])
            self.assertEqual(result['status'],'VALID_WITHOUT_FITTED_HEADS')
            path.write_text('not json')
            self.assertEqual(artifact_summary(path)['status'],'UNREADABLE_OR_MALFORMED_JSON')


class OfflineExportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.base=Path(self.temp.name)
        self.db=self.base/'next_live.sqlite';self.store=Store(self.db)
        self.store.save_fixture(fixture())
    def tearDown(self):self.temp.cleanup()
    def export(self,**kwargs):
        return export_audit(self.db,self.base/'reports',model_artifact=self.base/'absent.json',**kwargs)
    def report(self,result):return json.loads(Path(result['report']).read_text())

    def test_one_cohort_keeps_distinct_ft_contracts_and_independent_fixture_count(self):
        insert_event(self.store,'outside-a','2026-11-21T03:59:59+00:00')
        insert_event(self.store,'inside-a','2026-11-21T04:00:00+00:00')
        insert_event(self.store,'inside-b','2026-11-22T03:59:59+00:00',event='UNDER_LINE',status='WON')
        insert_event(self.store,'outside-b','2026-11-22T04:00:00+00:00')
        result=self.export(date_from='2026-11-21',date_to='2026-11-21')
        report=self.report(result);samples=report['event_samples_v3']
        self.assertEqual(samples['cohort_events'],2)
        self.assertEqual(samples['independent_fixtures'],1)
        self.assertEqual(samples['verified_closed_independent_fixtures'],1)
        self.assertEqual(len(samples['groups']),2)
        self.assertEqual({g['event_type'] for g in samples['groups']},{'NO_MORE_GOALS','UNDER_LINE'})
        self.assertTrue(all(g['league_id']==128 and g['season']==2026 for g in samples['groups']))
        self.assertIsNone(samples['overall_hit_rate'])
        folder=Path(result['report_directory'])
        self.assertEqual(len((folder/'tables/decision_event_v3.jsonl').read_text().splitlines()),4)
        self.assertEqual(len((folder/'cohort/decision_event_v3.jsonl').read_text().splitlines()),2)
        self.assertEqual(report['coverage']['status'],'DERIVED_FROM_CONSISTENT_SNAPSHOT')
        self.assertEqual(report['coverage']['competitions'][0]['league_id'],128)

    def test_source_schema_and_data_are_unchanged_and_existing_output_not_overwritten(self):
        with self.store.conn() as c:
            before_schema=c.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
            before_rows=c.execute('SELECT * FROM fixture').fetchall()
        marker=self.base/'reports/keep.txt';marker.parent.mkdir();marker.write_text('preserve')
        first=self.export();second=self.export()
        self.assertNotEqual(first['report_directory'],second['report_directory'])
        self.assertEqual(marker.read_text(),'preserve')
        with self.store.conn() as c:
            self.assertEqual([tuple(r) for r in before_schema],[tuple(r) for r in c.execute("SELECT sql FROM sqlite_master ORDER BY name")])
            self.assertEqual([tuple(r) for r in before_rows],[tuple(r) for r in c.execute('SELECT * FROM fixture')])
        self.assertFalse(self.report(first)['snapshot']['source_migrations_applied'])

    def test_wal_is_included_in_consistent_snapshot_without_checkpointing_source(self):
        source=self.base/'wal.sqlite'
        connection=sqlite3.connect(source)
        try:
            connection.execute('PRAGMA journal_mode=WAL');connection.execute('PRAGMA wal_autocheckpoint=0')
            connection.execute('CREATE TABLE fixture(id INTEGER PRIMARY KEY,raw_json TEXT,updated_at TEXT)')
            connection.commit();connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            connection.execute('INSERT INTO fixture VALUES(1,?,?)',(jd(fixture()),'2026-11-21T04:00:00+00:00'));connection.commit()
            before=hashlib.sha256(source.read_bytes()).hexdigest()
            target=self.base/'snapshot.sqlite';meta=consistent_snapshot(source,target)
            self.assertEqual(meta['table_counts']['fixture'],1)
            with sqlite3.connect(target) as copied:self.assertEqual(copied.execute('SELECT COUNT(*) FROM fixture').fetchone()[0],1)
            self.assertEqual(before,hashlib.sha256(source.read_bytes()).hexdigest())
        finally:connection.close()

    def test_zip_contains_only_redacted_new_report_and_safe_exact_dossiers(self):
        blob=jd({'analysis':'Revisar la presión real sin inferir ausencia de tiros.'})
        self.store.save_ai_dossier(1,1,'d',blob,'V3')
        self.store.record_observation('fixtures/statistics',{'nested':{'api_key':'PRIVATE_KEY_TEST'},'url':'https://example.test?token=PRIVATE_URL_TEST&fixture=1'})
        (self.base/'.env').write_text('NEVER_EXPORT_ENV=TOP_SECRET_ENV')
        with self.store.conn() as c:c.execute('CREATE TABLE private_credentials(secret TEXT)');c.execute('INSERT INTO private_credentials VALUES(?)',('PRIVATE_UNKNOWN_TABLE',))
        with patch('elite_next.config.read_local_env',side_effect=AssertionError('No env reads allowed')):
            result=self.export(make_zip=True)
        with zipfile.ZipFile(result['zip_file']) as archive:
            names=archive.namelist();data='\n'.join(archive.read(name).decode() for name in names)
        for secret in ('PRIVATE_KEY_TEST','PRIVATE_URL_TEST','TOP_SECRET_ENV','PRIVATE_UNKNOWN_TABLE'):
            self.assertNotIn(secret,data)
        self.assertFalse(any(name.endswith('.sqlite') or '/.env' in name or '/.venv/' in name for name in names))
        folder=Path(result['report_directory'])
        dossier=json.loads((folder/'tables/ai_dossier_v3.jsonl').read_text().strip())
        self.assertEqual(dossier['payload_json'],blob)
        self.assertEqual(dossier['content_hash'],hashlib.sha256(blob.encode()).hexdigest())
        self.assertEqual(len(self.report(result)['tables']),len(TABLES))

    def test_missing_tables_are_unknown_not_recorded_zero_and_origin_is_not_migrated(self):
        old=self.base/'old.sqlite'
        with sqlite3.connect(old) as c:
            c.execute('CREATE TABLE fixture(id INTEGER PRIMARY KEY,raw_json TEXT,updated_at TEXT)')
            c.execute('INSERT INTO fixture VALUES(1,?,?)',(jd(fixture()),'2026-11-21T04:00:00+00:00'))
        result=export_audit(old,self.base/'reports',model_artifact=self.base/'absent.json')
        report=self.report(result)
        row=next(x for x in report['tables'] if x['table']=='decision_event_v3')
        self.assertEqual(row['source_state'],'NOT_PRESENT_IN_SOURCE')
        self.assertIsNone(row['source_snapshot_rows'])
        self.assertFalse(report['event_samples_v3']['source_present'])
        self.assertTrue(report['operational']['zero_conflicts_does_not_prove_current_health'])
        with sqlite3.connect(old) as c:self.assertEqual({r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")},{'fixture'})

    def test_coverage_recovers_season_proofs_from_the_same_snapshot(self):
        for fid,year in ((2,2025),(3,2026)):
            f=fixture(fid);f['league']={'id':99992,'name':'Stars League','country':'Qatar','season':year}
            self.store.save_fixture(f)
            payload=[{'league':{'id':99992,'name':'Stars League','type':'League'},
                      'country':{'name':'Qatar'},'seasons':[{'year':year,'coverage':{'fixtures':{'statistics_fixtures':True}}}]}]
            self.store.record_observation('leagues',payload,received_at='2026-11-21T05:00:00+00:00')
        report=self.report(self.export())
        scopes=[x for x in report['coverage']['competitions'] if x['league_id']==99992]
        self.assertEqual({x['season'] for x in scopes},{2025,2026})
        self.assertTrue(all(x['eligible_fixtures']==1 for x in scopes))
        self.assertTrue(all(x['declared_provider_coverage']['fixtures']['statistics_fixtures'] for x in scopes))
        self.assertFalse(report['coverage']['runtime_json_cache_loaded'])

    def test_invalid_date_or_missing_database_does_not_create_report(self):
        with self.assertRaises(ValueError):self.export(date_from='21-11-2026')
        self.assertFalse((self.base/'reports').exists())
        with self.assertRaises(FileNotFoundError):export_audit(self.base/'missing.sqlite',self.base/'reports')
        self.assertFalse((self.base/'missing.sqlite').exists())


if __name__=='__main__':unittest.main()
