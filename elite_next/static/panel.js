'use strict';
/* NEXUS EXECUTIVE · visualización de contratos locales. */
const $ = s => document.querySelector(s);
const escapeHTML = value => String(value === null || value === undefined ? '—' : value)
  .replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
const pct = x => Number.isFinite(x)&&x>=0&&x<=1 ? (100*x).toFixed(1)+'%' : 'Sin estimación';
const digits = x => Number.isFinite(x) ? x.toLocaleString('es-BO') : '—';
const shortNum = x => Number.isFinite(x) ? Number(x).toFixed(2) : '—';
const timeLocal = ts => {
  if(!ts) return 'Sin actualización registrada';
  const d = new Date(ts);
  if(Number.isNaN(d.getTime())) return 'Fecha no verificable';
  return new Intl.DateTimeFormat('es-BO',{timeZone:'America/La_Paz',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit',hour12:false}).format(d)+' (BO)';
};
const ageLabel = seconds => Number.isFinite(seconds) ? seconds < 60 ? Math.round(seconds)+' s' : (seconds/60).toFixed(1)+' min' : 'Sin muestra';
const brainNames={GOLES:'GOLES OVER',FT:'FT · sin más goles',CORNERS:'CÓRNERS OVER FT'};
const labels={HIGH:'Alta',MEDIUM:'Media',LOW:'Baja',INSUFFICIENT:'Insuficiente',CONFLICTED:'Conflicto',STALE:'Obsoleta',OBSERVE:'Observación',CANDIDATE:'Candidatura',NO_BET:'NO BET',SUCCESS:'Respuesta recibida',STALE_REVIEW:'Revisión anterior (obsoleta)',NOT_REVIEWED:'Sin revisión',ELIGIBLE:'Elegible',EXCLUDED:'Excluido',REVIEW:'Por verificar'};
const reasonCode={SCORE_CORRECTION_UNDER_REVIEW:'Gol anulado o marcador corregido: nueva verificación necesaria',CORNER_RATE_NOT_CONFIRMED_HOT:'Córners recientes sin aceleración suficiente',CORNER_PROBABILITY_NOT_STRONG_ENOUGH:'Probabilidad experimental insuficiente para candidatura fuerte',GOAL_REAL_PRESSURE_CANDIDATE:'Presion ofensiva real verificada',FT_LOW_THREAT_CANDIDATE:'Baja amenaza ofensiva verificada',CORNER_INTENSITY_CANDIDATE:'Ritmo reciente de corners favorable',FT_HISTORY_INSUFFICIENT:'Sin suficientes ventanas temporales independientes para acreditar estabilidad',ESSENTIAL_GOAL_STATS_UNAVAILABLE:'Remates o tiros a puerta ausentes en uno o ambos equipos',CORNERS_STATS_UNAVAILABLE:'No se publicó el número de córners por equipo',FT_CALM_NOT_CERTIFIED:'Tranquilidad todavía no certificada',FT_CALM_PROVIDER_REFRESH_UNVERIFIED:'Cargas repetidas: falta evidencia independiente de calma',GOAL_INPUT_TEMPORALLY_UNSAFE:'Remates no vigentes',FT_INPUT_TEMPORALLY_UNSAFE:'Estabilidad no verificable por antiguedad',CORNER_INPUT_TEMPORALLY_UNSAFE:'Corners sin reloj sincronizado',PROSPECTIVE_MODEL_CALIBRATION_GATE_NOT_PASSED:'Falta calibración prospectiva del modelo',OPENAI_REVIEW_REQUIRES_VERIFICATION:'OpenAI propone comprobar evidencia antes de decidir'};
let view = 'inicio', dashboard = null, coverage = null, scanner = null, reviews = null;
let results = null, dailySummary = null, readiness = null, eventLedger = null, next32Overview = null;
let ledgerBrain = 'all', ledgerEvent = 'all', ledgerState = 'all', ledgerPeriod = 'today', ledgerVersion = '';
let resultBrain = 'all', resultState = 'all', resultPeriod = 'all', coverageKind = 'all';
let ledgerRequestSequence = 0, fixtureDetailSequence = 0;
const sectionErrors={};
const safeImage = (url,alt='Escudo') => typeof url==='string' && /^https:\/\//i.test(url) ? `<img src="${escapeHTML(url)}" alt="${escapeHTML(alt)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.style.display='none'">` : '';
const badge=(s,t='neutral')=>`<span class="badge ${escapeHTML(t)}">${escapeHTML(s)}</span>`;
const panel=(title,subtitle,body,action='')=>`<section class="panel"><div class="panel-h"><div><h2>${escapeHTML(title)}</h2>${subtitle?`<p>${escapeHTML(subtitle)}</p>`:''}</div>${action}</div>${body}</section>`;
const empty=(title,description)=>`<div class="empty-state"><strong>${escapeHTML(title)}</strong><span>${escapeHTML(description)}</span></div>`;
const chip=(txt)=>`<span class="info-chip">${escapeHTML(txt)}</span>`;
const qualityTag=q=>badge('Datos: '+(labels[q]||q||'Sin datos'),q==='HIGH'?'ok':q==='CONFLICTED'?'err':'quiet');
const candidateStageText={LOCAL_STRONG_AWAITING_AI_REVIEW:'Candidato local · esperando revisión',AI_CONSISTENT_REVIEWED:'Revisión OpenAI coherente',AI_CONSISTENT_CHECK_PENDING:'OpenAI pide comprobar un dato',AI_REASSESSMENT_ON_HOLD:'Master: reevaluación necesaria',AI_CRITICAL_RISK_ON_HOLD:'Master: riesgo crítico en comprobación',AI_INSUFFICIENT_EVIDENCE_ON_HOLD:'Master: evidencia insuficiente',CANDIDATURA_LOCAL_SIGUE_FUERTE:'Master: candidato local sigue fuerte',CANDIDATURA_DEGRADADA_TRAS_RECALCULO:'Master: candidatura degradada',MANTENER_EN_ESPERA_SIN_EVIDENCIA_NUEVA:'Master: pendiente de evidencia',NO_STRONG_CANDIDATE:'Sin candidato fuerte'};
const fixtureTeam=(name,logo,side)=>`<div class="team ${side}">${side==='away'?'':safeImage(logo,name)}<span>${escapeHTML(name||'Equipo sin identificar')}</span>${side==='away'?safeImage(logo,name):''}</div>`;

const legacyBrainNames={GOLES:'GOLES (legacy)',FT:'FT / UNDER (legacy)',CORNERS:'CÓRNERS (legacy)'};
const eventNames={NO_MORE_GOALS:'FT · sin más goles',UNDER_LINE:'UNDER secundario',GOALS_OVER:'GOLES OVER',CORNERS_OVER:'CÓRNERS OVER FT'};
const phaseNames={REGULAR_SEASON:'Temporada regular',LEAGUE_STAGE:'Fase liga',GROUP_STAGE:'Grupos',QUALIFICATION:'Clasificación',ROUND_OF_16:'Octavos',QUARTER_FINAL:'Cuartos',SEMI_FINAL:'Semifinal',FINAL:'Final',PLAYOFF:'Playoff',UNKNOWN:'Fase por confirmar'};
const fieldNames={shots_total:'Remates',shots_on:'Tiros a puerta',shots_inside:'Tiros en el área',corners:'Córners',possession:'Posesión',pass_accuracy:'Precisión de pases',xg:'xG',red_cards:'Rojas'};
const horizonLabel=value=>String(value||'').startsWith('REGULATION_90_PLUS')?'90 minutos + añadido reglamentario':'Horizonte no confirmado';
const stateNames={BASELINE_UNTRAINED:'Base experimental sin entrenar',TRAINED_OFFLINE_UNVALIDATED:'Modelo offline sin validación prospectiva',NOT_TRAINED:'Sin modelo entrenado',TRAINED_OFFLINE_NOT_PROMOTED:'Modelo offline sin promoción',NO_VALIDATED_MODEL_SUPPLIED:'Sin modelo validado para este ámbito',NOT_ASSESSED:'Sin evaluación',NOT_DECLARED_FOR_SEASON:'Sin declaración por temporada',DATA_MISSING_OR_UNSAFE:'Datos ausentes o no utilizables',WAIT_TEMPORAL_EVIDENCE:'Esperando evidencia temporal',NOT_ELIGIBLE:'No elegible',NOT_CHECKED:'No comprobado',RETRYABLE:'Reintento programado',VERIFIED:'Verificado',USABLE_NOW:'Datos vigentes',NOT_USABLE_NOW:'Datos no vigentes',FIRST:'Primera división',SECOND:'Segunda división',INTERNATIONAL:'Internacional',MEN:'Masculino',SENIOR:'Adultos',UNKNOWN:'Desconocido'};
Object.assign(labels,{
  PASS:'Comprobado',PENDING:'Pendiente',BLOCKED:'Bloqueado',DISABLED:'Desactivado',WAIT:'En espera',
  SELECTED:'Captura programada',DESACTIVADO:'Desactivado',NOT_CHECKED:'Por comprobar',NOT_REVIEWED:'Sin revisión',
  CURRENT:'Vigente',EXPIRED:'Caducada',UNVERIFIED_DOSSIER:'Expediente sin verificar',
  INCOMPATIBLE_EVIDENCE:'Evidencia incompatible',DOSSIER_UNAVAILABLE:'Sin expediente vigente',
  REJECTED_EVIDENCE:'Respuesta rechazada',KEEP_BASELINE_GATE:'Lectura de referencia',
  CONFIGURADO_SIN_CONEXION_VERIFICADA:'Configurado · conexión por verificar',
  ERROR_ULTIMA_SOLICITUD:'Error en última solicitud',RESPUESTA_EXITOSA_REGISTRADA:'Respuesta registrada',
  SOLICITUD_EN_CURSO:'Solicitud en curso',ULTIMA_SOLICITUD_EN_CURSO:'Solicitud en curso',
  NO_NEW_EVIDENCE:'Sin evidencia nueva',OPEN:'Activo',FINAL_VERIFIED:'Cierre verificado',
});
const humanCode=value=>labels[value]||reasonCode[value]||stateNames[value]||String(value||'Sin dato').replaceAll('_',' ');
const yesNo=value=>value===true?'Sí':value===false?'No':'No verificado';
const countMap=value=>Object.entries(value||{}).map(([k,n])=>humanCode(k)+': '+digits(n)).join(' · ')||'Sin evidencia';
const sectionWarning=name=>sectionErrors[name]?`<div class="notice" role="status">No se pudo actualizar esta sección: ${escapeHTML(sectionErrors[name])}. Los datos anteriores, si existen, se conservan.</div>`:'';
function clockLabel(f={}){
 const c=f.clock||{},minute=c.elapsed_minute??f.minute,phase=c.phase??f.period;
 const extra=c.reported_added_minutes??f.reported_added_minutes??f.extra;
 return `${Number.isFinite(minute)?minute+"'":'Minuto sin verificar'} · ${phase||'Fase sin verificar'}${Number.isFinite(extra)?' · añadido comunicado: '+extra+"'":''}`;
}
function validationInfo(value){
 const m=value&&typeof value==='object'?value:{};
 const scoped=m.competition_supported===true;
 const offline=m.calibrated===true||m.calibrated_offline===true;
 const prospective=m.prospective_validated===true;
 const validated=!!(m.artifact_id&&scoped&&offline&&prospective);
 return {m,validated,label:validated?'VALIDACIÓN PROSPECTIVA REGISTRADA':m.artifact_id?'MODELO OFFLINE · SIN PROMOCIÓN':'MODELO EXPERIMENTAL',tone:validated?'ok':'warn',offline,prospective};
}
function modelBadge(value){const v=validationInfo(value);return badge(v.label,v.tone);}
function matchHeader(f){f=f||{};return `<div class="fixture-head"><div class="fixture-context">${escapeHTML(f.country||'País no publicado')} · ${escapeHTML(f.league||'Competición desconocida')} · ${escapeHTML(clockLabel(f))}${f.season!==undefined?' · temporada '+escapeHTML(f.season):''}</div><div class="fixture-teams">${fixtureTeam(f.home,f.home_logo,'home')}<strong class="fixture-score">${escapeHTML(f.score?.home)} – ${escapeHTML(f.score?.away)}</strong>${fixtureTeam(f.away,f.away_logo,'away')}</div></div>`;}
function marketCard(c,{compact=false}={}){
 c=c||{};const f={...(c.fixture||{}),clock:c.clock||c.fixture?.clock};
 const corners=c.brain==='CORNERS',ft=c.brain==='FT';
 const contract=c.event_contract||{},event=c.event_type||contract.event_type;
 const primaryFT=ft&&event==='NO_MORE_GOALS',secondary=c.secondary_under||{};
 const mv=validationInfo(c.model_validation||c.forecast?.model_validation);
 const factValue=Number.isFinite(c.current_total)?digits(c.current_total):'NO DISPONIBLE';
 const needed=Number.isFinite(c.required_additional)?digits(c.required_additional):'No calculable';
 const scoped=c.quality_per_brain?.[c.brain]||c.brain_quality||{};
 let special='';
 if(corners){special=`<div class="fact-strip"><div><small>Córners observados</small><strong>${factValue}</strong><span>Local ${digits(c.corners_home)} · visita ${digits(c.corners_away)}</span></div><div><small>Córners adicionales requeridos</small><strong>${needed}</strong></div><div><small>Intensidad observada</small><strong>${escapeHTML(humanCode(c.heat_state))}</strong><span>Horizonte reglamentario</span></div></div>`;}
 else if(ft){
  const two=c.ft_top_2_scores||[];
  const scorePrices=two.filter(x=>x.market_quote).map(x=>escapeHTML(x.score)+' · cuota '+Number(x.market_quote.odds).toFixed(2)).join(' / ');
  special=`<div class="fact-strip"><div><small>Evento principal</small><strong>${primaryFT?'Sin más goles':'Contrato por verificar'}</strong><span>${primaryFT?'El marcador actual permanece hasta el final reglamentario.':'Se requiere el contrato V3 antes de interpretar la predicción.'}</span></div><div><small>UNDER secundario · otro evento</small><strong>${Number.isFinite(secondary.line)?'UNDER '+secondary.line:'Sin estimación'}</strong><span>${pct(secondary.probability)} · experimental${Number.isFinite(secondary.event_contract?.maximum_additional_goals)?' · admite hasta '+secondary.event_contract.maximum_additional_goals+' gol adicional':''}</span></div><div><small>Marcadores más probables</small><strong>${escapeHTML(two[0]?.score||'Sin estimación')}</strong><span>${pct(two[0]?.probability)}${two[1]?' · alternativo '+escapeHTML(two[1].score)+' ('+pct(two[1].probability)+')':''}${scorePrices?' · Cuotas ref.: '+scorePrices:''}</span></div></div>`;
 }else{special=`<div class="fact-strip"><div><small>Goles observados</small><strong>${factValue}</strong></div><div><small>Goles adicionales requeridos</small><strong>${needed}</strong></div><div><small>Última estadística recibida</small><strong>${ageLabel(c.stats_age_seconds)}</strong><span>Antigüedad de recepción local</span></div></div>`;}
 const eventTitle=primaryFT?'SIN MÁS GOLES · FINAL REGLAMENTARIO':c.market_label||eventNames[event]||'Sin contrato evaluable';
 const blockers=scoped.usable===false?`<p class="brain-blocker"><strong>Datos bloqueados para ${escapeHTML(brainNames[c.brain]||c.brain)}:</strong> ${escapeHTML((scoped.problems||[]).map(humanCode).join(' · ')||'Evidencia no utilizable')}</p>`:'';
 return `<article class="prediction-card ${escapeHTML(String(c.brain||'unknown').toLowerCase())}" role="button" tabindex="0" data-fixture="${Number(c.fixture_id)||0}" aria-label="Abrir expediente ${escapeHTML(f.home)} contra ${escapeHTML(f.away)}">
 <div class="prediction-top"><div>${badge(brainNames[c.brain]||c.brain||'Especialidad','accent')} ${badge(c.state==='CANDIDATE'?'CANDIDATURA SHADOW':'EN OBSERVACIÓN','quiet')} ${modelBadge(c.model_validation||c.forecast?.model_validation)}</div>${qualityTag(c.quality)}</div>
 ${matchHeader(f)}
 <div class="market-title"><div><small>${primaryFT?'EVENTO PRINCIPAL FT':'EVENTO EVALUADO'}</small><h3>${escapeHTML(eventTitle)}</h3><p class="small-muted">${escapeHTML(horizonLabel(contract.horizon||c.horizon))}</p></div><div class="market-side"><div class="prob"><strong>${pct(c.probability)}</strong><span>${mv.validated?'Estimación con validación registrada':'Estimación experimental'}</span></div>${c.price_fresh&&Number.isFinite(c.price)?`<div class="market-price"><small>CUOTA REFERENCIAL · API-FOOTBALL</small><strong>${Number(c.price).toFixed(2)}</strong><span>${escapeHTML(c.price_bookmaker_name||'Operador no identificado')}</span><small>Proveedor: ${timeLocal(c.price_time)}</small><small>Capturada: ${timeLocal(c.price_observed_at)}</small></div>`:`<div class="market-price unavailable"><small>CUOTA REFERENCIAL</small><strong>—</strong><span>${escapeHTML(c.market_sync_state||'Sin cuota exacta vigente')}</span></div>`}</div></div>
 ${special}${blockers}
 <div class="prediction-foot">${chip('Historial bilateral: '+(c.research_ready?'revisado':'pendiente'))}${chip('Master: '+(c.master_status||'NO BET'))}${chip(candidateStageText[c.master_candidate_status]||c.master_candidate_status||'Revisión pendiente')}${chip('Modelo: '+(mv.m.model_version||c.model_version||'sin versión informada'))}<span class="go-detail">Abrir evidencia ↗</span></div>
 ${c.state==='CANDIDATE'&&!c.research_ready&&c.research_missing?.length?`<p class="small-muted">Pendiente: ${escapeHTML(c.research_missing.map(humanCode).join(' · '))}</p>`:''}
 <p class="reason-line"><strong>Evidencia:</strong> ${escapeHTML(c.reason_text||'Datos aún insuficientes')} · <strong>${corners?'Ritmo de córners':'Peligro actual'}:</strong> ${escapeHTML(humanCode(c.heat_state||c.threat_state))}.</p>
 </article>`;
}
function providerState(s){
  if(!s?.configured)return badge('DESACTIVADO','quiet');
  if(s.state==='RESPUESTA_EXITOSA_REGISTRADA')return badge('ÚLTIMA RESPUESTA OK','ok');
  if(s.state==='ERROR_ULTIMA_SOLICITUD')return badge('ÚLTIMA SOLICITUD FALLÓ','err');
  return badge('CLAVE CONFIGURADA · SIN PRUEBA','warn');
}
function declarationLabel(value){
 const stat=value?.fixtures?.statistics_fixtures;
 return stat===true?'Estadísticas declaradas por proveedor':stat===false?'Estadísticas no declaradas por proveedor':'Sin declaración para esta temporada';
}
function renderCoverage(){
 const arr=coverage?.fixtures||[],totals=coverage?.observed_competitions||[];
 const count={ELIGIBLE:0,EXCLUDED:0,REVIEW:0};for(const r of arr)count[r.status]=(count[r.status]||0)+1;
 const overview=`<div class="decision-notice"><strong>Cobertura de datos y validación predictiva son controles distintos.</strong><p>DATA_READY significa que el partido dispone de entradas utilizables para ese cerebro. No autoriza una señal. Los porcentajes describen partidos consultados o con capturas retenidas; no garantizan cobertura de toda la liga.</p></div><div class="stat-line"><strong>Elegibles: ${digits(count.ELIGIBLE)}</strong><strong>Excluidos: ${digits(count.EXCLUDED)}</strong><strong>Por verificar: ${digits(count.REVIEW)}</strong></div>`;
 const competitionCard=x=>{
  const n=x.coverage_denominator??x.fixtures_with_stats_probe;
  const rows=['GOLES','FT','CORNERS'].map(b=>{
   const prefix={GOLES:'goals',FT:'ft',CORNERS:'corners'}[b],p=x[prefix+'_coverage_observed_pct'];
   const observed=x[prefix+'_with_observed_bilateral_stats'];
   return `<tr><th scope="row">${escapeHTML(brainNames[b])}</th><td>${escapeHTML(declarationLabel(x.declared_provider_coverage))}<small>Declaración por temporada; no por campo.</small></td><td><b>${Number.isFinite(p)?p.toFixed(1)+'%':'SIN MUESTRA'}</b><small>${digits(observed)} / ${digits(n)} partidos con datos bilaterales requeridos</small></td><td>${n?digits(x.temporal_samples_by_brain?.[b])+' con ventana verificada':'Sin evaluación'}<small>${n?digits(x.eligible_brain_data_ready?.[b])+' elegibles DATA_READY':'Consulta pendiente'}</small></td><td>${escapeHTML(countMap(x.model_validation_states?.[b]))}<small>Validación independiente de cobertura</small></td></tr>`;
  }).join('');
  const fieldRows=Object.entries(x.field_observations||{}).map(([field,r])=>`<tr><td>${escapeHTML(fieldNames[field]||field)}</td><td>${digits(r.fixtures_with_field)}</td><td>${digits(r.probed_denominator)}</td><td>${Number.isFinite(r.pct_of_probed_fixtures)?r.pct_of_probed_fixtures.toFixed(1)+'%':'SIN MUESTRA'}</td></tr>`).join('');
  return `<article class="coverage-scope"><div class="scope-heading"><div><h3>${escapeHTML(x.league||'Competición sin nombre')}</h3><p>${escapeHTML(x.country||'País desconocido')} · ID ${escapeHTML(x.league_id)} · temporada ${escapeHTML(x.season)} · ${escapeHTML(humanCode(x.tier))} · ${escapeHTML(humanCode(x.gender))} · ${escapeHTML(humanCode(x.category))}</p></div>${badge(x.sample_sufficiency==='NOT_SAMPLED'?'SIN MUESTRA':x.sample_sufficiency==='SMALL_SAMPLE'?'MUESTRA PEQUEÑA':'MUESTRA OBSERVADA','quiet')}</div>
  <div class="scope-meta">${chip(digits(x.sampled_fixtures)+' partidos retenidos')}${chip(digits(n)+' consultados o con capturas')}${chip(digits(x.fixtures_not_probed)+' sin consulta')}${chip(digits(x.probed_without_stored_snapshot)+' consultados sin captura')}${chip(digits(x.statistics_query_attempts)+' intentos estadísticos')}</div>
  <div class="tablewrap"><table class="data-table coverage-table"><thead><tr><th>Cerebro</th><th>Teórica / declarada</th><th>Observada</th><th>Temporal y vigente</th><th>Modelo</th></tr></thead><tbody>${rows}</tbody></table></div>
  <div class="scope-facts"><p><b>Frescura al evaluar:</b> ${escapeHTML(countMap(x.freshness_state_counts))} · corte ${timeLocal(x.as_of)}.</p><p><b>Verificación ID / temporada:</b> ${escapeHTML(countMap(x.verification_state_counts))}${x.next_verification_retry_at?' · próximo reintento '+timeLocal(x.next_verification_retry_at):''}.</p><p><b>Fases observadas:</b> ${escapeHTML((x.phases_observed||[]).map(v=>phaseNames[v]||humanCode(v)).join(' · ')||'Sin fase verificable')}.</p><p><b>Período de consultas:</b> ${x.query_period_start?timeLocal(x.query_period_start)+' → '+timeLocal(x.query_period_end):'No registrado'} · <b>capturas:</b> ${x.snapshot_period_start?timeLocal(x.snapshot_period_start)+' → '+timeLocal(x.snapshot_period_end):'Sin capturas'}.</p></div>
  <details><summary>Campos, denominadores y procedencia</summary><p class="small-muted">Muestra de partidos descubiertos y retenidos, no muestreo aleatorio de la liga. Unidad: partido distinto. ${x.fixture_list_truncated?'El listado está limitado: '+digits(x.registry_fixtures_returned)+' de '+digits(x.registry_fixtures_total)+' partidos del registro.':''}</p>${fieldRows?`<div class="tablewrap"><table class="data-table"><thead><tr><th>Campo bilateral</th><th>Partidos presentes</th><th>Denominador consultado</th><th>Presencia</th></tr></thead><tbody>${fieldRows}</tbody></table></div>`:''}<p class="small-muted">Declaración del proveedor comprobada: ${timeLocal(x.provider_coverage_verified_at)} · registro de consultas: ${escapeHTML(humanCode(x.query_log_status))} · versión ${escapeHTML(x.schema_version||'No informada')}.</p><pre class="json-preview">${safeJson(x.declared_provider_coverage??{status:'NOT_DECLARED_FOR_SEASON'})}</pre></details></article>`;
 };
 const sum=panel('Matriz por competición y temporada','Disponibilidad declarada, observación, vigencia y validación se muestran por separado.',totals.length?totals.slice(0,100).map(competitionCard).join('')+(totals.length>100?'<p class="small-muted">Se muestran 100 competiciones. Consulta el informe JSON para la lista completa.</p>':''):empty('Aún sin evidencia de cobertura','Las competiciones sin observaciones permanecen desconocidas; no se les asigna una cobertura del 0%.'));
 const brainReady=x=>['GOLES','FT','CORNERS'].map(b=>{const m=x.per_brain?.[b]||{},good=m.state==='DATA_READY';return `<div class="brain-readiness"><b>${escapeHTML(brainNames[b])}</b> ${badge(good?'DATA_READY · SOLO DATOS':humanCode(m.state||'NOT_ASSESSED'),good?'accent':'quiet')}<small>Requiere: ${escapeHTML((m.required_fields||[]).map(k=>fieldNames[k]||k).join(' + ')||'Sin contrato')}</small><small>${escapeHTML((m.reasons||[]).map(humanCode).join(' · ')||'Sin bloqueos de datos registrados')}</small>${modelBadge(m.model_validation)}</div>`;}).join('');
 const filter=`<label class="small-muted">Admisión <select id="coverageFilter" class="select"><option value="all">Todas las categorías</option>${['ELIGIBLE','EXCLUDED','REVIEW'].map(k=>`<option value="${k}" ${coverageKind===k?'selected':''}>${labels[k]} (${digits(count[k])})</option>`).join('')}</select></label>`;
 const filtered=arr.filter(x=>coverageKind==='all'||x.status===coverageKind);
 const raw=panel('Elegibilidad y requisitos del partido','Primera, segunda y competiciones internacionales adultas se admiten por identidad y política comprobadas. Un nombre o continente no demuestra calidad del modelo.',filtered.length?`<div class="tablewrap"><table class="data-table"><thead><tr><th>Competición / equipos</th><th>Categoría y fase</th><th>Admisión / verificación</th><th>Requisitos por cerebro</th></tr></thead><tbody>${filtered.slice(0,160).map(x=>{const context=x.competition_context||{},verification=x.verification||{};return `<tr data-fixture="${Number(x.fixture_id)||0}" class="click-row"><td><b>${escapeHTML(x.league)}</b><small>${escapeHTML(x.country)} · ID ${escapeHTML(x.league_id)} · temporada ${escapeHTML(x.season)}</small><small>${escapeHTML((x.teams||[]).join(' / '))}</small></td><td>${escapeHTML(humanCode(x.tier))}<small>${escapeHTML(humanCode(x.gender))} · ${escapeHTML(humanCode(x.category))}</small><small>${escapeHTML(phaseNames[context.phase]||humanCode(context.phase||'UNKNOWN'))}</small></td><td>${badge(labels[x.status]||x.status,x.status==='ELIGIBLE'?'accent':x.status==='EXCLUDED'?'quiet':'warn')}<small>${escapeHTML(humanCode(x.reason))}</small><small>${escapeHTML(humanCode(verification.status||x.season_verification||'NOT_CHECKED'))}</small>${verification.next_retry_at?'<small>Reintento '+timeLocal(verification.next_retry_at)+'</small>':''}</td><td>${brainReady(x)}</td></tr>`;}).join('')}</tbody></table></div>`:empty('Sin filas para este filtro','Elige otra clasificación.'),filter);
 return sectionWarning('coverage')+overview+sum+raw;
}
function renderReadiness(){
 if(!readiness)return sectionWarning('readiness')+empty('Informe de preparación no disponible','Actualiza el panel para consultar controles, muestras y estado de los modelos.');
 const r=readiness,m=r.model||{},checks=r.checks||[],policy=r.policy||{},sample=r.sample||{};
 const cards=`<div class="service-grid"><div class="service-box"><small>Modo y política</small><strong>${escapeHTML(r.mode||'No informado')}</strong><p>Cuotas: ${policy.prices_enabled===false?'desactivadas':policy.prices_enabled===true?'activadas':'sin estado informado'} · límite simultáneo: ${digits(policy.maximum_active)}.</p><p>Evento FT: ${escapeHTML(eventNames[policy.ft_event]||policy.ft_event||'No informado')} · ${escapeHTML(horizonLabel(policy.horizon))}.</p></div><div class="service-box"><small>Modelo y calibración</small><strong>${escapeHTML(humanCode(m.status))}</strong><p>Artefacto presente: ${yesNo(m.artifact_present)} · calibración offline ajustada: ${yesNo(m.calibration_fitted)} · promoción registrada: ${yesNo(m.promoted)}.</p><p>Una calibración offline no demuestra rendimiento futuro en una liga o temporada nueva.</p></div><div class="service-box"><small>Muestra registrada</small><strong>${digits(sample.independent_fixtures)} partidos</strong><p>${digits(sample.events)} eventos. Las observaciones del mismo partido comparten información; no equivalen a nuevos partidos independientes.</p><p>Señales oficiales habilitadas: ${yesNo(r.official_signals_enabled)}.</p></div></div>`;
 const rows=checks.map(x=>`<li class="readiness-check"><div>${badge({PASS:'COMPROBADO',PENDING:'PENDIENTE',BLOCKED:'BLOQUEADO'}[x.status]||humanCode(x.status),x.status==='PASS'?'accent':x.status==='BLOCKED'?'err':'warn')}</div><div><strong>${escapeHTML(x.label||x.id)}</strong><p>${escapeHTML(x.detail&&typeof x.detail==='object'?JSON.stringify(x.detail):x.detail||'Sin detalle registrado')}</p></div></li>`).join('');
 return sectionWarning('readiness')+panel('Preparación operativa y validación','Los controles muestran qué existe y qué falta comprobar. La conexión de una API no valida un pronóstico.',cards,badge('NEXT '+(r.version||'3.0'),'accent'))+panel('Controles verificables','Master mantiene la autoridad final; aprobar un control no equivale a aprobar el conjunto.',rows?`<ul class="readiness-checks">${rows}</ul>`:empty('Sin controles informados','No se presupone un estado correcto cuando falta evidencia.'))+panel('Límites declarados del sistema','Alcance y restricciones informados por el motor.',(r.limits||[]).length?`<ul class="plain-list">${r.limits.map(x=>`<li>${escapeHTML(x)}</li>`).join('')}</ul>`:empty('Sin límites publicados','Consulta los controles individuales antes de interpretar las salidas.'));
}
const ledgerPeriodNames={all:'Histórico completo',today:'Hoy',yesterday:'Ayer','3d':'Últimos 3 días','7d':'Últimos 7 días','30d':'Últimos 30 días',day3:'Hace exactamente 3 días',day7:'Hace exactamente 7 días'};
function ledgerVersionControl(){
 const installed=eventLedger?.installed_version||dashboard?.version||'';
 const versions=eventLedger?.available_versions||[];
 return '<label>Versión evaluada <select id="ledgerVersion"><option value="">'+
   (archiveScope()?'Versiones anteriores':'Instalada · '+escapeHTML(installed||'consultando'))+'</option>'+
   versions.map(x=>'<option value="'+escapeHTML(x.version)+'" '+(ledgerVersion===x.version?'selected':'')+'>'+
     escapeHTML(x.version)+'</option>').join('')+'</select></label>';
}
function ledgerVersionLabel(){
 return 'Instalada '+(eventLedger?.installed_version||dashboard?.version||'sin dato')+
    ' · Evaluada '+(eventLedger?.evaluated_version||'histórico de versiones anteriores');
}
function ledgerContract(row){const e=row.entry||{},contract=e.event_contract||row.event_contract||{};return {...contract,event_type:row.event_type||contract.event_type||e.event_type,horizon:row.horizon||contract.horizon,line:contract.line??e.line??row.line};}
function ledgerGroups(){
 if(Array.isArray(eventLedger?.groups))return eventLedger.groups;
 const groups=new Map();for(const row of eventLedger?.events||[]){const c=ledgerContract(row),key=[row.brain,c.event_type,row.status].join('|');if(!groups.has(key))groups.set(key,{brain:row.brain,event_type:c.event_type,status:row.status,n:0,ids:new Set()});const g=groups.get(key);g.n++;if(row.fixture_id!==null&&row.fixture_id!==undefined)g.ids.add(row.fixture_id);}
 return [...groups.values()].map(g=>({...g,fixtures:g.ids.size}));
}
function ledgerStatus(status){return {WON:['ACERTADO','ok'],LOST:['FALLADO','err'],PENDING:['PENDIENTE','warn'],VOID:['ANULADO','quiet'],RETRACTED:['RETIRADO','quiet'],SUSPENDED:['SUSPENDIDO','warn'],REVISED:['REVISADO','warn']}[status]||[humanCode(status),'quiet'];}
function renderLedger(){
 if(!eventLedger||(ledgerVersion?eventLedger.evaluated_version!==ledgerVersion:eventLedger.cohort_scope!=='archive'))return sectionWarning('ledger')+empty('Libro de eventos no disponible','Se requiere una respuesta del registro V3. El historial NEXT 2 se conserva en su sección.');
 const all=eventLedger.events||[];
 const rows=all; // The server applies the same filters to rows and aggregates before LIMIT.
 const applied=eventLedger.filters||{},period=eventLedger.period_metadata||{};
 const matching=Number.isInteger(eventLedger.matching_events)?eventLedger.matching_events:null;
 const partial=eventLedger.truncated===true||(matching!==null&&rows.length<matching);
 const selectionText='Período: '+(period.period_label||'no informado')+' · cerebro: '+(applied.brain==='all'?'todos':brainNames[applied.brain]||applied.brain||'no informado')+' · contrato: '+(applied.event_type==='all'?'todos':eventNames[applied.event_type]||applied.event_type||'no informado')+' · estado: '+(applied.state==='all'?'todos':ledgerStatus(applied.state)[0]);
 const countText='Mostrando '+digits(rows.length)+' de '+(matching===null?'un total no informado':digits(matching))+' eventos de la cohorte seleccionada.';
 const cohortInfo=`<div class="ledger-cohort"><p><b>Filtros aplicados por el servidor:</b> ${escapeHTML(ledgerVersionLabel())} · ${escapeHTML(selectionText)}.</p><p>Fecha de entrada en Bolivia · ${escapeHTML(period.timezone||'zona horaria no informada')}${period.range_start_utc?' · inicio '+timeLocal(period.range_start_utc):''}${period.range_end_utc_exclusive?' · fin exclusivo '+timeLocal(period.range_end_utc_exclusive):''}. Los cierres posteriores actualizan su día de entrada.</p><p><strong>${escapeHTML(countText)}</strong> ${partial?badge('LISTADO PARCIAL','warn'):''}</p>${partial?'<p>Los grupos resumen todos los eventos filtrados; la tabla muestra únicamente las entradas devueltas en esta página.</p>':''}</div>`;
 const groupRows=ledgerGroups().map(g=>{const state=ledgerStatus(g.status);return `<tr><td>${escapeHTML(brainNames[g.brain]||g.brain)}</td><td>${escapeHTML(eventNames[g.event_type]||humanCode(g.event_type))}</td><td>${badge(state[0],state[1])}</td><td>${digits(g.n)}</td><td>${digits(g.independent_fixtures??g.fixtures)}</td></tr>`;}).join('');
 const filters=`<div class="filter-row">${ledgerVersionControl()}<label>Fecha de entrada (BO) <select id="ledgerPeriod" class="select">${Object.entries(ledgerPeriodNames).map(([k,label])=>`<option value="${k}" ${ledgerPeriod===k?'selected':''}>${label}</option>`).join('')}</select></label><label>Cerebro <select id="ledgerBrain" class="select">${['all','GOLES','FT','CORNERS'].map(k=>`<option value="${k}" ${ledgerBrain===k?'selected':''}>${k==='all'?'Todos':brainNames[k]}</option>`).join('')}</select></label><label>Contrato <select id="ledgerEvent" class="select">${['all',...Object.keys(eventNames)].map(k=>`<option value="${k}" ${ledgerEvent===k?'selected':''}>${k==='all'?'Todos':eventNames[k]}</option>`).join('')}</select></label><label>Estado <select id="ledgerState" class="select">${['all','PENDING','WON','LOST','VOID'].map(k=>`<option value="${escapeHTML(k)}" ${ledgerState===k?'selected':''}>${escapeHTML(k==='all'?'Todos':ledgerStatus(k)[0])}</option>`).join('')}</select></label></div>`;
 const tableRows=rows.map(x=>{const e=x.entry||{},f=e.fixture||{},c=ledgerContract(x),o=x.outcome||{},st=ledgerStatus(x.status),score=o.final_score;return `<tr><td>${timeLocal(x.entry_at)}<small>${escapeHTML(brainNames[x.brain]||x.brain)} · ID ${escapeHTML(x.id)}</small></td><td><b>${escapeHTML(f.home||'Local sin identificar')} – ${escapeHTML(f.away||'Visitante sin identificar')}</b><small>${escapeHTML(f.league||'Competición no publicada')} · partido ${escapeHTML(x.fixture_id)}</small><small>Entrada ${escapeHTML(clockLabel({...f,minute:e.entry_minute??c.entry_minute??f.minute}))}</small></td><td><b>${escapeHTML(eventNames[c.event_type]||humanCode(c.event_type))}</b><small>${escapeHTML(horizonLabel(c.horizon))}</small><small>Línea registrada: ${Number.isFinite(c.line)?escapeHTML(c.line):'No disponible'} · ${pct(e.probability??x.probability)} experimental</small></td><td>${badge(st[0],st[1])}<small>Seguimiento: ${escapeHTML(humanCode(x.tracking_state||'NOT_REPORTED'))}</small>${score?'<small>Final: '+escapeHTML(score.home)+' – '+escapeHTML(score.away)+'</small>':''}${o.final_corners!==null&&o.final_corners!==undefined?'<small>Córners finales: '+escapeHTML(o.final_corners)+'</small>':''}</td><td><button class="small-button" data-event="${Number(x.id)||0}">Ver entrada ↗</button></td></tr>`;}).join('');
 return sectionWarning('ledger')+panel('Histórico de contratos por versión','Archivo conservado: estos resultados no cuentan en la nueva evaluación.',`${cohortInfo}<div class="evidence-metrics"><div><strong>${digits(eventLedger.unique_fixtures)}</strong><small>Partidos distintos de la cohorte filtrada</small></div><div><strong>${digits(all.length)}</strong><small>Eventos recuperados en esta página</small></div><div><strong>${digits(eventLedger.revisions_count??eventLedger.revisions)}</strong><small>${eventLedger.revisions_scope==='ALL_HISTORY'?'Revisiones del histórico completo':'Revisiones informadas'}</small></div></div><div class="decision-notice"><strong>FT principal: sin más goles. UNDER secundario: otro contrato.</strong><p>Se evalúan por separado. Un partido con ambos contratos sigue siendo un solo partido independiente. No se calcula una tasa de acierto global mezclando esos eventos.</p></div>`)+panel('Resultados por contrato y estado',Array.isArray(eventLedger.groups)?'Todos los eventos de la cohorte filtrada, antes de limitar la página. Los grupos pueden compartir partidos.':'Sólo los eventos de esta página; no se recibieron agregados completos del servidor.',groupRows?`<div class="tablewrap"><table class="data-table"><thead><tr><th>Cerebro</th><th>Contrato</th><th>Estado</th><th>Eventos</th><th>Partidos distintos del grupo</th></tr></thead><tbody>${groupRows}</tbody></table></div>`:empty('Sin eventos registrados','Los eventos aparecerán cuando el motor congele una candidatura válida.'))+panel('Entradas conservadas','Una entrada no se cambia al conocer el final; cualquier corrección debe mantener su revisión.',filters+`<p class="small-muted">${escapeHTML(countText)}</p>`+(tableRows?`<div class="tablewrap"><table class="data-table"><thead><tr><th>Entrada BO</th><th>Partido</th><th>Evento y estimación</th><th>Resultado / seguimiento</th><th>Expediente</th></tr></thead><tbody>${tableRows}</tbody></table></div>`:empty('Sin eventos en este filtro','Prueba otro contrato o estado.')),`<button class="small-button" data-view="resultados">Histórico legacy NEXT 2</button>`);
}
function showEvent(id){
 const x=(eventLedger?.events||[]).find(r=>Number(r.id)===id);if(!x){announce('Evento no disponible en la página actual.');return;}
 const e=x.entry||{},f=e.fixture||{},c=ledgerContract(x),o=x.outcome||{},model=e.model_validation||e.forecast?.model_validation||{};
 $('#modalTitle').textContent=(f.home||'Local')+' – '+(f.away||'Visitante');
 $('#modalSub').textContent='EVENTO V3 · '+(eventNames[c.event_type]||c.event_type||'Sin contrato')+' · '+timeLocal(x.entry_at);
 $('#modalBody').innerHTML=`${matchHeader(f)}<div class="detail-facts">${detailValue('Evento',eventNames[c.event_type]||c.event_type)}${detailValue('Horizonte',horizonLabel(c.horizon))}${detailValue('Línea conservada',c.line??'No disponible')}${detailValue('Estimación al entrar',pct(e.probability??x.probability))}${detailValue('Estado',ledgerStatus(x.status)[0])}${detailValue('Seguimiento',humanCode(x.tracking_state))}${detailValue('Partido independiente',x.fixture_id)}${detailValue('Modelo',model.model_version||e.model_version||'No informado')}</div><section class="detail-block"><h3>Contrato original</h3><pre class="json-preview">${safeJson(c)}</pre></section><section class="detail-block"><h3>Validación declarada al entrar</h3>${modelBadge(model)}<pre class="json-preview">${safeJson(model)}</pre></section><section class="detail-block"><h3>Resultado y procedencia</h3><p>La resolución de un evento SHADOW mide esa hipótesis; no autoriza señales futuras.</p><pre class="json-preview">${safeJson(o)}</pre></section><section class="detail-block"><h3>Evidencia conservada</h3><pre class="json-preview">${safeJson({quality:e.quality,observed_evidence:e.observed_evidence||e.evidence,source_snapshot:e.snapshot_fingerprint,entry_at:x.entry_at,entry_score:c.entry_score,entry_corners_total:c.entry_corners_total})}</pre></section>`;
 $('#detail').showModal();
}
function renderResults(){
 const d=results||{};
 const rows=d.entries||[];
 const all=d.summary||{};
 const per=d.by_brain||{};
 const stats=(name,info)=>`<button class="performance-desk" data-result-brain="${escapeHTML(name)}"><span>${escapeHTML(name==='all'?'TOTAL':legacyBrainNames[name]||name)}</span><strong>${digits(info.won||0)} <small>OK</small> / ${digits(info.lost||0)} <small>fallos</small></strong><em>${info.hit_rate===null||info.hit_rate===undefined?'Sin muestra resuelta':pct(info.hit_rate)+' de '+digits(info.resolved)+' resueltos'}</em><small>${digits(info.pending||0)} pendientes · ${digits(info.unique_fixtures||0)} partidos</small></button>`;
 const cards=`<div class="performance-grid">${stats('all',all)}${['GOLES','FT','CORNERS'].map(n=>stats(n,per[n]||{})).join('')}</div>`;
 const queue=dashboard?.health?.final_verification||{};
 const dayInfo=d.period_metadata||{};
 const dayRows=(dailySummary?.last_7_calendar_days||[]);
 const trend=dayRows.length?panel('Resumen diario · últimos 7 días de calendario','Cada pronóstico pertenece al día de su entrada. El resultado se actualiza al verificar el final, aunque sea mañana.',
 `<div class="tablewrap"><table class="data-table"><thead><tr><th>Fecha Bolivia</th><th>Aciertos</th><th>Fallos</th><th>Pendientes</th><th>Acierto resuelto</th></tr></thead><tbody>${dayRows.map(x=>`<tr><td>${escapeHTML(x.date)}</td><td>${digits(x.won)}</td><td>${digits(x.lost)}</td><td>${digits(x.pending)}</td><td>${x.hit_rate===null?'Sin muestra':pct(x.hit_rate)}</td></tr>`).join('')}</tbody></table></div>`):'';
 const options=`<div class="filter-row"><label>Período <select id="resultPeriod" class="select">${[['today','Hoy'],['yesterday','Ayer'],['day3','Hace 3 días'],['day7','Hace 7 días'],['3d','Últimos 3 días'],['7d','Últimos 7 días'],['30d','Últimos 30 días'],['all','Histórico completo']].map(([k,label])=>`<option value="${k}" ${resultPeriod===k?'selected':''}>${label}</option>`).join('')}</select></label><label>Cerebro <select id="resultBrain" class="select">${['all','GOLES','FT','CORNERS'].map(n=>`<option value="${n}" ${n===resultBrain?'selected':''}>${n==='all'?'Todos':legacyBrainNames[n]}</option>`).join('')}</select></label><label>Resultado <select id="resultState" class="select">${[['all','Todos'],['WON','Aciertos'],['LOST','Fallos'],['PENDING','Pendientes'],['VOID','Anulados']].map(([n,t])=>`<option value="${n}" ${resultState===n?'selected':''}>${t}</option>`).join('')}</select></label></div>`;
 const outcome={WON:['ACERTADO','ok'],LOST:['FALLADO','err'],PENDING:['PENDIENTE','warn'],VOID:['ANULADO','quiet']};
 const table=rows.length?`<div class="tablewrap"><table class="data-table"><thead><tr><th>Fecha / especialidad</th><th>Partido</th><th>Momento de entrada</th><th>Pronostico congelado / cuota de entrada</th><th>Final verificado</th><th>Estado</th><th>Expediente</th></tr></thead><tbody>${rows.map(x=>{const f=x.frozen?.fixture||{};const o=outcome[x.status]||[x.status,'quiet'];return `<tr class="click-row" data-result="${Number(x.id)||0}"><td>${timeLocal(x.entry_at)}<small>${escapeHTML(legacyBrainNames[x.brain])}</small></td><td><b>${escapeHTML(f.home)} - ${escapeHTML(f.away)}</b><small>${escapeHTML(f.league)}</small></td><td>${escapeHTML(x.entry_minute)}' · ${escapeHTML(x.entry_home)}-${escapeHTML(x.entry_away)}</td><td>${escapeHTML(x.selection)} ${escapeHTML(x.line)} ${x.brain==='CORNERS'?'CORNERS':'GOLES'}<small>p sin calibrar: ${pct(x.probability)}</small><small>${x.frozen?.market_price_at_entry_verified&&x.frozen?.price_at_entry?'Cuota al congelar: '+escapeHTML(Number(x.frozen.price_at_entry).toFixed(3))+' · mercado '+escapeHTML(x.frozen.price_market_id??'s/ID'):'Sin precio verificado al congelar'}</small></td><td>${x.final_home===null?(x.settlement?.final_score?escapeHTML(x.settlement.final_score.home)+' - '+escapeHTML(x.settlement.final_score.away):'Sin verificar'):escapeHTML(x.final_home)+' - '+escapeHTML(x.final_away)}${x.brain==='CORNERS'?'<small>Córners finales: '+escapeHTML(x.final_corners??x.settlement?.final_corners??'Pendiente')+'</small>':''}</td><td>${badge(o[0],o[1])}${x.status==='PENDING'?'<small>'+escapeHTML(x.settlement?.provisional_line_reached?'Línea superada provisionalmente, falta FT':x.settlement?.reason_label||'Programando verificación')+'</small>':''}</td><td><span class="go-detail">Ver detalle ↗</span></td></tr>`}).join('')}</tbody></table></div>`:empty('Todavia no hay pronosticos para este filtro','Solo se congelan candidaturas con evidencia; los resultados se cierran al verificar FT y, en corners, estadisticas finales.');
 return panel('Resultados legacy NEXT 2 · '+escapeHTML(dayInfo.period_label||resultPeriod),'Histórico conservado de NEXT 2. Sus contratos y agregados no se mezclan con el libro de eventos V3. Horario Bolivia.',cards)+trend+panel('Cola autónoma de verificación FT','Cada candidato se sigue hasta verificar marcador o córners; las dudas permanecen visibles, sin inventar victorias.',`<div class="stat-line"><strong>${digits(queue.pending_predictions??0)} pendientes globales</strong><strong>${digits(queue.pending_fixtures??0)} partidos</strong><strong>${digits(queue.daily_checks_probed??0)} / ${digits(queue.daily_checks_cap??0)} consultas de verificación del día</strong></div><p class="small-muted">Los cierres continúan aunque un partido desaparezca de LIVE. <a href="/api/final-verification" target="_blank" rel="noopener">Ver cola técnica</a></p>`)+panel('Expedientes de pronosticos','Aciertos, fallos y pendientes se conservan sin reescribir la entrada original.',options+table,badge('INVESTIGACION / SHADOW','warn'));
}
async function showResult(id){try{
 const x=await get('/api/results/'+id);let f=x.frozen||{};let match=f.fixture||{};const settled=x.status==='WON'||x.status==='LOST';
 $('#modalTitle').textContent=(match.home||'Partido')+' - '+(match.away||'');
 $('#modalSub').textContent='RESULTADO LEGACY NEXT 2 · '+(legacyBrainNames[x.brain]||x.brain)+' · '+timeLocal(x.entry_at);
 $('#modalBody').innerHTML=`<div class="detail-facts">${detailValue('Minuto de entrada',x.entry_minute+"'")}${detailValue('Marcador de entrada',x.entry_home+' - '+x.entry_away)}${detailValue('Pronostico',x.selection+' '+x.line)}${detailValue('Resultado',x.status)}</div><div class="detail-facts">${detailValue('Probabilidad inicial',pct(x.probability))}${detailValue('Marcador final',x.final_home===null?'PENDIENTE':x.final_home+' - '+x.final_away)}${detailValue('Corners finales',x.final_corners===null?'SIN VERIFICAR':x.final_corners)}${detailValue('Fuente del cierre',x.settlement_source||'Pendiente')}</div><div class="detail-facts">${detailValue('Cuota guardada',f.price_at_entry??'No disponible al entrar')}${detailValue('Proveedor de cuota',f.price_provider||'Sin proveedor')}${detailValue('Fecha de cuota',f.price_time?timeLocal(f.price_time):'Sin verificar')}${detailValue('Estado de mercado al entrar',f.market_status||'Sin evaluar')}${detailValue('Consulta de cuota',f.market_lookup_status||'Sin dato')}${detailValue('Resultado de consulta',f.market_lookup_result||'Sin dato')}${detailValue('Mercado ID',f.price_market_id??'No disponible')}${detailValue('Hora de consulta',f.market_lookup_at?timeLocal(f.market_lookup_at):'No registrada')}${detailValue('Casa de apuestas',f.price_bookmaker_name||'No indicada por API-Football')}</div><div class="detail-block"><h3>Verificación final independiente</h3><p>${escapeHTML(x.settlement?.reason_label||'Sin programación')}</p><p>Última comprobación: ${timeLocal(x.settlement?.last_attempt_at)} · Próxima comprobación: ${timeLocal(x.settlement?.next_attempt_at)}</p><p>Fuente marcador: ${escapeHTML(x.settlement?.score_source||'Por confirmar')} · Córners finales: ${escapeHTML(x.settlement?.corners_verified_at?'Confirmados':'Pendientes')}</p></div><div class="detail-block"><h3>Expediente original congelado</h3><p>Datos guardados antes del final. No se alteran al conocer el resultado; no son apuestas oficiales.</p><pre class="json-preview">${safeJson({evidence:f.evidence,threat:f.threat,heat:f.heat,quality:f.quality,entry_corners_total:f.entry_corners_total,model_status:f.model_status,source_snapshot:f.snapshot_fingerprint})}</pre></div><div class="detail-block"><h3>Verificacion</h3><p>${settled?'Pronostico resuelto a partir del resultado final verificado.':'El desenlace sigue pendiente de comprobacion; no se cuenta como fallo ni acierto.'}</p><p>Ultima comprobacion: ${timeLocal(x.final_verified_at)}</p></div>`;
 $('#detail').showModal();
 }catch(e){$('#notice').textContent='No se pudo abrir resultado: '+e.message;}}

const detailValue=(label,value)=>`<div class="detail-value"><small>${escapeHTML(label)}</small><strong>${escapeHTML(value)}</strong></div>`;
const safeJson=value=>escapeHTML(JSON.stringify(value,null,2));

function verifiedField(window,field){
 const values=window?.verified_fields;
 if(Array.isArray(values))return values.includes(field);
 const v=values?.[field];return v===true||(v&&typeof v==='object'&&v.verified===true);
}
function windowDelta(window,side,field){return verifiedField(window,field)?digits(window.deltas?.[side]?.[field]):'No verificado';}
function newsEvidenceBlock(value){
 const news=value&&typeof value==='object'?value:{status:'NO_NEWS_CONFIGURED',items:[]};
 const items=Array.isArray(news.items)?news.items:[];
 const shortText=(text,limit=1200)=>{const value=String(text??'');return value.length>limit?value.slice(0,limit)+'…':value;};
 const assertionLabel=kind=>({OPINION:'Opinión de la fuente',ANALYST_OPINION:'Opinión de la fuente',RUMOR:'Rumor comunicado',UNCONFIRMED_RUMOR:'Rumor comunicado'}[String(kind||'').toUpperCase()]||'Declarado por la fuente');
 const cards=items.slice(0,8).map(item=>{
  const link=typeof item.source_url==='string'&&/^https?:\/\/[^\s"<>]+$/i.test(item.source_url)?`<a href="${escapeHTML(item.source_url)}" target="_blank" rel="noopener noreferrer">Abrir fuente original ↗</a>`:'URL de fuente no verificable';
  return `<article class="news-source"><div>${badge(assertionLabel(item.assertion_type),'quiet')} ${item.claim_state==='DISPUTED'?badge('AFIRMACIÓN EN DISPUTA','warn'):badge('ATRIBUCIÓN A LA FUENTE','quiet')}</div><h4>${escapeHTML(shortText(item.title||'Título no publicado',200))}</h4><p>${escapeHTML(shortText(item.summary||'Sin resumen registrado'))}</p><p class="small-muted">Publicado: ${item.published_at?timeLocal(item.published_at):'sin fecha confirmada'} · evento referido: ${item.event_at?timeLocal(item.event_at):'sin fecha confirmada'}.</p><p class="small-muted">Recibido: ${item.observed_at?timeLocal(item.observed_at):'no registrado'} · disponible al sistema: ${item.available_at?timeLocal(item.available_at):'no verificado'} · vence: ${item.expires_at?timeLocal(item.expires_at):'no informado'}.</p><p class="small-muted">Comprobación: ${escapeHTML(humanCode(item.verification?.status))} · verificación independiente por el sistema: ${yesNo(item.verification?.independently_verified_by_system)}${item.relationship?' · relación: '+escapeHTML(humanCode(item.relationship)):''}.</p><p>${link}</p></article>`;
 }).join('');
 const message=news.status==='NO_NEWS_CONFIGURED'?empty('No hay fuentes de noticias configuradas','Esta sección no simula noticias ni opiniones de analistas.'):empty('Sin noticias utilizables para este expediente','Puede no haber fuentes consultadas, faltar vigencia o no existir una relación comprobada con el partido.');
 return `<section class="detail-block"><h3>Noticias y analistas · fuentes registradas</h3><p><b>Estado:</b> ${escapeHTML(humanCode(news.status))} · fuentes: ${digits(news.source_count)}. Sin efecto automático sobre las probabilidades.</p>${cards||message}${items.length>8?`<p class="small-muted">Se muestran 8 de ${digits(items.length)} elementos registrados.</p>`:''}${(news.limitations||[]).length?`<p class="small-muted">${escapeHTML((news.limitations||[]).map(x=>shortText(x,600)).join(' · '))}</p>`:''}</section>`;
}
function detailView(a){
 const q=a.quality||{},f={...(a.fixture||{}),clock:q.clock||a.fixture?.clock},master=a.master||{},competition=a.competition_context||{},rules=competition.rules||{};
 const brainCards=['GOLES','FT','CORNERS'].map(k=>{const b=a.brains?.[k]||{},p=a.presentation?.[k];return p?marketCard({...p,model_validation:p.model_validation||b.model_validation||b.forecast?.model_validation,event_contract:p.event_contract||b.event_contract,event_type:p.event_type||b.event_type,secondary_under:p.secondary_under||b.secondary_under,clock:q.clock,quality_per_brain:q.per_brain}):'';}).join('');
 const table=(rows,heads)=>`<div class="tablewrap"><table class="data-table"><thead><tr>${heads.map(x=>`<th>${escapeHTML(x)}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>`;
 const windows=Object.entries(a.momentum||{}).filter(([w])=>['5','10','15'].includes(w));
 const momentumRows=windows.map(([w,x])=>`<tr><td><b>${escapeHTML(w)} min nominales</b><small>${escapeHTML(x.start_minute??'—')} → ${escapeHTML(x.end_minute??'—')} · ${escapeHTML(x.phase||'Fase desconocida')}</small><small>Exposición: ${digits(x.exposure_minutes??x.minute_span)} min</small></td><td>${badge(x.temporal_verified===true?'INTERVALO COMPROBADO':'INTERVALO SIN VALIDAR',x.temporal_verified===true?'accent':'warn')}<small>${escapeHTML((x.problems||[]).map(humanCode).join(' · ')||humanCode(x.reason))}</small><small>Mayor pausa de captura: ${ageLabel(x.maximum_observation_gap_seconds)}</small></td><td>${windowDelta(x,'home','shots_total')} / ${windowDelta(x,'away','shots_total')}</td><td>${windowDelta(x,'home','shots_on')} / ${windowDelta(x,'away','shots_on')}</td><td>${windowDelta(x,'home','corners')} / ${windowDelta(x,'away','corners')}</td><td>${escapeHTML(humanCode(x.calm_certification))}<small>Cambios de carga: ${digits(x.payload_change_count)}</small><small>Hora de origen verificada: ${yesNo(x.upstream_timestamp_verified)}</small></td></tr>`).join('');
 const healthRows=['GOLES','FT','CORNERS'].map(k=>{const h=q.per_brain?.[k]||{},r=a.coverage_matrix?.[k]||a.coverage?.per_brain?.[k]||{},b=a.brains?.[k]||{},mv=b.model_validation||b.forecast?.model_validation||r.model_validation||{};return `<tr><td>${escapeHTML(brainNames[k])}</td><td>${badge(h.usable===true?'ENTRADAS UTILIZABLES':h.usable===false?'ENTRADAS BLOQUEADAS':'SIN EVALUACIÓN',h.usable===true?'accent':h.usable===false?'err':'quiet')}<small>${escapeHTML((h.required_fields||r.required_fields||[]).map(x=>fieldNames[x]||x).join(' + '))}</small></td><td>${escapeHTML([...new Set([...(h.problems||[]),...(r.reasons||[])])].map(humanCode).join(' · ')||'Sin bloqueos registrados')}</td><td>${modelBadge(mv)}<small>Alcance de competición: ${yesNo(mv.competition_supported)} · calibración offline: ${yesNo(mv.calibrated??mv.calibrated_offline)}</small><small>${escapeHTML(mv.model_version||'Sin versión')} · artefacto ${escapeHTML(mv.artifact_id||'no suministrado')}</small></td></tr>`;}).join('');
 const fields=Object.entries(q.field_health||{}).map(([field,x])=>`<tr><td>${escapeHTML(fieldNames[field]||field)}</td><td>${yesNo(x.bilateral)}</td><td>${yesNo(x.usable)}</td><td>${escapeHTML((x.problems||[]).map(humanCode).join(' · ')||'Sin conflictos registrados')}</td></tr>`).join('');
 const tactics=(a.tactics?.rows||[]).map(x=>`<tr><td>${escapeHTML(x.id)}</td><td>${escapeHTML(x.criterion)}</td><td>${escapeHTML(x.home)}</td><td>${escapeHTML(x.away)}</td><td>${badge(x.quality||'ND',x.quality==='R'?'accent':'quiet')}</td></tr>`).join('');
 const review=a.openai||{},answer=review.detail?.answer||{};
 const ai=review.status==='SUCCESS'&&review.valid_for_current_snapshot?`<p><strong>Dictamen:</strong> ${escapeHTML(answer.status)} · ${escapeHTML(answer.focus_brain)}</p><p>${escapeHTML(answer.explanation)}</p><p><strong>Comprobación:</strong> ${escapeHTML(answer.check)}</p>`:`<p>Estado: ${escapeHTML(labels[review.status]||review.status||'Sin revisión')}. Una revisión anterior no reemplaza la evidencia vigente.</p>`;
 const prematch=a.research||{},ctx=a.evidence_context||{},ev=ctx.events||{},timeline=(ev.timeline||[]).slice(-12);
 const eventRows=timeline.map(x=>`<tr><td>${escapeHTML(x.minute)}'</td><td>${escapeHTML(x.side==='home'?'LOCAL':x.side==='away'?'VISITANTE':'SIN EQUIPO')}</td><td>${escapeHTML(x.kind)}</td><td>${escapeHTML(x.detail)}</td></tr>`).join('');
 const profileRate=p=>!p||!p.sample?'Muestra insuficiente':`${digits(p.sample)} juegos · ${digits(p.wins)}V ${digits(p.draws)}E ${digits(p.losses)}D · ${shortNum(p.goals_for_per_game)} GF / ${shortNum(p.goals_against_per_game)} GC`;
 const teamresearch=Object.entries(prematch.teams||{}).map(([side,t])=>{const prof=t.profile||{};return `<div class="service-box"><small>${side==='home'?'LOCAL':'VISITANTE'} · partidos antes del inicio</small><strong>${digits(t.actual_sample)} partidos válidos</strong><p>Últimos 5: ${profileRate(prof.last_5)}</p><p>Últimos 10: ${profileRate(prof.last_10)}</p><p>Últimos 20: ${profileRate(prof.last_20)}</p><p>${side==='home'?'Como local':'Como visitante'}: ${profileRate(prof.venue_split)}</p><p>Historial descriptivo. No demuestra entrenamiento de toda la liga ni calibración LIVE.</p></div>`;}).join('');
 const sourceLink=typeof rules.source==='string'&&/^https:\/\//i.test(rules.source)?`<a href="${escapeHTML(rules.source)}" target="_blank" rel="noopener noreferrer">Reglamento de la edición documentada ↗</a>`:'Sin fuente reglamentaria para esta edición';
 return `<div class="detail-score">${matchHeader(f)}</div><div class="detail-facts">${detailValue('Calidad DataTruth',humanCode(q.state))}${detailValue('Antigüedad de estadísticas',ageLabel(q.stats_age_seconds))}${detailValue('Minuto de estadísticas',q.stats_sample_minute??'No disponible')}${detailValue('Desfase estadística / reloj',q.stats_clock_gap_minutes===null||q.stats_clock_gap_minutes===undefined?'No verificable':q.stats_clock_gap_minutes+' min')}${detailValue('Reloj utilizable',yesNo(q.clock?.usable))}${detailValue('Fase y minuto observado',clockLabel(f))}${detailValue('Añadido comunicado',q.clock?.reported_added_minutes===null||q.clock?.reported_added_minutes===undefined?'No publicado':q.clock.reported_added_minutes+"'")}${detailValue('Semántica del añadido',humanCode(q.clock?.extra_semantics))}</div>
 <section class="detail-block"><h3>Calidad por cerebro y campo</h3><p>Un contador corregido bloquea las especialidades que dependen de ese campo. Los problemas globales de reloj o marcador afectan a todas.</p>${table(healthRows,['Cerebro','Entradas','Bloqueos','Modelo y alcance'])}<p><b>Bloqueos globales:</b> ${escapeHTML((q.global_problems||[]).map(humanCode).join(' · ')||'Ninguno registrado')}.</p>${fields?`<details><summary>Disponibilidad y conflictos por campo</summary>${table(fields,['Campo','Bilateral','Utilizable','Problemas'])}</details>`:''}</section>
 <section class="detail-block"><h3>Pronósticos por especialidad · cuotas de referencia</h3><p>FT principal evalúa que no haya más goles. El UNDER secundario puede acertar aunque ese evento principal falle. Cada uno tiene contrato y probabilidad propios.</p>${brainCards||empty('Sin presentación disponible','El motor debe proporcionar el contrato y la evidencia del pronóstico.')}</section>
 <section class="detail-block"><h3>MasterDecisionAI · decisión actual</h3><div class="decision-notice"><strong>${escapeHTML(master.official_status||'NO BET')} · ${master.can_publish===true?'PUBLICABLE':'NO PUBLICABLE'}</strong><p><b>Candidato:</b> ${escapeHTML(master.candidate_review?.status||'Sin candidato fuerte')}</p><p><b>Última comprobación:</b> ${escapeHTML(master.recheck_resolution?.master_response||'No solicitada')} · ${escapeHTML(master.recheck_resolution?.verification_source||'')}</p>${(master.reason_codes||[]).map(k=>`<p>${escapeHTML(humanCode(k))}</p>`).join('')}</div></section>
 <section class="detail-block"><h3>Memoria temporal: exposición y campos verificados</h3>${momentumRows?table(momentumRows,['Ventana y exposición real','Estado temporal','Δ remates L / V','Δ a puerta L / V','Δ córners L / V','Frescura de carga']):empty('Sin comparaciones temporales','Se requieren capturas en intervalos verificables.')}<p class="small-muted">La exposición usa minutos del reloj del partido, no tiempo efectivo con balón en juego. El añadido comunicado se conserva sin sumarlo dos veces. Una carga distinta no certifica la hora de actualización de cada campo.</p><details><summary>Intervalos, identificadores y procedencia de las capturas</summary><pre class="json-preview">${safeJson(a.momentum||{})}</pre></details></section>
 <section class="detail-block"><h3>Competición, fase y reglamento</h3><div class="detail-facts">${detailValue('Ámbito',competition.scope_key||'ID / temporada no verificados')}${detailValue('Categoría',humanCode(competition.tier)+' · '+humanCode(competition.gender)+' · '+humanCode(competition.category))}${detailValue('Fase',phaseNames[competition.phase]||humanCode(competition.phase))}${detailValue('Ida / vuelta',competition.leg??'No verificado')}${detailValue('Sede neutral',yesNo(competition.venue?.neutral))}${detailValue('Marcador agregado',competition.aggregate_score?JSON.stringify(competition.aggregate_score):'No verificado')}${detailValue('Reglas de la edición',humanCode(rules.status))}${detailValue('Horizonte analítico',horizonLabel(competition.decision_horizon))}</div><p>Contexto pendiente: ${escapeHTML((competition.missing_context||[]).map(humanCode).join(' · ')||'No informado')}.</p><p>${sourceLink}</p><p class="small-muted">El contexto de competición es descriptivo. No se asigna un multiplicador de goles o córners por continente.</p><details><summary>Reglas y procedencia estructuradas</summary><pre class="json-preview">${safeJson(competition)}</pre></details></section>
 ${newsEvidenceBlock(a.news_evidence||ctx.news)}
 <section class="detail-block"><h3>OpenAI · revisión vinculada al instante</h3>${ai}</section>
 <section class="detail-block"><h3>Comparador táctico · ${digits(a.tactics?.covered)} de 23 criterios disponibles</h3>${!a.tactics?.temporal_evidence_usable?'<p class="small-muted">La fotografía táctica se conserva como observación; no está certificada como evidencia LIVE vigente.</p>':''}${table(tactics,['#','Criterio','Local','Visitante','Evidencia'])}<p class="small-muted">R = real, E = proxy, ND = sin datos. No se asignan valores a campos ausentes.</p></section>
 <section class="detail-block"><h3>Eventos decisivos · evidencia contextual</h3><p><strong>Estado:</strong> ${escapeHTML(ev.status||'NO CONSULTADO')} · <strong>Fuente:</strong> ${escapeHTML(ev.source||'Sin fuente')} · <strong>capturado:</strong> ${timeLocal(ev.captured_at)} · <strong>minuto observado:</strong> ${escapeHTML(ev.fixture_minute_at_capture??'No verificado')}.</p><p class="small-muted">Los minutos de eventos no certifican una hora de origen. La ausencia de eventos publicados no demuestra que no ocurrieron.</p>${eventRows?table(eventRows,['Minuto','Equipo','Evento comunicado','Detalle']):empty('Sin eventos confirmados','Puede faltar cobertura, una consulta o evidencia vigente.')}${(ctx.hypotheses||[]).map(h=>`<p><b>Hipótesis contextual:</b> ${escapeHTML(h.topic)} · ${escapeHTML(h.interpretation)}</p>`).join('')}${(ctx.warnings||[]).map(chip).join('')}<details><summary>Contexto estructurado</summary><pre class="json-preview">${safeJson(ctx)}</pre></details></section>
 <section class="detail-block"><h3>Investigación 5/10/20 y predictor externo</h3>${teamresearch?`<div class="service-grid">${teamresearch}</div>`:empty('Sin investigación prepartido profunda','Se activa cuando una candidatura justifica la consulta.')}<details><summary>Expediente histórico y procedencia</summary><pre class="json-preview">${safeJson(prematch)}</pre></details></section>
 <section class="detail-block"><h3>SCOUT · prioridad exploratoria</h3><p>La prioridad de investigación no es una probabilidad ni una señal calibrada.</p><pre class="json-preview">${safeJson(a.scout||{})}</pre></section>
 <section class="detail-block"><h3>Auditoría y Replay</h3><button class="action-button" data-replay="${Number(a.fixture_id)||0}">Abrir cronología del partido ↗</button><div id="replayResult"></div></section>`;
}


const iconPaths = {
  home: '<path d="m3 11 9-8 9 8M5 10v10h5v-6h4v6h5V10"/>',
  live: '<circle cx="12" cy="12" r="1.8"/><path d="M8 8a6 6 0 0 0 0 8m8-8a6 6 0 0 1 0 8M5 5a10 10 0 0 0 0 14M19 5a10 10 0 0 1 0 14"/>',
  ball: '<circle cx="12" cy="12" r="9"/><path d="m12 8 4 3-1.5 4.5h-5L8 11zM12 8V3m4 8 4.5-2m-6 6.5 3 3.5m-8-3.5-3 3.5M8 11 3.5 9"/>',
  ft: '<rect x="2.5" y="5" width="19" height="14" rx="2"/><path d="M7 15V9h4M7 12h3m3-3h5m-2.5 0v6"/>',
  flag: '<path d="M5 21h8M8 20V3l12 5-12 5"/>',
  crown: '<path d="m3 5 5 5 4-6 4 6 5-5-2 12H5zM6 21h12"/>',
  spark: '<path d="M12 2v4m0 12v4M2 12h4m12 0h4M5 5l3 3m8 8 3 3m0-14-3 3m-8 8-3 3"/><path d="m12 6 1.7 4.3L18 12l-4.3 1.7L12 18l-1.7-4.3L6 12l4.3-1.7z"/>',
  chart: '<path d="M4 20h17M6 17v-5m5 5V8m5 9V5m4 12V2"/>',
  recovery: '<path d="M4 11a8 8 0 1 1 2.3 6M4 6v5h5m3-4v5l3 2"/>',
  flask: '<path d="M9 3h6m-5 0v7l-6 9a1 1 0 0 0 1 2h14a1 1 0 0 0 1-2l-6-9V3M7 15h10"/>',
  activity: '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
  settings: '<path d="m9 3-.7 2.8-2 .9-2.5-.9L2.5 8l1.8 2v3.6l-1.8 2 1.3 2.2 2.7-.8 2 .9.7 2.8h3l.9-2.8 2.3-1 2.6 1 1.5-2.3-1.8-2.3v-2.6l1.8-2.2-1.5-2.3-2.6 1-2.3-1-.8-2.9z"/><circle cx="10.9" cy="12" r="3"/>',
  refresh: '<path d="M20 7v5h-5M4 17v-5h5m-4.1-2a7.5 7.5 0 0 1 12-3L20 10M4 14l3.1 3A7.5 7.5 0 0 0 19 14"/>',
  menu: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M5.6 8h1M5.6 12h1"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  search: '<circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/>',
  target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
  stack: '<path d="m2 8 10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18m-13 4h2m4 0h2m-8 3h2"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
  shield: '<path d="m12 2 8 4v6c0 4-4 7.5-8 10-4-2.5-8-6-8-10V6zM8 12l3 3 5-5"/>',
  camera: '<path d="M3 7h5l2-3h4l2 3h5v13H3z"/><circle cx="12" cy="13" r="3.5"/>',
  check: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  fail: '<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6m0-6-6 6"/>',
  alert: '<path d="M12 3 2 21h20zM12 9v5m0 3h.01"/>',
  file: '<path d="M5 3h10l4 4v14H5zM14 3v5h5M8 12h8m-8 4h6"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19m0-14-1.5 1.5m-11 11L5 19"/>',
  database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
  arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
};
const icon = name => iconPaths[name]
  ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+iconPaths[name]+'</svg>'
  : '';
const card = (title, contents, symbol = '', extra = '') =>
  '<section class="glass '+extra+'"><header class="card-heading">'+icon(symbol)+'<h2>'+escapeHTML(title)+'</h2></header>'+contents+'</section>';
const dataTable = (headings, rows, label = '') =>
  '<div class="tablewrap" tabindex="0" role="region" aria-label="'+escapeHTML(label || 'Tabla de '+headings[0])+'"><table class="data-table"><thead><tr>'+
  headings.map(t => '<th scope="col">'+escapeHTML(t)+'</th>').join('')+'</tr></thead><tbody>'+
  rows.map(row => '<tr>'+row.map(cell => '<td>'+cell+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
const metricCard = (label, value, symbol, detail='', tone='') =>
  '<div class="glass metric-card '+tone+'">'+icon(symbol)+'<div><span>'+escapeHTML(label)+'</span><strong>'+escapeHTML(value)+'</strong>'+
  (detail?'<small>'+escapeHTML(detail)+'</small>':'')+'</div></div>';
const quiet = text => '<p class="quiet-text">'+escapeHTML(text)+'</p>';
const small = text => '<small>'+escapeHTML(text)+'</small>';
const pair = (label,value) => '<div><dt>'+escapeHTML(label)+'</dt><dd>'+escapeHTML(value)+'</dd></div>';
const noData = (title, description='') => empty(title,description);
const namedMatch = (a={}) => [a.fixture?.home,a.fixture?.away].filter(Boolean).join(' – ') || ('Partido '+(a.fixture_id??'sin identificar'));
const shortDate = timestamp => {
  const d=new Date(timestamp || 'invalid');
  return Number.isFinite(d.getTime()) ? new Intl.DateTimeFormat('es-BO',{timeZone:'America/La_Paz',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(d) : '—';
};
const livePhases = new Set(['1H','2H','HT','LIVE','ET','BT','P']);
const supportedBrains = ['GOLES','FT','CORNERS'];
const shortBrains = {GOLES:'GOLES',FT:'FT',CORNERS:'CÓRNERS'};
const selectedMatches = {};
let headerStatus = null, activeLedger = null, sysHealth = null, publicConfig = null, calibration = null;
let diagnostic = null, diagnosticError = '', diagnosticBusy = false, diagPeriod = 'all';
let searchLive = {country:'',league:'',brain:'all',status:'all',fresh:'all',query:''};
let resultTab = 'actual', labModel = '', focusedReview = '';
let observations = null, visibleCoverage = false, focusedOpenAIMatch = null;

function bookmakerPrice(quote={}) {
  const value=quote.odds??quote.price;
  return Number.isFinite(value)&&value>1 ? value.toFixed(2) : '—';
}
function matchButton(id,label='Expediente') {
  return Number.isSafeInteger(Number(id))&&Number(id)>0
    ? '<button type="button" class="soft-button tiny" data-fixture="'+Number(id)+'" aria-label="'+escapeHTML(label+' del partido '+id)+'">'+escapeHTML(label)+' '+icon('arrow')+'</button>'
    : '';
}
function preferredMatch() {
  const list=dashboard?.matches||[];
  const ids=[dashboard?.top_candidates?.[0]?.fixture_id,dashboard?.research_pending?.[0]?.fixture_id];
  return ids.map(id=>list.find(a=>a.fixture_id===id)).find(Boolean) || list.find(a=>a.master?.candidate_review?.strong_brains?.length) || list[0];
}
function liveCount(dashboard) {
  return Number.isFinite(dashboard?.scan?.discovered) ? dashboard.scan.discovered : null;
}
function renderHome() {
  const d=dashboard, match=preferredMatch(), master=match?.master;
  const known=d?.health;
  const active=Array.isArray(activeLedger?.events)&&activeLedger.truncated!==true
    ? activeLedger.events.filter(r=>r.status==='PENDING'&&['OPEN','CORRECTION_REVIEW'].includes(r.tracking_state)).length : null;
  const title=d?.mode==='demo'?'Partidos DEMO':'Partidos LIVE';
  const data=d?.last_cycle?timeLocal(d.last_cycle):'Sin escaneo';
  const metrics='<div class="home-metrics">'+[
    metricCard(title,digits(liveCount(d)),'live','Partidos descubiertos'),
    metricCard('En investigación',digits(known?.active_enrichments),'search','Tareas activas'),
    metricCard('Pronósticos activos',digits(active),'target','Contratos SHADOW'),
    metricCard('Último escaneo',shortDate(d?.last_cycle),'stack', data==='Sin escaneo'?data:'Hora Bolivia'),
  ].join('')+'</div>';
  const candidate=master?.candidate_review;
  const current=match ? dataTable(['Partido','Decisión','Estado'],[[
    '<b>'+escapeHTML(namedMatch(match))+'</b>'+small(match.fixture?.league??'—'),
    badge(master?.official_status==='NO_BET'?'Sin señal oficial':humanCode(master?.official_status),'accent'),
    badge(candidateStageText[candidate?.status]||humanCode(candidate?.status||'OBSERVE'),'quiet')
  ]], 'Decisión vigente de Master')+quiet(humanCode(master?.official_reason||master?.reason_codes?.[0]))+
    '<div class="card-actions"><button class="soft-button" data-view="master" data-master-pick="'+Number(match.fixture_id)+'">Abrir decisión</button>'+matchButton(match.fixture_id)+'</div>'
    : noData(d?'Sin decisión disponible':'Conectando con el motor')+'<div class="card-actions"><button class="soft-button" data-view="envivo">Ver oportunidades</button></div>';
  const upcoming=(d?.matches||[]).filter(a=>['NS','TBD'].includes(a.fixture?.period)&&Date.parse(a.fixture?.kickoff)>Date.now())
    .sort((a,b)=>Date.parse(a.fixture.kickoff)-Date.parse(b.fixture.kickoff)).slice(0,6);
  const upcomingBody=upcoming.length ? dataTable(['Hora Bolivia','Partido','Competición'],upcoming.map(a=>[
    escapeHTML(timeLocal(a.fixture.kickoff)),escapeHTML(namedMatch(a)),escapeHTML(a.fixture.league)
  ]),'Próximos encuentros') : noData('Sin encuentros programados disponibles','La captura local todavía no contiene horarios futuros.');
  return metrics+'<div class="home-stack">'+card('Decisión de Master',current,'crown')+
    card('Próximos encuentros',upcomingBody,'calendar')+'</div>';
}
function scannerItems() {
  const items=new Map((dashboard?.matches||[]).filter(a=>dashboard.mode==='demo'||livePhases.has(a.fixture?.period)).map(a=>[a.fixture_id,a]));
  const rows=(scanner?.rows||[]).filter(r=>livePhases.has(r.phase));
  const planner=new Map(rows.map(r=>[r.fixture_id,r]));
  for(const r of rows){
    if(!items.has(r.fixture_id))items.set(r.fixture_id,{fixture_id:r.fixture_id,fixture:{country:r.country,league:r.league,minute:r.minute,period:r.phase},coverage:{status:r.coverage},quality:{}});
  }
  return [...items.values()].map(a=>{
    const r=planner.get(a.fixture_id);
    const states=Object.values(a.brains||{});
    const inReview=a.master?.candidate_review?.check_requested || a.master?.recheck_resolution?.verification_status==='PENDING';
    const state=inReview?'review':states.some(b=>b.state==='CANDIDATE')?'candidate':states.length?'observe':r?.selected?'scheduled':'waiting';
    const received=Date.parse(a.data_provenance?.stats_received_at);
    const elapsed=(Date.now()-received)/1000;
    const seconds=Number.isFinite(elapsed)&&elapsed>=0?elapsed:(a.quality?.stats_age_seconds??r?.data_age_seconds);
    const freshness=seconds==null?'unknown':(seconds<=120&&a.data_provenance?.source_fresh===true?'fresh':'stale');
    return {a,r,state,seconds,freshness};
  });
}
const scannerStates = {all:'Todos',candidate:'Candidatura',review:'En comprobación',observe:'Observación',scheduled:'En cola',waiting:'Datos pendientes'};
const scanFreshness = {all:'Toda frescura',fresh:'Vigentes',stale:'Por verificar',unknown:'Sin captura'};
const optionsFor = (pairs,selected) => pairs.map(([value,label])=>'<option value="'+escapeHTML(value)+'"'+(String(selected)===String(value)?' selected':'')+'>'+escapeHTML(label)+'</option>').join('');
const selectFor = (label,id,pairs,value) => '<label class="field">'+escapeHTML(label)+'<select id="'+id+'">'+optionsFor(pairs,value)+'</select></label>';
const orderedChoices = values => [...new Set(values.filter(x=>typeof x==='string'&&x))].sort((a,b)=>a.localeCompare(b,'es'));
function renderScanner() {
  const items=scannerItems();
  const country=orderedChoices([...items.map(x=>x.a.fixture?.country),searchLive.country]);
  const league=orderedChoices([...items.filter(x=>!searchLive.country||x.a.fixture?.country===searchLive.country).map(x=>x.a.fixture?.league),searchLive.league]);
  const matching=items.filter(({a,state,freshness})=>{
    const f=a.fixture||{}, b=searchLive.brain;
    return (!searchLive.country||searchLive.country===f.country) && (!searchLive.league||searchLive.league===f.league) &&
      (b==='all'||a.quality?.per_brain?.[b]?.usable===true||a.brains?.[b]?.state==='CANDIDATE') && (searchLive.status==='all'||state===searchLive.status) &&
      (searchLive.fresh==='all'||freshness===searchLive.fresh) &&
      (!searchLive.query||[namedMatch(a),f.country,f.league,a.fixture_id].join(' ').toLocaleLowerCase('es').includes(searchLive.query.toLocaleLowerCase('es')));
  });
  const controls='<div class="glass control-grid">'+[
    selectFor('País','scanCountry',[['','Todos los países'],...country.map(x=>[x,x])],searchLive.country),
    selectFor('Competición','scanLeague',[['','Todas las competiciones'],...league.map(x=>[x,x])],searchLive.league),
    selectFor('Cerebro','scanBrain',[['all','Todos'],...supportedBrains.map(b=>[b,shortBrains[b]])],searchLive.brain),
    selectFor('Estado','scanState',Object.entries(scannerStates),searchLive.status),
    selectFor('Frescura','scanFresh',Object.entries(scanFreshness),searchLive.fresh),
    '<label class="field">Encuentro<input id="scanQuery" type="search" placeholder="Buscar equipo o ID" value="'+escapeHTML(searchLive.query)+'"></label>',
  ].join('')+'</div>';
  const rows=matching.slice(0,150).map(({a,r,state,seconds,freshness})=>{
    const f=a.fixture||{}, sc=f.score||{};
    const quality=searchLive.brain==='all'?a.quality?.state:(a.quality?.per_brain?.[searchLive.brain]?.state||a.quality?.state);
    return [
      '<span class="league-label">'+safeImage(f.league_flag,'')+escapeHTML(f.league??'—')+'</span>'+small(f.country??'País sin verificar'),
      '<div class="teams-line">'+safeImage(f.home_logo,'')+'<b>'+escapeHTML(namedMatch(a))+'</b>'+safeImage(f.away_logo,'')+'</div>',
      escapeHTML(Number.isFinite(f.minute)?f.minute+'′':f.period??'—')+small(Number.isFinite(sc.home)&&Number.isFinite(sc.away)?sc.home+' – '+sc.away:'Marcador sin verificar'),
      badge(humanCode(a.coverage?.status??'NOT_CHECKED'),a.coverage?.status==='ELIGIBLE'?'ok':'quiet')+small(quality?humanCode(quality):'Calidad sin comprobar'),
      escapeHTML(a.data_provenance?.stats_received_at?shortDate(a.data_provenance.stats_received_at):ageLabel(seconds))+small(scanFreshness[freshness]),
      badge(scannerStates[state],state==='candidate'?'ok':state==='review'?'warn':'quiet')+(r?.status?small(humanCode(r.status)):''),
      matchButton(a.fixture_id,'Ver'),
    ];
  });
  const summary='<div class="meta-line">'+escapeHTML(matching.length+' de '+items.length+' encuentros · '+(dashboard?.last_cycle?'Corte '+timeLocal(dashboard.last_cycle):'Esperando primer escaneo'))+'</div>';
  return controls+card('Encuentros en seguimiento',summary+(rows.length?dataTable(['Liga','Encuentro','Reloj','Cobertura','Captura','Estado','Detalle'],rows,'Escáner mundial') : noData('Sin encuentros para este filtro','Se muestran los encuentros publicados por el motor.')),'live');
}
function selectMatch(key, list) {
  return list.find(a=>String(a.fixture_id)===String(selectedMatches[key])) || list[0] || null;
}
function matchPicker(key, list, a) {
  return '<div class="fixture-picker"><label class="field">Encuentro seleccionado<select data-match-picker="'+key+'">'+optionsFor(list.map(item=>{
    const b=item.brains?.[key];
    return [item.fixture_id,namedMatch(item)+(b?.state==='CANDIDATE'?' · Candidatura':'')];
  }),a?.fixture_id)+'</select></label>'+matchButton(a?.fixture_id)+'</div>';
}
function scoreBar(a) {
  const f=a?.fixture||{},score=f.score||{};
  const result=Number.isInteger(score.home)&&Number.isInteger(score.away)?score.home+' – '+score.away:'—';
  return '<div class="glass score-bar"><div class="score-caption"><span>ANÁLISIS DEL ENCUENTRO</span>'+small(f.league??'Competición sin verificar')+'</div>'+
    fixtureTeam(f.home,f.home_logo,'home')+'<div class="score-figure">'+badge(Number.isFinite(f.minute)?f.minute+'′':f.period??'—','accent')+
    '<strong>'+escapeHTML(result)+'</strong></div>'+fixtureTeam(f.away,f.away_logo,'away')+
    '<div class="score-mode">'+badge(f.demo?'DEMO':'SHADOW',f.demo?'quiet':'ok')+'</div></div>';
}
function brainTabs(active) {
  const views={GOLES:'goles',FT:'ft',CORNERS:'corners'};
  return '<nav class="segment-row brain-tabs" aria-label="Especialidades">'+supportedBrains.map(b=>
    '<a href="#'+views[b]+'" data-view="'+views[b]+'"'+(b===active?' class="active" aria-current="page"':'')+'>'+shortBrains[b]+'</a>'
  ).join('')+'</nav>';
}
function renderBrain(name) {
  const matches=(dashboard?.matches||[]).filter(a=>a.brains?.[name]&&(a.coverage?.eligible||a.fixture?.demo));
  matches.sort((a,b)=>Number(b.brains[name].state==='CANDIDATE')-Number(a.brains[name].state==='CANDIDATE')||
    (b.brains[name].research_priority??0)-(a.brains[name].research_priority??0));
  const a=selectMatch(name,matches);
  if(!a)return card(shortBrains[name],noData('Sin expediente disponible','El motor publicará aquí las observaciones y candidaturas de este cerebro.'),'search');
  return matchPicker(name,matches,a)+scoreBar(a)+brainTabs(name)+
    (name==='GOLES'?goalsView(a):name==='FT'?ftView(a):cornersView(a));
}

const wallpapers = {
  itachi:{name:'Itachi Uchiha · Luna roja',file:'itachi-luna-roja-cinematica.png',anchor:'right'},
  kakashi:{name:'Kakashi · Tormenta eléctrica',file:'kakashi-tormenta-electrica-konoha.png',anchor:'right'},
  estadio:{name:'Estadio futurista',file:'estadio-futurista-balon-trofeo.png',anchor:'center'},
  samurai:{name:'Samurái cibernético',file:'samurai-cibernetico-luna-neon.png',anchor:'right'},
  cuervo:{name:'Guardián cuervo',file:'guardian-cuervo-ruinas-carmesi.png',anchor:'left'},
  itachi_ref:{name:'Itachi · Referencia original',file:'itachi-luna-roja-referencia-usuario.jpg',anchor:'right'},
  one_piece:{name:'One Piece · Guerreros Futboleros',file:'one-piece-guerreros.png',anchor:'right'},
  black_clover:{name:'Black Clover · Asta y Yuno',file:'black-clover-guerreros.png',anchor:'right'},
  levi:{name:'Attack on Titan · Levi y su escuadrón',file:'levi-escuadron-guerreros.png',anchor:'right'},
  messi_cristiano:{name:'Messi y Cristiano · Guerreros de La Bombonera',file:'messi-cristiano-guerreros-boca.png',anchor:'right'},
  bombonera:{name:'La Bombonera · Noche épica',file:'bombonera-nocturna-epica.png',anchor:'center'},
};
const defaultAppearance={wallpaper:'kakashi',brightness:100,transparency:28,fit:'cover',mode:'executive',collapsed:null};
let appearance={...defaultAppearance},appearancePreview='', wallpaperRequest=0, currentWallpaper='', requestedWallpaper='';
const makeRange=(value,min,max,fallback)=>Number.isFinite(value)?Math.round(Math.max(min,Math.min(max,value))):fallback;
function loadLocal(key,fallback={}) {
  try { return JSON.parse(localStorage.getItem(key)||'null')??fallback; }
  catch (_) { return fallback; }
}
function saveLocal(key,value) {
  try { localStorage.setItem(key,JSON.stringify(value)); }
  catch (_) { /* Browsing contexts can disable persistence. */ }
}
function loadAppearance() {
  const saved=loadLocal('je.nexus.appearance');
  let previous='';
  try { previous=localStorage.getItem('je_next_wallpaper')||''; }catch(_){}
  return {
    wallpaper:Object.hasOwn(wallpapers,saved.wallpaper)?saved.wallpaper:Object.hasOwn(wallpapers,previous)?previous:defaultAppearance.wallpaper,
    brightness:makeRange(saved.brightness,45,145,100),
    transparency:makeRange(saved.transparency,8,38,28),
    fit:saved.fit==='contain'?'contain':'cover',
    mode:['executive','cinema','analyst'].includes(saved.mode)?saved.mode:'executive',
    collapsed:typeof saved.collapsed==='boolean'?saved.collapsed:null,
  };
}
function applyAppearance() {
  const root=document.documentElement, layer=$('#wallpaper');
  const collapsed=appearance.collapsed??window.matchMedia('(max-width: 780px)').matches;
  root.dataset.nav=collapsed?'collapsed':'expanded';
  root.dataset.appearance=appearance.mode;
  $('#collapseNav').setAttribute('aria-expanded',String(!collapsed));
  $('#collapseNav').setAttribute('aria-label',collapsed?'Expandir menú':'Plegar menú');
  root.style.setProperty('--panel-opacity',((100-appearance.transparency)/100).toFixed(2));
  layer.style.filter=appearance.brightness===100?'none':'brightness('+appearance.brightness+'%)';
  layer.style.backgroundSize=appearance.fit;
  const picked=appearancePreview||appearance.wallpaper;
  if(requestedWallpaper===picked)return;
  requestedWallpaper=picked;
  const request=++wallpaperRequest;
  if(currentWallpaper===picked)return;
  const w=wallpapers[picked], url='/assets/wallpapers/'+w.file;
  const img=new Image();
  img.onload=()=>{
    if(request!==wallpaperRequest)return;
    layer.style.backgroundImage='url("'+url+'")';
    layer.style.backgroundPosition=w.anchor+' center';
    layer.dataset.wallpaper=picked;
    currentWallpaper=picked;
  };
  img.onerror=()=>{if(request===wallpaperRequest){requestedWallpaper='';announce('No se pudo abrir el fondo seleccionado.');}};
  img.src=url;
}
function saveAppearance() {
  saveLocal('je.nexus.appearance',appearance);
  applyAppearance();
}
const periods=Object.keys(ledgerPeriodNames);
const resultDefault={period:'today',brain:'all',state:'all',event:'all',version:''};
let storedResults={};
function restoreResultFilters(tab) {
  const f=storedResults[tab]||{};
  ledgerPeriod=periods.includes(f.period)?f.period:tab==='archive'?'all':resultDefault.period;
  ledgerBrain=supportedBrains.includes(f.brain)?f.brain:'all';
  ledgerEvent=Object.hasOwn(eventNames,f.event)?f.event:'all';
  ledgerState=['WON','LOST','PENDING','VOID'].includes(f.state)?f.state:'all';
  ledgerVersion=typeof f.version==='string'&&/^[A-Za-z0-9][A-Za-z0-9._+-]{0,95}$/.test(f.version)?f.version:'';
}
function saveResultFilters() {
  storedResults[resultTab]={period:ledgerPeriod,brain:ledgerBrain,state:ledgerState,event:ledgerEvent,version:ledgerVersion};
  saveLocal('je.nexus.results',storedResults);
}
function archiveScope() {return view==='ledger'||resultTab==='archive';}
function ledgerPath() {
  const archive=archiveScope();
  return '/api/event-ledger?limit='+(archive?100:250)+'&brain='+encodeURIComponent(ledgerBrain)+'&event_type='+encodeURIComponent(ledgerEvent)+
    '&state='+encodeURIComponent(ledgerState)+'&period='+encodeURIComponent(ledgerPeriod)+'&cohort='+(archive?'archive':'current')+
    (ledgerVersion?'&version='+encodeURIComponent(ledgerVersion):'');
}
const inflight=new Map();
async function get(path) {
  if(inflight.has(path))return inflight.get(path);
  const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),12000);
  const request=fetch(path,{cache:'no-store',signal:controller.signal}).then(response=>{
    if(!response.ok)throw Error('HTTP '+response.status);
    return response.json();
  }).finally(()=>{clearTimeout(timer);inflight.delete(path);});
  inflight.set(path,request);
  return request;
}
async function loadReport(name,path) {
  try {
    const response=await get(path);
    delete sectionErrors[name];
    return response;
  } catch(error) {
    sectionErrors[name]=error.message;
    return null;
  }
}
async function loadLedgerData() {
  const request=++ledgerRequestSequence, path=ledgerPath();
  const result=await loadReport('ledger',path);
  if(result&&request===ledgerRequestSequence&&path===ledgerPath()){
    eventLedger=result;
  }
}
async function loadOverview(version='') {
  const result=await loadReport('overview','/api/analysis/overview'+(version?'?version='+encodeURIComponent(version):''));
  if(result&&!(view==='resultados_v3'&&ledgerVersion!==version))next32Overview=result;
}
const activeViews=new Set(['inicio','envivo','goles','ft','corners','master']);
let dashboardReceipt=0;
async function liveData(viewKey) {
  if(Date.now()-dashboardReceipt>7000){
    const d=await loadReport('dashboard','/api/dashboard');
    if(d){dashboard=d;dashboardReceipt=Date.now();}
  }
  const supporting=[];
  if(viewKey==='envivo')supporting.push(loadReport('scanner','/api/scanner').then(x=>{if(x)scanner=x;}));
  if(['inicio','goles','ft','corners'].includes(viewKey)){
    supporting.push(loadReport('active','/api/event-ledger?limit=250&state=PENDING&cohort=current').then(x=>{if(x)activeLedger=x;}));
  }
  await Promise.all(supporting);
}
async function loadHealth() {
  const health=await loadReport('health','/api/health');
  if(health)sysHealth=health;
}
async function loadReadiness() {
  const result=await loadReport('readiness','/api/readiness');
  if(result)readiness=result;
}
async function loadViewData(v) {
  if(activeViews.has(v))return liveData(v);
  if(v==='ledger')return loadLedgerData();
  if(v==='resultados_v3'){
    if(resultTab==='legacy'){
      const path='/api/results?limit=200&brain='+resultBrain+'&state='+resultState+'&period='+resultPeriod;
      const [r,s]=await Promise.all([loadReport('legacy',path),loadReport('daily-summary','/api/results/daily-summary')]);
      if(r&&path==='/api/results?limit=200&brain='+resultBrain+'&state='+resultState+'&period='+resultPeriod)results=r;
      if(s)dailySummary=s;
      return;
    }
    const compare=!archiveScope()&&ledgerBrain==='all'&&ledgerEvent==='all'&&ledgerState==='all';
    return Promise.all([loadLedgerData(),compare?loadOverview(ledgerVersion):null]);
  }
  if(v==='openai'){
    await Promise.all([loadHealth(),loadReport('reviews','/api/reviews').then(x=>{if(x)reviews=x;})]);
    await loadReviewedMatch();
    return;
  }
  if(v==='recovery'){
    return Promise.all([RecoveryPanel.update(),loadReport('observations','/api/history?kind=observations&limit=18').then(x=>{if(x)observations=x;})]);
  }
  if(v==='laboratorio'){
    return Promise.all([loadOverview(),loadReadiness(),loadReport('calibration','/api/next22/calibration').then(x=>{if(x)calibration=x;})]);
  }
  if(v==='diagnostico'){
    return Promise.all([loadHealth(),loadReadiness(),syncDiagnostic()]);
  }
  if(v==='fondos'){
    return Promise.all([loadHealth(),loadReport('config','/api/config/public').then(x=>{if(x)publicConfig=x;})]);
  }
}
async function loadReviewedMatch() {
  const row=(reviews?.entries||[]).find(x=>String(x.id)===focusedReview)||reviews?.entries?.[0];
  focusedOpenAIMatch=null;
  if(Number.isSafeInteger(row?.fixture_id)){
    const match=await loadReport('review-fixture','/api/matches/'+row.fixture_id);
    const selected=(reviews?.entries||[]).find(x=>String(x.id)===focusedReview)||reviews?.entries?.[0];
    if(match&&selected?.id===row.id)focusedOpenAIMatch=match;
  }
}
const screens = {
  inicio:['Centro de mando','Monitoreo, investigación y decisiones del fútbol en tiempo real.',()=>visualHome()],
  envivo:['Escáner mundial','Encuentros en seguimiento, cobertura y vigencia de las capturas.',()=>renderScanner()],
  goles:['GOLES','Generación ofensiva, evidencia bilateral y estimación del siguiente gol.',()=>renderBrain('GOLES')],
  ft:['FT · Estabilidad','Comportamiento de ambos equipos y estabilidad hasta el final reglamentario.',()=>renderBrain('FT')],
  corners:['CÓRNERS · OVER FT','Ritmo reciente, total observado y líneas reglamentarias.',()=>renderBrain('CORNERS')],
  master:['MasterDecisionAI','De la captura y la investigación a la decisión registrada.',()=>renderMaster()],
  openai:['OpenAI · Auditor independiente','Vigencia, comprobaciones y consumo de las revisiones.',()=>renderOpenAI()],
  resultados_v3:['Historial de pronósticos','Contratos y cierres por periodo de entrada, cerebro y versión.',()=>resultNavigation()+
    (resultTab==='archive'?renderLedger():resultTab==='legacy'?sectionWarning('legacy')+renderResults():visualResults())],
  recovery:['RecoveryAI','Observación de descartes y evaluación de hipótesis en SHADOW.',()=>renderRecovery()],
  laboratorio:['Laboratorio · Calibración','Comparación de modelos, horizontes y resultados observados.',()=>renderLab()],
  diagnostico:['Total Intelligence Diagnostic','Controles operativos y expedientes reproducibles.',()=>renderDiagnostic()],
  fondos:['Configuración · Apariencia','Fondos cinematográficos y opciones de visualización.',()=>renderAppearance()],
};
let previousMarkup='', selectionSequence=0;
const screenScroll={};
function modeStatus() {
  const s=headerStatus||dashboard||{}, mode=s.mode?.toUpperCase();
  const worker=dashboard?.health?.worker_active??sysHealth?.worker_active??s.worker_active;
  const disconnected=!!sectionErrors.status&&!!sectionErrors.dashboard;
  const q=$('#modePill');
  q.textContent=mode||'Conectando';
  q.className='status-pill '+(mode==='LIVE'?'is-live':mode==='DEMO'?'is-demo':'');
  $('#shadowPill').hidden=!(s.official_signals_enabled===false||s.version?.includes('SHADOW'));
  $('#workerPill').textContent=disconnected?'Sin conexión local':worker===true?'Motor en ejecución':worker===false?'Motor detenido':'';
  $('#versionMark').textContent=s.version?'Interfaz 1.0 · '+s.version:'Interfaz Nexus Executive 1.0';
}
function headingMarkup() {
  const [title,description]=screens[view];
  const specializedIcon={master:'crown',openai:'spark',laboratorio:'flask'}[view];
  const mode=view==='envivo'?(dashboard?.mode||headerStatus?.mode)?.toUpperCase():'';
  return '<div class="view-title">'+(specializedIcon?icon(specializedIcon):'<span class="title-slash" aria-hidden="true"></span>')+
    '<h1>'+escapeHTML(title)+'</h1>'+(mode?badge(mode,mode==='LIVE'?'accent':'quiet'):'')+'</div><p>'+escapeHTML(description)+'</p>';
}
function paint({fresh=false}={}) {
  modeStatus();
  const container=$('#view');
  const heading=headingMarkup();
  if($('#viewHeading').innerHTML!==heading)$('#viewHeading').innerHTML=heading;
  const html=(activeViews.has(view)?sectionWarning('dashboard'):'')+screens[view][2]();
  if(!fresh&&html===previousMarkup)return;
  const open=fresh?[]:[...container.querySelectorAll('details')].map(el=>el.open);
  const active=document.activeElement, focusId=!fresh&&container.contains(active)?active.id:'';
  const cursor=active?.id==='scanQuery'?active.selectionStart:null;
  container.innerHTML=html;
  [...container.querySelectorAll('details')].forEach((el,i)=>{if(open[i])el.open=true;});
  if(focusId){
    const replacement=document.getElementById(focusId);
    replacement?.focus({preventScroll:true});
    if(cursor!=null&&replacement?.setSelectionRange)replacement.setSelectionRange(cursor,cursor);
  }
  if(view==='recovery')RecoveryPanel.paint();
  previousMarkup=html;
}
function routeFromHash() {
  const route=location.hash.slice(1);
  if(route==='ledger'||route==='resultados'){
    resultTab=route==='ledger'?'archive':'legacy';
    return 'resultados_v3';
  }
  if(route==='readiness')return 'diagnostico';
  return Object.hasOwn(screens,route)?route:'inicio';
}
async function navigate() {
  screenScroll[view]=window.scrollY;
  const sequence=++selectionSequence;
  const newView=routeFromHash();
  if(view==='fondos'&&newView!=='fondos'&&appearancePreview){
    appearancePreview='';
    applyAppearance();
  }
  if(newView==='resultados_v3')restoreResultFilters(resultTab);
  view=newView;
  $('#workspace').dataset.screen=view;
  document.querySelectorAll('#navigation [data-view]').forEach(a=>{
    if(a.dataset.view===view)a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current');
  });
  paint({fresh:true});
  window.scrollTo(0,screenScroll[view]||0);
  await loadViewData(view);
  if(sequence===selectionSequence)paint();
}
function go(route) {
  if(location.hash==='#'+route)return;
  location.hash=route;
}
function announce(message) {
  const notice=$('#notice');
  notice.textContent=message||'';
  notice.hidden=!message;
}
async function poll() {
  if(document.hidden||poll.running)return;
  poll.running=true;
  const current=view;
  try {
    const status=await loadReport('status','/api/status');
    if(status)headerStatus=status;
    await loadViewData(current);
    if(view===current)paint();
  } finally {poll.running=false;}
}
async function forceLiveRefresh() {
  const button=$('#refresh');
  if(button.disabled)return;
  button.disabled=true;
  announce('Solicitando actualización al motor…');
  try {
    const response=await fetch('/api/refresh',{method:'POST',cache:'no-store'});
    if(!response.ok)throw Error('HTTP '+response.status);
    const data=await response.json(), delay=data.retry_after_seconds;
    const explanations={STARTED:'Escaneo solicitado. El panel se actualizará con la próxima captura.',
      ALREADY_RUNNING:'Hay un escaneo en curso.',
      COOLDOWN:'El motor solicita esperar '+digits(delay)+' segundos para actualizar de nuevo.',
      LOCAL_REFRESHED:'Vista local actualizada.',
      NOT_LIVE:'Panel DEMO actualizado.',
      DEMO:'Panel DEMO actualizado.'};
    announce(explanations[data.status]||'Actualización local · '+humanCode(data.status));
    dashboardReceipt=0;
    await poll();
  } catch(error) {
    announce('No se pudo actualizar el panel · '+error.message);
  } finally {button.disabled=false;}
}
let diagnosticTimer=0;
async function syncDiagnostic() {
  const value=await loadReport('diagnostic','/api/diagnostic');
  if(value){
    diagnostic=value;
    diagnosticError='';
  } else diagnosticError='No se pudo consultar el generador. Puedes reintentar.';
  if(diagnostic?.status==='RUNNING'&&!diagnosticTimer){
    diagnosticTimer=setTimeout(async()=>{
      diagnosticTimer=0;
      await syncDiagnostic();
      if(view==='diagnostico')paint();
    },1400);
  }
}
async function generateDiagnostic() {
  if(diagnosticBusy||diagnostic?.status==='RUNNING')return;
  diagnosticError='';
  diagnosticBusy=true;
  paint();
  try {
    const response=await fetch('/api/diagnostic?period='+encodeURIComponent(diagPeriod),{
      method:'POST',headers:{'X-Jhonny-Report':'local'},cache:'no-store'
    });
    if(!response.ok)throw Error('HTTP '+response.status);
    diagnostic=await response.json();
    if(view==='diagnostico')paint();
    await syncDiagnostic();
  }catch(error){
    diagnosticError='No se pudo generar el informe · '+error.message;
  }finally{
    diagnosticBusy=false;
    if(view==='diagnostico')paint();
  }
}
function showModal(title,subtitle,body) {
  $('#modalTitle').textContent=title;
  $('#modalSub').textContent=subtitle;
  $('#modalBody').innerHTML=body;
  if(!$('#detail').open)$('#detail').showModal();
  $('#modalBody').scrollTop=0;
}
async function showFixture(id) {
  if(!Number.isSafeInteger(id)||id<1)return;
  const request=++fixtureDetailSequence;
  showModal('Expediente del partido','Partido #'+id,noData('Consultando evidencia local'));
  try {
    const a=await get('/api/matches/'+id);
    if(request!==fixtureDetailSequence||!$('#detail').open)return;
    showModal(namedMatch(a),[a.fixture?.league,clockLabel(a.fixture)].filter(Boolean).join(' · '),detailView(a));
  } catch(_) {
    if(request!==fixtureDetailSequence||!$('#detail').open)return;
    showModal('Expediente histórico','Partido #'+id,
      '<div id="replayResult">'+noData('Buscando la cronología conservada')+'</div>');
    await showReplay(id,request);
  }
}
async function showReplay(id,request=fixtureDetailSequence) {
  const target=$('#replayResult');
  if(!target)return;
  try {
    const x=await get('/api/replay/'+id);
    if(request!==fixtureDetailSequence||!target.isConnected)return;
    const rows=(x.decisions||[]).slice(-35).reverse().map(r=>[
      escapeHTML(timeLocal(r.at||r.decided_at)),escapeHTML(clockLabel(r.fixture)),
      escapeHTML(viScore(r.fixture?.score)),escapeHTML(humanCode(r.master?.official_status)),
      ...supportedBrains.map(b=>escapeHTML(humanCode(r.brains?.[b]?.state)))
    ]);
    target.innerHTML=card('Cronología original',
      quiet(digits(x.observations?.length)+' capturas · '+digits(x.decisions?.length)+' decisiones guardadas')+
      (rows.length?dataTable(['Fecha','Reloj','Marcador','Master','GOLES','FT','CÓRNERS'],rows,'Replay de decisiones'):
        noData('Sin decisiones conservadas para este encuentro')),'clock');
  }catch(error){
    if(request===fixtureDetailSequence&&target.isConnected)target.textContent='Replay no disponible · '+error.message;
  }
}
async function resultChange() {
  saveResultFilters();
  paint();
  await loadViewData(view);
  if(view==='resultados_v3')paint();
}
function updateThemeControl() {
  saveAppearance();
  paint();
}

window.addEventListener('click',async event=>{
  const el=event.target.closest('a,button,[data-fixture]');
  if(!el)return;
  if(el.dataset.view&&el.tagName!=='A'){
    if(el.dataset.masterPick){selectedMatches.MASTER=el.dataset.masterPick;saveLocal('je.nexus.matches',selectedMatches);}
    if($('#detail').open)$('#detail').close();
    go(el.dataset.view);
    return;
  }
  if(el.dataset.ledgerPeriod){ledgerPeriod=el.dataset.ledgerPeriod;await resultChange();return;}
  if(el.dataset.resultTab){
    resultTab=el.dataset.resultTab;
    restoreResultFilters(resultTab);
    eventLedger=null;
    await resultChange();
    return;
  }
  if(el.dataset.resultBrain){resultBrain=el.dataset.resultBrain;await loadViewData(view);paint();return;}
  if(el.dataset.wallpaper&&Object.hasOwn(wallpapers,el.dataset.wallpaper)){
    appearancePreview=el.dataset.wallpaper;
    applyAppearance();
    paint();
    document.querySelector('button[data-wallpaper="'+appearancePreview+'"]')?.focus({preventScroll:true});
    return;
  }
  if(el.dataset.fixture){await showFixture(Number(el.dataset.fixture));return;}
  if(el.dataset.replay){await showReplay(Number(el.dataset.replay));return;}
  if(el.dataset.eventSimple){
    if($('#detail').open)$('#detail').close();
    await showVisualEvent(Number(el.dataset.eventSimple));
    return;
  }
  if(el.dataset.event){
    if($('#detail').open)$('#detail').close();
    showEvent(Number(el.dataset.event));
    return;
  }
  if(el.dataset.result){
    if($('#detail').open)$('#detail').close();
    await showResult(Number(el.dataset.result));
    return;
  }
  switch(el.id){
    case 'refresh': await forceLiveRefresh(); break;
    case 'generateReport': await generateDiagnostic(); break;
    case 'collapseNav':
      appearance.collapsed=document.documentElement.dataset.nav!=='collapsed';
      saveAppearance();break;
    case 'applyWallpaper':
      if(appearancePreview){appearance.wallpaper=appearancePreview;appearancePreview='';updateThemeControl();}break;
    case 'cancelWallpaper': appearancePreview='';applyAppearance();paint();break;
    case 'resetAppearance':
      appearance={...defaultAppearance};
      appearancePreview='';
      updateThemeControl();break;
  }
});
window.addEventListener('change',async event=>{
  const el=event.target, id=el.id, value=el.value;
  if(el.dataset.matchPicker){selectedMatches[el.dataset.matchPicker]=value;saveLocal('je.nexus.matches',selectedMatches);paint();return;}
  const scanKeys={scanCountry:'country',scanLeague:'league',scanBrain:'brain',scanState:'status',scanFresh:'fresh'};
  if(scanKeys[id]){
    searchLive[scanKeys[id]]=value;
    if(id==='scanCountry')searchLive.league='';
    saveLocal('je.nexus.scanner',searchLive);
    paint();
    return;
  }
  if(['ledgerVersion','ledgerPeriod','ledgerBrain','ledgerEvent','ledgerState'].includes(id)){
    if(id==='ledgerVersion')ledgerVersion=value;
    if(id==='ledgerPeriod')ledgerPeriod=value;
    if(id==='ledgerBrain')ledgerBrain=value;
    if(id==='ledgerEvent')ledgerEvent=value;
    if(id==='ledgerState')ledgerState=value;
    await resultChange();return;
  }
  if(['resultPeriod','resultBrain','resultState'].includes(id)){
    if(id==='resultPeriod')resultPeriod=value;
    if(id==='resultBrain')resultBrain=value;
    if(id==='resultState')resultState=value;
    await loadViewData(view);paint();return;
  }
  switch(id){
    case 'appearanceMode':appearance.mode=value;updateThemeControl();break;
    case 'wallFit':appearance.fit=value;updateThemeControl();break;
    case 'reportPeriod':diagPeriod=value;saveLocal('je.nexus.diagnostic',diagPeriod);break;
    case 'labModel':labModel=value;saveLocal('je.nexus.lab',labModel);paint();break;
    case 'openAIReview':focusedReview=value;await loadReviewedMatch();if(view==='openai')paint();break;
    case 'coverageFilter':coverageKind=value;paint();break;
  }
});
window.addEventListener('input',event=>{
  const {id,value}=event.target;
  if(id==='scanQuery'){
    searchLive.query=value;
    saveLocal('je.nexus.scanner',searchLive);
    paint();
  }
  if(id==='backgroundBrightness'||id==='panelTransparency'){
    const key=id==='backgroundBrightness'?'brightness':'transparency';
    appearance[key]=Number(value);
    saveAppearance();
    const output=document.getElementById(id+'Value');
    if(output)output.value=value+'%';
  }
});
document.addEventListener('toggle',async event=>{
  if(event.target.id!=='coverageDetails')return;
  visibleCoverage=event.target.open;
  if(visibleCoverage&&!coverage){
    const result=await loadReport('coverage','/api/coverage');
    if(result&&view==='diagnostico'){coverage=result;paint();}
  }
},true);
document.addEventListener('error',event=>{
  if(event.target.tagName==='IMG'&&!event.target.closest('.wall-tile'))event.target.hidden=true;
},true);
$('#detail').addEventListener('close',()=>{fixtureDetailSequence++;});
window.addEventListener('hashchange',navigate);
window.addEventListener('resize',applyAppearance);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();});
document.querySelectorAll('[data-icon]').forEach(el=>{el.innerHTML=icon(el.dataset.icon);});
appearance=loadAppearance();
applyAppearance();
const savedScanner=loadLocal('je.nexus.scanner');
for(const key of Object.keys(searchLive))if(typeof savedScanner[key]==='string')searchLive[key]=savedScanner[key];
storedResults=loadLocal('je.nexus.results');
Object.assign(selectedMatches,loadLocal('je.nexus.matches'));
diagPeriod=loadLocal('je.nexus.diagnostic','all');
if(!diagnosticPeriods.some(([k])=>k===diagPeriod))diagPeriod='all';
labModel=loadLocal('je.nexus.lab','');
loadReport('status','/api/status').then(s=>{if(s){headerStatus=s;modeStatus();}});
navigate();
setInterval(poll,30000);
