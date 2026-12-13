"""NEXT3 mathematical contracts and honest offline fitting; no network."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import copy,json,tempfile,unittest
from elite_next.models import goal_forecast,corners_forecast
from elite_next.brains import evaluate,_choose_goal_line,_choose_corner_line
from elite_next.learned_models import (train,validate_rows,chronological_split,validate_artifact,
    save_artifact,load_artifact,predict,features_for,artifact_hash)
from elite_next.calibration_lab import report
from elite_next.storage import Store


def dataset(n=12):
    rows=[]
    for i in range(n):
        kick=datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(days=i)
        for minute in (60,80):
            observed=kick+timedelta(minutes=minute+15)
            rows.append({'fixture_id':i+1,'league_id':39,'season':2026,
                'home_team_id':11+i%3,'away_team_id':22+i%3,
                'kickoff':kick.isoformat(),'observed_at':observed.isoformat(),
                'features_available_at':observed.isoformat(),
                'label_available_at':(kick+timedelta(hours=3)).isoformat(),
                'minute':minute,'phase':'2H','horizon':'REGULATION_90_PLUS','quality_verified':True,
                'score':{'home':1,'away':1},'xg_verified':True,
                'features':{'shots_total_home':10+i,'shots_total_away':8,'shots_on_home':3+i%3,
                    'shots_on_away':2,'red_home':0,'red_away':0,'corners_home':3+i%4,
                    'corners_away':3,'xg_home':.8+i/10,'xg_away':.8},
                'targets':{'home_goals_remaining':int(i%3==0)+(1 if minute==60 else 0),
                    'away_goals_remaining':int(i%2==0),'corners_remaining':2+i%4 if minute==60 else 1+i%3}})
    return rows


def fixture(minute=75,phase='2H'):
    return {'fixture':{'id':100,'date':'2026-02-01T12:00:00+00:00',
                       'status':{'elapsed':minute,'short':phase}},
            'league':{'id':39,'season':2026},'teams':{'home':{'id':11},'away':{'id':22}},
            'goals':{'home':1,'away':2},'_next_seen_at':'2026-02-01T13:30:00+00:00',
            '_latest_stats':{'home':{'shots_total':7,'shots_on':1,'corners':3,'red':0},
                             'away':{'shots_total':5,'shots_on':1,'corners':4,'red':0}}}


def calm_windows():
    out={}
    for label,base in (('5',2),('10',1)):
        out[label]={'verified':True,'start_snapshot_id':base,'end_snapshot_id':3,
            'exposure_minutes':int(label),'verified_fields':{'shots_total':True,'shots_on':True,'corners':True},
            'calm_certification':'SUPPORTED_BY_CHANGED_PAYLOAD','payload_change_count':3,
            'deltas':{'home':{'shots_total':0,'shots_on':0,'corners':0},
                      'away':{'shots_total':0,'shots_on':0,'corners':0}}}
    return out


class EventContracts(unittest.TestCase):
    def test_orlando_under_is_not_no_more_goals(self):
        f=fixture();g=goal_forecast(75,f['goals'],f['_latest_stats'],context={'fixture':f})
        self.assertGreater(g['market_lines']['4.5']['under'],g['p_no_more_goals'])
        desks=evaluate(f,{'goals_usable':True,'corners_usable':True,'state':'HIGH'},calm_windows())
        ft=desks['FT']
        self.assertEqual(ft['event_type'],'NO_MORE_GOALS')
        self.assertEqual(ft['line'],3.5)
        self.assertEqual(ft['probability'],g['p_no_more_goals'])
        self.assertEqual(ft['secondary_under']['line'],4.5)
        self.assertTrue(ft['secondary_under']['not_score_stability'])
        self.assertEqual(ft['forecast']['model_version'],ft['model_version'])

    def test_probability_distribution_is_coherent(self):
        f=fixture(63)
        g=goal_forecast(63,f['goals'],f['_latest_stats'],context={'fixture':f,
            'duration_scenarios':[{'final_minute':93,'weight':.3},{'final_minute':100,'weight':.7}]})
        self.assertAlmostEqual(sum(g['one_x_two'].values()),1,places=7)
        self.assertEqual(g['p_no_more_goals'],g['p_score_stays'])
        self.assertAlmostEqual(g['p_next_home']+g['p_next_away']+g['p_no_more_goals'],1,places=7)
        lines=sorted((float(k),v) for k,v in g['market_lines'].items())
        for (_,a),(_,b) in zip(lines,lines[1:]):self.assertGreaterEqual(a['over'],b['over'])
        for _,line in lines:self.assertAlmostEqual(line['over']+line['under'],1,places=7)

    def test_line_policy_cannot_be_changed_by_price_or_probability_band(self):
        f=fixture(60);g=goal_forecast(60,f['goals'],f['_latest_stats'])
        expected=_choose_goal_line(g,3,'OVER')
        for quotes in ([],[{'line':5.5,'odds':100}], [{'line':3.5,'odds':1.01}]):
            self.assertEqual(_choose_goal_line(g,3,'OVER',quotes,min_p=.999,max_p=.9999),expected)
        c=corners_forecast(60,f['_latest_stats'])
        self.assertEqual(_choose_corner_line(c,[]),_choose_corner_line(c,[{'line':100,'odds':999}]))
        self.assertEqual(_choose_corner_line(c)[0],8.5)

    def test_after95_is_not_zero_time_and_extra_time_is_separate(self):
        f=fixture(97)
        self.assertIsNone(goal_forecast(97,f['goals'],f['_latest_stats'],context={'fixture':f}))
        ctx={'fixture':f,'duration_scenarios':[{'final_minute':101,'weight':1}]}
        g=goal_forecast(97,f['goals'],f['_latest_stats'],context=ctx)
        self.assertGreater(g['remaining_total'],0)
        et=fixture(97,'ET')
        self.assertIsNone(goal_forecast(97,et['goals'],et['_latest_stats'],context={'fixture':et}))
        ht=fixture(45,'HT')
        self.assertIsNone(goal_forecast(45,ht['goals'],ht['_latest_stats'],context={'fixture':ht}))

    def test_duplicate_windows_do_not_certify_calm_or_rising(self):
        f=fixture(80);windows=calm_windows()
        windows['5']['start_snapshot_id']=windows['10']['start_snapshot_id']
        windows['5']['exposure_minutes']=windows['10']['exposure_minutes']=8
        for w in windows.values():w['deltas']['home']['corners']=3
        d=evaluate(f,{'goals_usable':True,'corners_usable':True,'state':'HIGH'},windows)
        self.assertFalse(d['FT']['observed_evidence']['two_windows_verified'])
        self.assertNotEqual(d['CORNERS']['heat_state'],'RISING')

    def test_missing_red_card_is_not_zero_threat(self):
        f=fixture(82);f['_latest_stats']['home']['red']=None
        d=evaluate(f,{'goals_usable':True,'corners_usable':True,'state':'HIGH'},calm_windows())
        self.assertFalse(d['FT']['observed_evidence']['red_card_status_known'])
        self.assertNotEqual(d['FT']['state'],'CANDIDATE')


class HonestTraining(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.rows=dataset();cls.artifact=train(cls.rows,iterations=80)

    def test_split_is_fixture_disjoint_and_available_before_next_block(self):
        parts,meta=chronological_split(self.rows)
        sets=[{r['fixture_id'] for r in parts[k]} for k in ('train','calibration','test')]
        self.assertFalse(sets[0]&sets[1] or sets[0]&sets[2] or sets[1]&sets[2])
        self.assertLess(max(r['label_available_at'] for r in parts['train']),min(r['observed_at'] for r in parts['calibration']))
        self.assertLess(max(r['label_available_at'] for r in parts['calibration']),min(r['observed_at'] for r in parts['test']))

    def test_future_features_and_repeated_rows_are_rejected(self):
        bad=copy.deepcopy(self.rows[0]);bad['feature_timestamps']={'xg_home':'2027-01-01T00:00:00+00:00'}
        rows,errors=validate_rows([self.rows[0],bad,self.rows[0]])
        self.assertEqual(len(rows),1)
        self.assertTrue(any('FEATURE_FROM_FUTURE_xg_home' in e['reasons'] for e in errors))
        self.assertTrue(any('DUPLICATE_FIXTURE_STATE' in e['reasons'] for e in errors))

    def test_count_calibrator_is_fitted_but_not_promoted(self):
        self.assertTrue(validate_artifact(self.artifact))
        model=self.artifact['heads']['goals']['base']
        self.assertTrue(model['calibrator']['fitted'])
        self.assertGreater(model['calibrator']['scale'],0)
        self.assertFalse(self.artifact['prospective_validated'])
        self.assertFalse(self.artifact['official_signals'])
        self.assertIn('same_states_constant_reference',model['test'])

    def test_safe_artifact_and_historical_or_unknown_scope_refusal(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'model.json';save_artifact(self.artifact,p)
            loaded=load_artifact(p)
            row=copy.deepcopy(self.rows[0])
            self.assertIsNone(predict(loaded,row,'goals'))
            row['observed_at']=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
            value=predict(loaded,row,'goals')
            self.assertIsNotNone(value)
            self.assertTrue(value['model_validation']['xg_used'])
            row['xg_verified']=False
            self.assertFalse(predict(loaded,row,'goals')['model_validation']['xg_used'])
            row['league_id']=999999
            self.assertIsNone(predict(loaded,row,'goals'))
            tampered=copy.deepcopy(loaded);tampered['heads']['goals']['base']['coefficients']['intercept']+=1
            self.assertFalse(validate_artifact(tampered))

    def test_live_forecast_uses_artifact_and_remains_coherent(self):
        f=fixture(80);f['_next_seen_at']=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
        g=goal_forecast(80,f['goals'],f['_latest_stats'],context={'fixture':f,'model_artifact':self.artifact})
        self.assertEqual(g['artifact_id'],self.artifact['artifact_id'])
        self.assertFalse(g['model_validation']['prospective_validated'])
        self.assertFalse(g['calibrated'])
        self.assertTrue(g['calibration_fitted'])
        self.assertAlmostEqual(g['market_lines']['3.5']['under'],g['p_no_more_goals'],places=7)
        self.assertAlmostEqual(sum(g['one_x_two'].values()),1,places=7)

    def test_insufficient_data_cannot_fake_fitted_artifact(self):
        with self.assertRaisesRegex(ValueError,'INSUFFICIENT_FIXTURES'):
            train(self.rows[:2])

    def test_malformed_json_is_rejected_without_crashing(self):
        for field in ('score','targets','features','feature_timestamps'):
            row=copy.deepcopy(self.rows[0]);row[field]='invalid'
            valid,errors=validate_rows([row])
            self.assertFalse(valid);self.assertTrue(errors)
        for field,value in (('heads',[]),('minute_range',[0]),('training_scope',None)):
            artifact=copy.deepcopy(self.artifact);artifact[field]=value
            artifact['artifact_id']=artifact_hash(artifact)
            self.assertFalse(validate_artifact(artifact))
        bad=copy.deepcopy(self.artifact);bad['heads']['goals']['base']['coefficients']['intercept']=float('nan')
        self.assertFalse(validate_artifact(bad))

    def test_artifact_cannot_be_used_before_its_real_creation(self):
        self.assertGreaterEqual(self.artifact['artifact_available_after'],self.artifact['created_at'])
        row=copy.deepcopy(self.rows[-1]);row['observed_at']='2026-02-01T00:00:00+00:00'
        self.assertIsNone(predict(self.artifact,row,'goals'))

    def test_each_head_and_xg_branch_has_its_own_competition_scope(self):
        rows=dataset()
        for row in rows:
            if row['fixture_id']%2==0:
                row['league_id']=140
                row['xg_verified']=False
                row['targets']['corners_remaining']=None
        artifact=train(rows,iterations=30)
        row=copy.deepcopy(rows[2]);row['xg_verified']=True
        row['observed_at']=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
        value=predict(artifact,row,'goals')
        self.assertIsNotNone(value)
        self.assertFalse(value['model_validation']['xg_used'])
        self.assertIsNone(predict(artifact,row,'corners'))


class CohortDiagnostics(unittest.TestCase):
    def test_entry_date_nested_versions_and_score_stability_are_separate(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'test.sqlite')
            with store.lock,store.conn() as c:
                for fixture_id,entry in ((1,'2026-11-19T01:00:00+00:00'),(2,'2026-11-19T20:00:00+00:00')):
                    frozen={'fixture':{'league':'MLS'},'model_version':'FT_MODEL_UNVERSIONED',
                        'forecast':{'model_version':'LEGACY_KNOWN','p_score_stays':.51}}
                    c.execute('INSERT INTO candidate_result(fixture_id,brain,selection,line,probability,entry_minute,entry_home,entry_away,mode,entry_at,frozen_json,status,final_home,final_away) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (fixture_id,'FT','UNDER',4.5,.85,75,1,2,'LIVE_SHADOW',entry,json.dumps(frozen),'WON',1,3))
            r=report(store,date_from='2026-11-19',date_to='2026-11-20')
            self.assertEqual(r['total_resolved'],1)
            self.assertEqual(r['cohort']['basis'],'ENTRY_TIME')
            self.assertEqual(r['ft_no_more_goals_diagnostic']['hit_rate'],0)
            self.assertEqual(r['brains']['FT']['hit_rate'],1)
            self.assertEqual(r['model_version_provenance']['RECOVERED_FROM_FROZEN_FORECAST'],1)
            self.assertTrue(any('UNDER_LINE_LEGACY' in k for k in r['events']))
            self.assertTrue(any('LEGACY_KNOWN' in k for k in r['model_versions']))

    def test_v3_ledger_works_without_legacy_rows_and_never_pools_different_events(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'test.sqlite')
            with store.lock,store.conn() as c:
                for ident,event,prob,line,status,final in (
                    (1,'NO_MORE_GOALS',.55,3.5,'LOST',{'home':1,'away':3}),
                    (2,'GOALS_OVER',.45,3.5,'WON',{'home':1,'away':3})):
                    brain='FT' if ident==1 else 'GOLES'
                    entry={'fixture_id':11,'brain':brain,'probability':prob,'line':line,
                        'entry_score':{'home':1,'away':2},'selection':'UNDER' if ident==1 else 'OVER',
                        'model_version':'NEXT3_TEST','fixture':{'league_id':253,'season':2026},
                        'event_contract':{'event_type':event,'horizon':'REGULATION_90_PLUS',
                                          'line_policy_version':'FIXED'}}
                    outcome={'status':status,'final_score':final,'horizon':'REGULATION_90_PLUS'}
                    c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json,status,outcome_json) VALUES(?,?,?,?,?,?,?,?,?)',
                        ('event-'+str(ident),11,brain,event,'REGULATION_90_PLUS',
                         '2026-11-19T20:00:00+00:00',json.dumps(entry),status,json.dumps(outcome)))
            result=report(store,date_from='2026-11-19',date_to='2026-11-19')
            self.assertEqual(result['total_resolved'],2)
            self.assertEqual(result['source_scored_rows']['decision_event_v3'],2)
            self.assertEqual(result['overall']['unique_fixtures'],1)
            self.assertIsNone(result['overall']['hit_rate'])
            self.assertEqual(len(result['events']),2)
            self.assertEqual(result['brains']['FT']['hit_rate'],0)
            self.assertEqual(result['ft_no_more_goals_diagnostic']['hit_rate'],0)

    def test_reentries_are_weighted_by_fixture_and_separated_by_model(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'test.sqlite')
            with store.lock,store.conn() as c:
                for ident,fixture_id in ((1,11),(2,11),(3,12)):
                    status='WON' if fixture_id==11 else 'LOST'
                    entry={'fixture_id':fixture_id,'probability':.6,'line':1.5,'selection':'OVER',
                        'entry_score':{'home':1,'away':0},'model_version':'VERSION_A',
                        'event_contract':{'event_type':'GOALS_OVER','horizon':'REGULATION_90_PLUS',
                                          'line_policy_version':'FIXED','additional_events_required':1}}
                    outcome={'status':status,'final_score':{'home':2 if status=='WON' else 1,'away':0}}
                    c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json,status,outcome_json) VALUES(?,?,?,?,?,?,?,?,?)',
                        ('reentry-'+str(ident),fixture_id,'GOLES','GOALS_OVER','REGULATION_90_PLUS',
                         '2026-11-19T20:00:00+00:00',json.dumps(entry),status,json.dumps(outcome)))
            result=report(store)
            self.assertEqual(result['brains']['GOLES']['resolved'],3)
            self.assertEqual(result['brains']['GOLES']['unique_fixtures'],2)
            self.assertEqual(result['brains']['GOLES']['hit_rate'],.5)
            self.assertAlmostEqual(result['brains']['GOLES']['unweighted_entry_hit_rate'],2/3,places=6)

if __name__=='__main__':unittest.main()
