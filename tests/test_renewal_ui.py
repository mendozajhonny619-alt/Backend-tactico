"""Render contracts for NEXT 3: explicit FT events and honest missing evidence."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
APP=ROOT/'elite_next/static/panel.js'
NODE=shutil.which('node')
RUNNER=r"""
const fs=require('fs'),vm=require('vm');
const source=fs.readFileSync(process.argv[1],'utf8');
const request=JSON.parse(fs.readFileSync(0,'utf8'));
const nodes=new Map();
const context=vm.createContext({Intl,Date,JSON,Number,Set,Map,console,
 document:{querySelector(key){if(!nodes.has(key))nodes.set(key,{textContent:'',innerHTML:'',showModal(){},close(){}});return nodes.get(key);}},
 window:{scrollTo(){}},getComputedStyle(){return {getPropertyValue(){return '.12';}}},
 localStorage:{getItem(){return null;}}});
vm.runInContext(source.slice(0,source.indexOf("window.addEventListener('click'")),context);
for(const [key,value] of Object.entries(request.globals||{}))vm.runInContext(key+'='+JSON.stringify(value),context);
const value=vm.runInContext(request.expression,context);
Promise.resolve(value).then(result=>process.stdout.write(JSON.stringify(result))).catch(error=>{console.error(error);process.exitCode=1;});
"""

@unittest.skipUnless(NODE,'Node is required to execute the actual browser render functions')
class UIContractsTests(unittest.TestCase):
    def render(self,expression,**state):
        result=subprocess.run([NODE,'-e',RUNNER,str(APP)],input=json.dumps({'expression':expression,'globals':state}),text=True,capture_output=True,check=True)
        return json.loads(result.stdout)

    def test_script_parses(self):
        subprocess.run([NODE,'--check',str(APP)],capture_output=True,text=True,check=True)

    def test_missing_and_invalid_probability_are_not_zero(self):
        out=self.render('[pct(null),pct(undefined),pct(NaN),pct(Infinity),pct(-0.1),pct(1.1),pct(0)]')
        self.assertEqual(out[:6],['Sin estimación']*6)
        self.assertEqual(out[6],'0.0%')

    def test_added_minutes_are_preserved_without_double_counting(self):
        out=self.render("clockLabel({minute:92,period:'2H',clock:{elapsed_minute:92,phase:'2H',reported_added_minutes:5}})")
        self.assertIn("92'",out)
        self.assertIn("añadido comunicado: 5'",out)
        self.assertNotIn("97'",out)

    def test_offline_calibration_is_not_prospective_validation(self):
        out=self.render("validationInfo({artifact_id:'a1',calibrated:true,competition_supported:true,prospective_validated:false})")
        self.assertFalse(out['validated'])
        self.assertIn('SIN PROMOCIÓN',out['label'])
        out=self.render("validationInfo({calibrated:true,competition_supported:true,prospective_validated:true})")
        self.assertFalse(out['validated'])

    def test_ft_primary_and_secondary_are_explicit_and_prices_absent(self):
        candidate={'brain':'FT','fixture_id':1,'fixture':{'home':'H','away':'A','minute':78,'period':'2H'},'event_type':'NO_MORE_GOALS','event_contract':{'event_type':'NO_MORE_GOALS','horizon':'REGULATION_90_PLUS'},'probability':.6,'p_score_stays':.6,'price':1.4,'price_fresh':True,'secondary_under':{'line':3.5,'probability':.82,'event_contract':{'maximum_additional_goals':1}}}
        out=self.render('marketCard('+json.dumps(candidate)+')')
        self.assertIn('SIN MÁS GOLES · FINAL REGLAMENTARIO',out)
        self.assertIn('UNDER secundario · otro evento',out)
        self.assertIn('60.0%',out)
        self.assertIn('82.0%',out)
        self.assertNotIn('Cuota observada',out)
        self.assertNotIn('EV validado',out)
        self.assertNotIn('MODELO INVESTIGADO',out)

    def test_missing_ft_contract_does_not_assume_the_under_is_no_more_goals(self):
        out=self.render("marketCard({brain:'FT',probability:.8,fixture:{},line:3.5})")
        self.assertIn('Contrato por verificar',out)
        self.assertNotIn('SIN MÁS GOLES · FINAL REGLAMENTARIO',out)

    def test_field_specific_windows_hide_unverified_numeric_delta(self):
        out=self.render("[windowDelta({verified:true,verified_fields:{corners:false,shots_total:true},deltas:{home:{corners:9,shots_total:2}}},'home','corners'),windowDelta({verified_fields:{shots_total:true},deltas:{home:{shots_total:2}}},'home','shots_total')]")
        self.assertEqual(out,['No verificado','2'])

    def test_empty_coverage_remains_unknown(self):
        sample={'league_id':128,'league':'Liga Profesional Argentina','season':2026,'country':'Argentina','tier':'FIRST','gender':'MEN','category':'SENIOR','coverage_denominator':0,'sampled_fixtures':1,'fixtures_with_stats_probe':0,'fixtures_not_probed':1,'sample_sufficiency':'NOT_SAMPLED','goals_coverage_observed_pct':None,'ft_coverage_observed_pct':None,'corners_coverage_observed_pct':None}
        out=self.render('renderCoverage()',coverage={'fixtures':[],'observed_competitions':[sample]})
        self.assertIn('SIN MUESTRA',out)
        self.assertIn('temporada 2026',out)
        self.assertNotIn('0.0%',out)
        self.assertIn('Sin declaración para esta temporada',out)

    def test_same_fixture_events_remain_separate_contract_groups(self):
        sample={'events':[{'id':1,'fixture_id':7,'brain':'FT','event_type':'NO_MORE_GOALS','status':'LOST','entry':{}},{'id':2,'fixture_id':7,'brain':'FT','event_type':'UNDER_LINE','status':'WON','entry':{}}],'unique_fixtures':1,'revisions':0}
        out=self.render('ledgerGroups()',eventLedger={**sample,'cohort_scope':'archive'})
        self.assertEqual(len(out),2)
        self.assertEqual({g['event_type'] for g in out},{'NO_MORE_GOALS','UNDER_LINE'})
        self.assertTrue(all(g['fixtures']==1 for g in out))
        html=self.render('renderLedger()',eventLedger={**sample,'cohort_scope':'archive'})
        self.assertIn('No se calcula una tasa de acierto global',html)
        self.assertNotIn('50.0%',html)

    def test_ledger_default_request_preserves_all_four_filter_defaults(self):
        out=self.render('ledgerPath()',view='ledger')
        self.assertEqual(out,'/api/event-ledger?limit=100&brain=all&event_type=all&state=all&period=today&cohort=archive')

    def test_ledger_filters_are_sent_to_the_server_before_rendering(self):
        out=self.render("""(async()=>{
          const requested=[];
          get=async path=>{requested.push(path);return {cohort_scope:'archive',events:[],groups:[],matching_events:0,entries_returned:0,truncated:false,filters:{brain:'FT',event_type:'NO_MORE_GOALS',state:'LOST',period:'today'}};};
          await loadViewData('ledger');
          return {requested,filters:eventLedger.filters,html:renderLedger()};
        })()""",view='ledger',ledgerBrain='FT',ledgerEvent='NO_MORE_GOALS',ledgerState='LOST',ledgerPeriod='today')
        self.assertEqual(out['requested'],['/api/event-ledger?limit=100&brain=FT&event_type=NO_MORE_GOALS&state=LOST&period=today&cohort=archive'])
        self.assertEqual(out['filters']['period'],'today')
        self.assertIn('Mostrando 0 de 0 eventos',out['html'])
        self.assertIn('id="ledgerPeriod"',out['html'])

    def test_ledger_partial_page_identifies_filtered_total_and_full_groups(self):
        entries=[{'id':i,'fixture_id':i,'brain':'FT','event_type':'NO_MORE_GOALS','status':'LOST','entry':{}} for i in (1,2)]
        sample={'events':entries,'groups':[{'brain':'FT','event_type':'NO_MORE_GOALS','status':'LOST','n':125,'fixtures':25}],
                'unique_fixtures':25,'matching_events':125,'entries_returned':2,'truncated':True,
                'filters':{'brain':'FT','event_type':'NO_MORE_GOALS','state':'LOST','period':'today'},
                'period_metadata':{'period':'today','period_label':'Hoy','timezone':'America/La_Paz',
                    'range_start_utc':'2026-11-21T04:00:00+00:00','range_end_utc_exclusive':'2026-11-22T04:00:00+00:00','basis':'IMMUTABLE_ENTRY_TIME'},
                'revisions':8,'revisions_scope':'ALL_HISTORY'}
        html=self.render('renderLedger()',eventLedger={**sample,'cohort_scope':'archive'},ledgerBrain='FT',ledgerEvent='NO_MORE_GOALS',ledgerState='LOST',ledgerPeriod='today')
        self.assertIn('Mostrando 2 de 125 eventos de la cohorte seleccionada.',html)
        self.assertIn('LISTADO PARCIAL',html)
        self.assertIn('todos los eventos filtrados',html)
        self.assertIn('<td>125</td><td>25</td>',html)
        self.assertIn('Partidos distintos de la cohorte filtrada',html)
        self.assertIn('Revisiones del histórico completo',html)
        self.assertIn('Fecha de entrada en Bolivia',html)
        self.assertIn('value="today" selected',html)
        self.assertNotIn('Partidos distintos del registro completo',html)

    def test_missing_total_does_not_treat_returned_rows_as_complete_registry(self):
        html=self.render('renderLedger()',eventLedger={'events':[],'groups':[],'cohort_scope':'archive'})
        self.assertIn('un total no informado',html)
        self.assertNotIn('Mostrando 0 de 0 eventos',html)

    def test_old_ledger_response_cannot_replace_a_new_filter_selection(self):
        out=self.render("""(async()=>{
          const requests=[];
          get=path=>new Promise(resolve=>requests.push({path,resolve}));
          ledgerPeriod='today';const old=loadLedgerData();
          ledgerPeriod='yesterday';const latest=loadLedgerData();
          requests[1].resolve({marker:'latest',events:[]});await latest;
          requests[0].resolve({marker:'old',events:[]});await old;
          return {marker:eventLedger.marker,period:ledgerPeriod};
        })()""")
        self.assertEqual(out,{'marker':'latest','period':'yesterday'})

    def test_readiness_missing_does_not_claim_healthy_or_trained(self):
        out=self.render('renderReadiness()')
        self.assertIn('no disponible',out)
        self.assertNotIn('COMPROBADO',out)
        self.assertNotIn('calibración offline ajustada: Sí',out)

    def test_data_ready_does_not_become_certified_prediction(self):
        item={'league_id':128,'league':'Liga Profesional Argentina','season':2026,'status':'ELIGIBLE','per_brain':{'GOLES':{'state':'DATA_READY','model_validation':{'status':'BASELINE_UNTRAINED'}}}}
        out=self.render('renderCoverage()',coverage={'fixtures':[item]})
        self.assertIn('DATA_READY · SOLO DATOS',out)
        self.assertIn('MODELO EXPERIMENTAL',out)
        self.assertNotIn('VALIDACIÓN PROSPECTIVA REGISTRADA',out)

    def test_all_new_views_render_with_no_data(self):
        out=self.render("[renderHome(),renderBrain('FT'),renderScanner(),renderCoverage(),renderReadiness(),renderLedger(),detailView({})]",dashboard={})
        self.assertEqual(len(out),7)
        self.assertTrue(all(isinstance(x,str) and x for x in out))
        self.assertNotIn('Mercados y cuotas LIVE',out[-1])

    def test_upstream_text_is_escaped(self):
        out=self.render('marketCard('+json.dumps({'brain':'GOLES','fixture':{'home':'<script>bad()</script>','away':'A'},'reason_text':'<img src=x onerror=bad()>'})+')')
        self.assertNotIn('<script>bad()',out)
        self.assertIn('&lt;script&gt;',out)
        self.assertNotIn('<img src=x',out)

    def test_news_without_configuration_is_explicit_and_never_simulated(self):
        out=self.render('newsEvidenceBlock(null)')
        self.assertIn('No hay fuentes de noticias configuradas',out)
        self.assertNotIn('class="news-source"',out)
        self.assertIn('Sin efecto automático sobre las probabilidades',out)

    def test_news_is_bounded_attributed_and_urls_are_safe(self):
        item={'title':'<script>untrusted</script>','summary':'s'*1400,
              'source_url':'javascript:alert(1)','assertion_type':'RUMOR',
              'claim_state':'DISPUTED','verification':{'independently_verified_by_system':False}}
        out=self.render('newsEvidenceBlock('+json.dumps({'status':'OBSERVED','items':[item]*10,'source_count':1})+')')
        self.assertEqual(out.count('class="news-source"'),8)
        self.assertIn('Rumor comunicado',out)
        self.assertIn('AFIRMACIÓN EN DISPUTA',out)
        self.assertIn('&lt;script&gt;',out)
        self.assertNotIn('javascript:',out)
        self.assertNotIn('s'*1201,out)


class PreservedInterfaceTests(unittest.TestCase):
    def test_five_background_choices_and_all_six_assets_preserved(self):
        template=(ROOT/'elite_next/templates/index.html').read_text()
        script=(ROOT/'elite_next/static/panel.js').read_text()
        registry=script.split('const wallpapers = {',1)[1].split('};',1)[0]
        import re
        names=re.findall(r"file:'([^']+)'",registry)
        self.assertEqual(len(set(names)),11)
        self.assertEqual(set(names),{p.name for p in (ROOT/'elite_next/static/wallpapers').iterdir()})
        self.assertIn('brightness:100',script)
        self.assertIn('data-view="resultados_v3"',template)
        self.assertIn('function renderReadiness',script)
        self.assertIn('/api/event-ledger',script)


if __name__=='__main__':unittest.main()
