'use strict';
/* NEXUS EXECUTIVE · Presentación y expedientes.
 * No database writes, no provider/LLM calls, no change to engine or prediction policies.
 * Reads exclusively from the same frontend report objects and optional local replay GET.
 */
const viEsc=v=>escapeHTML(v);
const viNumber=v=>Number.isFinite(v)?digits(v):'—';
const viBrain=b=>({GOLES:'GOLES',FT:'FT',CORNERS:'CÓRNERS'}[b]||humanCode(b));
const viTone=b=>b==='FT'?'ft':b==='CORNERS'?'corners':'goles';
const viTag=(b)=>`<span class="vi-brain ${viTone(b)}">${viEsc(viBrain(b))}</span>`;
function viStatus(s,tracking){
 if(s==='PENDING'){
  const names={OPEN:['ACTIVO','quiet'],TARGET_REACHED_PENDING_FINAL:['META PROVISIONAL','ok'],
    TARGET_BROKEN_PENDING_FINAL:['HIPÓTESIS ROTA PROVISIONALMENTE','err'],
    CORRECTION_REVIEW:['REVISIÓN DEL PROVEEDOR','warn']};
  if(names[tracking])return names[tracking];
 }
 const d={WON:['ACERTÓ','ok'],LOST:['FALLÓ','err'],PENDING:['PENDIENTE','warn'],VOID:['ANULADO','quiet']};return d[s]||[humanCode(s),'quiet'];}
function viExpected(row){
 const c=ledgerContract(row),e=row.entry||{},ev=c.event_type;
 if(ev==='NO_MORE_GOALS')return `${Number.isFinite(c.line)?'UNDER '+c.line+' GOLES FT · ':''}Conservar ${viScore(e.entry_score||c.entry_score)} hasta el final reglamentario.`;
 if(ev==='GOALS_OVER'){const n=Number(c.additional_events_required||1);return Number.isFinite(c.line)?`OVER ${c.line} GOLES FT · ${n} gol${n===1?'':'es'} adicional${n===1?'':'es'}.`:`Al menos ${n} gol${n===1?'':'es'} más antes del final reglamentario.`;}
 if(ev==='CORNERS_OVER'){return Number.isFinite(c.line)?`OVER ${c.line} CÓRNERS FT · objetivo ${Math.floor(c.line)+1}.`:'Línea de córners no disponible.';}
 if(ev==='UNDER_LINE')return Number.isFinite(c.line)?`Terminar con menos de ${c.line} goles.`:'Cumplir el UNDER registrado.';
 return 'Evento original: '+humanCode(ev||e.event_type);
}
function viScore(score){if(!score||score.home===null||score.away===null||score.home===undefined||score.away===undefined)return 'Sin marcador confirmado';return `${score.home}–${score.away}`;}
function viEventOutcome(row){
 const o=row.outcome||{};
 if(row.status==='PENDING'){
  const check=row.tracking_evidence?.followup;
  if(check?.status==='REAFFIRMED_LIVE_STILL_PROVISIONAL'){
   return (row.tracking_state==='TARGET_REACHED_PENDING_FINAL'?'Meta alcanzada':'Hipótesis rota')+
    ' y revalidada en vivo · '+timeLocal(check.received_at)+' · falta cierre oficial.';
  }
  return 'El encuentro o su cierre todavía están pendientes de verificación.';
 }
 const score=o.final_score?`Final ${viScore(o.final_score)}`:'Cierre sin marcador publicado';
 const corn=row.brain==='CORNERS'&&Number.isFinite(o.final_corners)?` · ${o.final_corners} córners finales`:'';
 return score+corn;
}
function viListEvidence(row){
 const e=row.entry||{},x=e.evidence||{},items=[];
 const add=(txt)=>items.push(txt);
 if(row.brain==='GOLES'){
  if(Number.isFinite(x.shots_recent))add(`${viNumber(x.shots_recent)} remates recientes`);
  if(Number.isFinite(x.shots_on_recent))add(`${viNumber(x.shots_on_recent)} tiros a puerta recientes`);
  if(Number.isFinite(x.shots_inside_recent))add(`${viNumber(x.shots_inside_recent)} remates recientes dentro del área`);
 }else if(row.brain==='CORNERS'){
  if(Number.isFinite(x.corners_10m))add(`${viNumber(x.corners_10m)} córners observados en ventana de 10 minutos`);
  if(Number.isFinite(x.corners_5m))add(`${viNumber(x.corners_5m)} córners observados en ventana de 5 minutos`);
  if(Number.isFinite(e.entry_corners_total))add(`${viNumber(e.entry_corners_total)} córners al detectar`);
  const delta=x.rate_comparison?.delta;
  if(Number.isFinite(delta)&&delta<0)add('El ritmo de 5 minutos no se estaba acelerando respecto al tramo anterior');
  else if(Number.isFinite(delta)&&delta>0)add('El ritmo reciente superaba al tramo anterior');
 }else if(row.brain==='FT'){
  if(Number.isFinite(x.shots_5m))add(`${viNumber(x.shots_5m)} remates en los últimos 5 minutos`);
  if(Number.isFinite(x.shots_10m))add(`${viNumber(x.shots_10m)} remates en los últimos 10 minutos`);
  if(x.two_windows_verified===true)add('Dos ventanas temporales verificadas');
  if(x.red_card_status_known===true)add('Tarjetas rojas revisadas según el registro');
 }
 if(x.temporal_window_verified===true||x.distinct_windows===true)add('Evidencia temporal verificada en el expediente');
 return items;
}
function viMarketQuote(c){
 if(c?.price_fresh===true&&Number.isFinite(c.price)){
  const operator=c.price_bookmaker_name?`Operador: ${viEsc(c.price_bookmaker_name)}`:'Operador no identificado por API-Football LIVE';
  const catalog=c.price_catalog_verified?'Mercado contrastado con catálogo LIVE':'Nombre de mercado recibido sin confirmación de catálogo';
  return `<div class="vi-market-quote"><div><small>CUOTA DE REFERENCIA · API-FOOTBALL LIVE</small><strong>${Number(c.price).toFixed(2)}</strong></div><span>${operator}</span><small>${viEsc(c.price_market_name||'Mercado LIVE')} · proveedor: ${viEsc(c.price_time?timeLocal(c.price_time):'Hora no disponible')}</small><small>Capturada localmente: ${viEsc(c.price_observed_at?timeLocal(c.price_observed_at):'No disponible')}</small><small>${catalog}</small></div>`;
 }
 const state=String(c?.market_sync_state||'NOT_CHECKED');
 const reason=({NOT_CHECKED:'Esperando candidato para consultar el mercado',WAITING_FOR_CANDIDATE:'Sin candidato que requiera cuota',NO_MATCHING_MARKET:'El proveedor no publicó este mercado',NO_EXACT_LINE_MATCH:'Hay cuotas LIVE, pero ninguna coincide con la línea exacta del pronóstico',MARKET_BLOCKED:'Mercado bloqueado por el operador',PLAY_STOPPED:'Partido detenido',FIXTURE_NOT_LIVE:'El encuentro ya no está LIVE',QUOTE_TIMESTAMP_UNVERIFIED_OR_STALE:'Cuota recibida sin hora de actualización verificable o desactualizada',DAILY_ODDS_CAP_REACHED:'Límite diario de consultas de cuotas alcanzado',PROVIDER_UNAVAILABLE:'Proveedor de cuotas no disponible',BUDGET_BLOCKED:'Consulta aplazada para proteger el presupuesto',POLL_COOLDOWN:'Esperando el siguiente ciclo de cuotas'})[state]||'No hay una cuota exacta y vigente disponible';
 return `<div class="vi-market-quote unavailable"><div><small>CUOTA DE REFERENCIA</small><strong>—</strong></div><span>${viEsc(reason)}</span></div>`;
}
function vi32League(f){return `<span class="v32-league">${safeImage(f.league_flag,'Bandera')} ${viEsc([f.country,f.league].filter(Boolean).join(' · ')||'Competición no informada')}</span>`;}
function viCandidateCard(c){
 const f=c.fixture||{},contract=c.event_contract||{},ev=contract.event_type||c.event_type,line=contract.line??c.line,late=c.brain==='FT'&&Number(f.minute)>80;
 const title=Number.isFinite(line)?`${c.brain==='FT'?'UNDER':'OVER'} ${line} ${c.brain==='CORNERS'?'CÓRNERS':'GOLES'}`:'Línea no disponible';
 const current=contract.entry_corners_total??c.entry_corners_total??c.current_total??c.corners_total;
 const expected=ev==='NO_MORE_GOALS'?`Conservar ${viScore(contract.entry_score??f.score)} hasta el final`:ev==='CORNERS_OVER'&&Number.isFinite(line)?`Objetivo: ${Math.floor(line)+1} córners totales`:ev==='GOALS_OVER'?'Hasta el final reglamentario · no es GOAL 15':'Consultar contrato en expediente';
 const corner=ev==='CORNERS_OVER'&&Number.isFinite(line)?vi32CornerProgress(current,c.corners_total,Math.floor(line)+1,false):'';
 const scoreOdds=c.brain==='FT'?(c.ft_top_2_scores||[]).map(x=>`<span>${viEsc(x.score)} · ${x.market_quote&&Number.isFinite(x.market_quote.odds)?'cuota ref. '+Number(x.market_quote.odds).toFixed(2):'sin cuota vigente'}</span>`).join(''):'';
 return `<article class="vi-candidate r4-candidate ${viTone(c.brain)}"><div class="r4-card-top">${viTag(c.brain)}<span>${viNumber(f.minute??c.entry_minute)}′ · ${c.state==='CANDIDATE'?'Candidatura SHADOW':'Observación'}</span></div><div class="r4-match-meta">${vi32League(f)}</div><div class="r4-scoreboard">${fixtureTeam(f.home,f.home_logo,'home')}<strong>${viScore(f.score)}</strong>${fixtureTeam(f.away,f.away_logo,'away')}</div><div class="r4-prediction"><div><small>PRONÓSTICO FT</small><h3>${viEsc(title)}</h3><p>${viEsc(expected)}</p></div><div class="r4-quote"><small>CUOTA REF.</small><strong>${c.price_fresh===true&&Number.isFinite(c.price)?Number(c.price).toFixed(2):'—'}</strong></div></div>${corner}${late?badge('REFERENCIA >80′','warn'):''}<div class="r4-card-foot"><span>Prob. experimental: ${pct(c.probability)}</span><button data-fixture="${Number(c.fixture_id)||0}" class="small-button">Expediente →</button></div><details class="r4-quote-detail" data-fixture-group="quote-${Number(c.fixture_id)||0}-${viEsc(c.brain)}-${viEsc(line)}"><summary>${c.price_fresh?'Fuente y hora de la cuota':'Motivo de cuota no disponible'}${scoreOdds?' · marcadores estimados':''}</summary>${viMarketQuote(c)}${scoreOdds?`<div class="r4-score-odds">${scoreOdds}</div>`:''}</details></article>`;
}
function vi32CornerProgress(entry,current,target,final){
 if(!Number.isFinite(target))return '';
 const known=Number.isFinite(current),base=Number.isFinite(entry),pctValue=known?Math.max(0,Math.min(100,100*current/target)):0;
 return `<div class="v32-progress"><div class="v32-counts"><div><small>Al detectar</small><b>${viNumber(entry)}</b></div><div><small>${final?'Final verificado':'Último utilizable'}</small><b>${viNumber(current)}</b></div><div><small>Objetivo</small><b>${viNumber(target)}</b></div></div>${known?`<div class="budget-bar"><i style="width:${pctValue}%"></i></div><small>${current>=target?(final?'Objetivo alcanzado':'Objetivo provisional; falta cierre'):`Faltan ${target-current} córners`}</small>`:'<small>Sin contador actual certificado.</small>'}${base?'':''}</div>`;
}
function r4PeriodButtons(){
 const options=[['today','Hoy'],['yesterday','Ayer'],['day3','Hace 3 días'],['day7','Hace 7 días'],['3d','Últimos 3 días'],['7d','Últimos 7 días'],['30d','Últimos 30 días'],['all','Total']];
 return `<div class="r4-periods" role="group" aria-label="Fecha de entrada en Bolivia">${options.map(([k,t])=>`<button type="button" data-ledger-period="${k}" aria-pressed="${ledgerPeriod===k}" class="${ledgerPeriod===k?'active':''}">${t}</button>`).join('')}</div>`;
}
function viSubPanel(title,content){return `<div class="vi-modal-card"><h3>${viEsc(title)}</h3>${content}</div>`;}
async function showVisualEvent(id){
 const row=(eventLedger?.events||[]).find(x=>Number(x.id)===Number(id));if(!row)return;
 const e=row.entry||{},f=e.fixture||{},c=ledgerContract(row),o=row.outcome||{},status=viStatus(row.status,row.tracking_state),lines=viListEvidence(row);
 $('#modalTitle').textContent=(f.home||'Local')+' – '+(f.away||'Visitante');
 $('#modalSub').textContent='EXPLICACIÓN SENCILLA · '+viBrain(row.brain)+' · '+timeLocal(row.entry_at);
 const quality=e.quality||{};
 const warnings=[];
 if(quality.upstream_timestamp_verified!==true)warnings.push('No está confirmada la hora exacta de actualización de cada dato en el proveedor.');
 if(e.forecast?.horizon?.reason==='ADDED_TIME_UNMODELED')warnings.push('La estimación de FT no modela plenamente el tiempo añadido.');
 if(e.model_validation?.prospective_validated!==true)warnings.push('Probabilidad experimental: todavía no validada prospectivamente.');
 const explanation=lines.length?`<ul class="vi-explanation-list">${lines.map(s=>`<li>✓ ${viEsc(s)}</li>`).join('')}</ul>`:'<p>El expediente no contiene una explicación resumida suficiente. Abre el registro técnico para consultar los campos originales.</p>';
 $('#modalBody').innerHTML=`<div class="vi-modal-intro"><div>${viTag(row.brain)} <strong>Minuto ${viNumber(e.entry_minute??c.entry_minute)}′ · ${viScore(e.entry_score??c.entry_score)}</strong></div>${badge(status[0],status[1])}</div>
 <div class="vi-modal-grid">${viSubPanel('¿Qué esperaba?',`<p>${viEsc(viExpected(row))}</p>`)}${viSubPanel('¿Qué ocurrió?',`<p>${viEsc(viEventOutcome(row))}</p>`)}</div>
 ${viSubPanel('¿Qué evidencia había al detectar?',explanation)}
 ${Number.isFinite(e.price_at_entry)?viSubPanel('Cuota de referencia congelada',`<p><strong>${Number(e.price_at_entry).toFixed(2)}</strong> · ${viEsc(e.price_market_name||'Mercado LIVE')}</p><p>${viEsc(e.price_bookmaker_name||'Operador no identificado por API-Football LIVE')}</p><p>Actualizada: ${timeLocal(e.price_time)} · Capturada: ${timeLocal(e.price_observed_at)}</p><p>Solo referencia de mercado; no acredita ejecución ni rentabilidad.</p>`):''}
 ${viSubPanel('¿Por qué precisamente ahora?',`<p>Estas condiciones estaban registradas cuando el motor congeló la entrada. Para saber qué cambió respecto al minuto anterior necesitamos comparar sus decisiones guardadas; el acierto posterior no demuestra por sí solo cuál fue la causa.</p><div id="viPreviousReason" class="vi-subtle">Buscando la decisión anterior en el Replay local…</div>`)}
 ${warnings.length?`<div class="vi-warning"><b>Advertencias registradas</b><ul>${warnings.map(x=>`<li>${viEsc(x)}</li>`).join('')}</ul></div>`:''}
 ${row.brain==='CORNERS'&&e.market_shadow?.offers?.length?viSubPanel('Líneas de mercado evaluadas',`<ul>${e.market_shadow.offers.map(line=>{const resolved=o.market_shadow?.find(x=>x.line===line.line);return `<li>OVER ${viEsc(line.line)} · ${viNumber(line.additional_required)} adicionales · ${Number(line.quote?.odds).toFixed(2)} · probabilidad ${pct(line.probability)}${resolved?' · '+viEsc(viStatus(resolved.status)[0]):''}</li>`;}).join('')}</ul>`):''}
 <div class="vi-modal-actions"><button class="vi-secondary" data-event="${Number(row.id)||0}">Ver expediente técnico completo ↗</button><button class="vi-secondary" data-view="resultados_v3">Volver a resultados</button></div>`;
 $('#detail').showModal();
 // Optional local GET, strictly read-only. If missing, never fabricate the reason.
 try{
  const replay=await get('/api/replay/'+Number(row.fixture_id));
  const candidates=(replay.decisions||[]).filter(d=>Number(d.fixture?.minute)<Number(e.entry_minute)&&d.brains?.[row.brain]);
  const prev=candidates.length?candidates[candidates.length-1]:null;
  const target=$('#viPreviousReason');if(!target)return;
  if(!prev){target.textContent='No hay una decisión anterior comparable en el Replay disponible.';return;}
  const b=prev.brains[row.brain]||{},reasons=b.reason_codes||b.reasons||[],desc=Array.isArray(reasons)?reasons.map(humanCode).join(' · '):humanCode(b.reason||b.reason_code||'NOT_REPORTED');
  target.textContent=`En el minuto ${prev.fixture.minute}′: ${b.state==='CANDIDATE'?'ya era candidato':'continuaba en observación'}. ${desc==='NOT REPORTED'?'Motivo detallado no disponible.':desc}`;
 }catch(_){const target=$('#viPreviousReason');if(target)target.textContent='No se pudo recuperar el Replay local. La evidencia de entrada permanece disponible.';}
}


function visualHome() { return renderHome(); }

function rateChart(a, field, title) {
  const windows=['15','10','5'].map(k=>{
    const w=a.momentum?.[k];
    return {
      k,w,home:verifiedField(w,field)&&w.exposure_minutes>0?w.deltas?.home?.[field]/w.exposure_minutes:null,
      away:verifiedField(w,field)&&w.exposure_minutes>0?w.deltas?.away?.[field]/w.exposure_minutes:null
    };
  });
  const valid=windows.filter(w=>Number.isFinite(w.home)&&Number.isFinite(w.away));
  if(!valid.length)return noData('Presión sin intervalo verificable','Se requieren capturas bilaterales compatibles para mostrar el gráfico.');
  const max=Math.max(1,...valid.flatMap(w=>[w.home,w.away]));
  const rows=valid.map(w=>{
    const left=Math.round(100*w.home/max),right=Math.round(100*w.away/max);
    return '<div class="pressure-row"><span>'+escapeHTML(w.k+' min')+'</span><div class="pressure-left"><span style="width:'+left+'%"></span><b>'+shortNum(w.home)+'</b></div>'+
      '<div class="pressure-right"><span style="width:'+right+'%"></span><b>'+shortNum(w.away)+'</b></div><small>'+
      escapeHTML(w.w.start_minute+'′–'+w.w.end_minute+'′')+'</small></div>';
  }).join('');
  return '<figure class="pressure" aria-label="'+escapeHTML(title)+'"><div class="chart-legend"><span class="home-series">'+escapeHTML(a.fixture?.home||'Local')+'</span><span class="away-series">'+escapeHTML(a.fixture?.away||'Visitante')+'</span></div>'+
    rows+'<figcaption>'+escapeHTML(title)+' por minuto de exposición. Ventanas observadas superpuestas.</figcaption></figure>';
}
function forecastLine(b, name) {
  if(b?.event_type==='NO_MORE_GOALS')return 'Marcador sin cambios';
  if(b?.event_type==='UNDER_LINE'&&Number.isFinite(b.line))return 'UNDER '+b.line;
  if(Number.isFinite(b?.line))return 'OVER '+b.line+(name==='CORNERS'?' córners':' goles');
  return 'Sin línea disponible';
}
function stateBox(a) {
  const master=a.master||{}, review=a.openai||{};
  return card('MasterDecisionAI','<div class="state-card">'+badge(master.official_status==='NO_BET'?'Sin señal oficial':humanCode(master.official_status),'accent')+
    quiet(candidateStageText[master.candidate_review?.status]||humanCode(master.candidate_review?.status||'OBSERVE'))+
    '<button class="soft-button tiny" data-view="master">Ver decisión '+icon('arrow')+'</button></div>','crown','compact')+
    card('OpenAI','<div class="state-card">'+badge(humanCode(review.review_state||review.status||'NOT_REVIEWED'),review.valid_for_current_snapshot?'ok':'quiet')+
    '<button class="soft-button tiny" data-view="openai">Ver revisión '+icon('arrow')+'</button></div>','spark','compact');
}
function historyTeam(prematch,side) {
  const x=prematch?.teams?.[side], p=x?.profile?.last_5;
  return [
    side==='home'?'Local':'Visitante',digits(x?.actual_sample),digits(p?.sample),
    shortNum(p?.goals_for_per_game),shortNum(p?.goals_against_per_game)
  ];
}
function prematchDisclosure(a) {
  const p=a.research||{};
  const rows=['home','away'].map(side=>historyTeam(p,side));
  return '<details class="glass disclosure"><summary>Investigación prepartido</summary>'+
    (p.teams?dataTable(['Equipo','Partidos','Últimos 5','Goles a favor / p.','Goles en contra / p.'],rows,'Perfil bilateral')+
      '<div class="card-actions">'+matchButton(a.fixture_id,'Expediente completo')+'</div>'
      : noData('Sin investigación prepartido en esta captura',humanCode(a.candidate_lifecycle?.state)))+'</details>';
}
function candidateDisclosure(a,name) {
  const rows=dashboard?.brains?.[name]||[];
  if(rows.length<2)return '';
  return '<details class="glass disclosure"><summary>Otras candidaturas · '+digits(rows.filter(x=>x.fixture_id!==a.fixture_id).length)+'</summary>'+
    '<div class="stack">'+rows.filter(x=>x.fixture_id!==a.fixture_id).map(viCandidateCard).join('')+'</div></details>';
}
function captureEvidence(a, fields) {
  const w=a.momentum?.['5'];
  const local=a.observed_stats?.home||{}, away=a.observed_stats?.away||{};
  const rows=fields.map(k=>[
    escapeHTML(fieldNames[k]||k),shortNum(local[k]).replace(/\.00$/,''),shortNum(away[k]).replace(/\.00$/,''),
    escapeHTML(windowDelta(w,'home',k)+' / '+windowDelta(w,'away',k))
  ]);
  return dataTable(['Indicador','Local','Visitante','Δ 5 min L/V'],rows,'Evidencia bilateral');
}
function timingCards(a) {
  const prediction=a.temporal_prediction||{}, horizons=prediction.horizons||{};
  return '<div class="horizon-grid">'+['5','10','15'].map(k=>{
    const w=a.momentum?.[k], h=horizons[k];
    const fact=w?.temporal_verified===true&&Number.isFinite(w.start_minute)&&Number.isFinite(w.end_minute)
      ? w.start_minute+'′–'+w.end_minute+'′' : 'Captura no verificada';
    return '<div class="horizon-tile">'+icon('clock')+'<div><strong>'+k+' min</strong>'+small(fact)+'</div><div><b>'+
      escapeHTML(Number.isFinite(h?.p_reference)?pct(h.p_reference):'—')+'</b>'+
      small(h?.status==='PERIOD_BOUNDARY'?'Límite del tiempo':'Al menos un gol · SHADOW')+
      (Number.isFinite(h?.p_xg_challenger)?small('xG '+pct(h.p_xg_challenger)):'')+
      (Number.isFinite(h?.p_pressure_challenger)?small('Presión '+pct(h.p_pressure_challenger)):'')+'</div></div>';
  }).join('')+'</div>';
}
function goalsView(a) {
  const b=a.brains.GOLES,c=a.presentation?.GOLES||{};
  const watch=a.temporal_prediction?.horizons?.['10']?.next_team;
  const team=watch?.favored_side?a.fixture?.[watch.favored_side]:null;
  const split=watch?'<div class="sub-fact"><b>Primer gol en 10 min · modelo experimental</b>'+
    small('Local '+pct(watch.p_home_first)+' · Visitante '+pct(watch.p_away_first)+' · Sin gol '+pct(watch.p_no_goal))+
    small(team?'Inclinación del modelo si hay gol: '+team:'Sin equipo recomendado: evidencia insuficiente o equilibrada.')+'</div>':'';
  const pressure=rateChart(a,'shots_total','Remates observados')+timingCards(a)+split;
  const evidence=captureEvidence(a,['shots_on','shots_inside','corners','xg'])+
    '<div class="mini-facts">'+detailValue('Contrato reglamentario',forecastLine(b,'GOLES'))+
    detailValue('Probabilidad SHADOW',pct(b.probability))+detailValue('DataTruth',humanCode(a.quality?.state))+'</div>'+viMarketQuote(c);
  return card('Presión ofensiva',pressure,'chart','brain-goals')+
    '<div class="detail-grid"><div class="stack">'+card('Evidencia reciente',evidence,'stack')+prematchDisclosure(a)+candidateDisclosure(a,'GOLES')+
    '</div><div class="stack">'+stateBox(a)+'</div></div>';
}
function ftView(a) {
  const b=a.brains.FT, c=b.observed_evidence?.context_shadow||{}, r=c.admission_review||{};
  const secondary=b.secondary_under;
  const event=b.event_type==='NO_MORE_GOALS'?'Estabilidad exacta del marcador':humanCode(b.event_type);
  const main='<p class="hero-value">'+escapeHTML(pct(b.probability))+'</p>'+quiet(event+' · final reglamentario')+
    '<dl class="fact-list">'+pair('Marcador observado',viScore(a.fixture?.score))+
    pair('Estado',humanCode(b.state))+pair('Ventana operativa',humanCode(b.operating_window))+'</dl>'+
    (secondary?.event_type==='UNDER_LINE'&&Number.isFinite(secondary.line)
      ? '<div class="sub-fact"><b>UNDER secundario · otro evento</b>'+small('UNDER '+secondary.line+' · '+pct(secondary.probability))+'</div>':'');
  const scenarios=a.count_sensitivity?.ft_added_time||[];
  const added=scenarios.length?'<div class="sub-fact"><b>Sensibilidad al añadido · no es un pronóstico del árbitro</b>'+
    scenarios.map(x=>small('+'+x.extra_minutes+' min: sin otro gol '+pct(x.p_score_stays)+' · hasta un gol más '+pct(x.p_at_most_one_more_goal))).join('')+'</div>':'';
  const riskList=[...new Set([...(r.material_reasons||[]),...(c.risks||[]),...(a.master?.shadow_admission?.by_brain?.FT?.reasons||[])])];
  const risks=riskList.length?'<ul class="evidence-list">'+riskList.map(x=>'<li>'+escapeHTML(humanCode(x))+'</li>').join('')+'</ul>'
    : noData('Sin riesgos específicos en la evidencia expuesta','Consulta las ventanas y la calidad de cada dato.');
  const verify=a.master?.recheck_resolution;
  const reevaluating=r.decision==='RECHECK'||a.master?.candidate_review?.check_requested;
  const check=badge(reevaluating?'Reevaluación requerida':humanCode(verify?.verification_status||r.decision||'NOT_CHECKED'),reevaluating?'warn':'quiet')+
    quiet(humanCode(verify?.master_response||c.recommendation||b.reason));
  const FTEntry=(activeLedger?.events||[]).find(x=>x.brain==='FT'&&x.fixture_id===a.fixture_id);
  const entry=FTEntry?'<dl class="fact-list">'+pair('Entrada congelada',(FTEntry.entry?.entry_minute??'—')+'′ · '+viScore(FTEntry.entry?.entry_score))+
    pair('Seguimiento',viStatus(FTEntry.status,FTEntry.tracking_state)[0])+'</dl>':quiet('Sin entrada FT activa registrada en este corte.');
  return '<div class="split-grid"><div class="stack">'+card('Hipótesis principal',main+entry+added,'target','brain-ft')+
    card('Riesgos detectados',risks,'alert')+'</div><div class="stack">'+card('Presión en el partido',rateChart(a,'shots_on','Tiros a puerta observados'),'chart')+
    card('Reevaluación',check,'clock')+'</div></div>'+prematchDisclosure(a)+candidateDisclosure(a,'FT');
}
function cornersView(a) {
  const b=a.brains.CORNERS||{},p=a.presentation?.CORNERS||{}, h=a.observed_stats?.home?.corners,v=a.observed_stats?.away?.corners;
  const total=Number.isInteger(h)&&Number.isInteger(v)?h+v:null;
  const active=(activeLedger?.events||[]).find(x=>x.brain==='CORNERS'&&x.fixture_id===a.fixture_id);
  const frozen=active?.entry, reference=frozen||b, c=reference.event_contract||{};
  const base=frozen?(frozen.entry_corners_total??c.entry_corners_total):total;
  const line=reference.line;
  const target=Number.isFinite(line)?Math.floor(line)+1:null;
  const needed=Number.isFinite(target)&&Number.isInteger(base)?Math.max(0,target-base):null;
  const remainingNow=Number.isInteger(total)&&Number.isFinite(target)?Math.max(0,target-total):null;
  const offer=frozen?.market_shadow||b.market_shadow;
  const price=frozen?(frozen.market_price_at_entry_verified===true||frozen.quote_exact_at_capture_verified===true?frozen.price_at_entry:null):
    (p.price_fresh===true&&p.price_catalog_verified===true?p.price:null);
  const rows=[[badge('Referencia','accent')+' '+escapeHTML(Number.isFinite(line)?'OVER '+line:'—'),digits(target),digits(needed),
    escapeHTML(pct(reference.probability)),bookmakerPrice({price})+small(price?timeLocal(frozen?.price_time||p.price_time):'Sin cuota exacta vigente')]];
  for(const o of offer?.offers||[]){
    rows.push([badge('SHADOW','quiet')+' OVER '+escapeHTML(o.line),digits(Math.floor(o.line)+1),digits(o.additional_required),
      escapeHTML(pct(o.probability)),bookmakerPrice(o.quote)+small(timeLocal(o.quote?.provider_timestamp??o.quote?.timestamp))]);
  }
  const triplet='<div class="three-grid">'+[metricCard('Local',digits(h),'flag'),metricCard('Visitante',digits(v),'flag'),metricCard('Total',digits(total),'stack')].join('')+'</div>';
  const facts='<dl class="fact-list inline-facts">'+pair('Entrada congelada',frozen?(frozen.entry_minute??'—')+'′ · '+digits(base)+' córners':'Sin entrada activa')+
    pair('Δ desde la entrada',frozen&&Number.isInteger(base)&&Number.isInteger(total)?digits(total-base):'—')+
    pair('Adicionales ahora',digits(remainingNow))+pair('Ritmo observado',humanCode(b.heat_state))+'</dl>';
  const sensitivity=frozen?.count_sensitivity||(!frozen?a.count_sensitivity?.corner_dispersion:null);
  const alternative=sensitivity?quiet('Misma línea OVER '+sensitivity.line+' · referencia '+pct(sensitivity.p_reference)+' · distribución alternativa '+pct(sensitivity.p_negative_binomial)+' (SHADOW sin calibrar).'):'';
  return triplet+card('Líneas reglamentarias',facts+alternative+dataTable(['Línea OVER FT','Objetivo','Adicionales al evaluar','Probabilidad','Cuota de referencia'],rows,'Líneas de córners')+
    (offer?.offers?.length?'':quiet('Sin ofertas alternativas verificables en esta captura.')),'flag','brain-corners')+
    card('Memoria de córners',rateChart(a,'corners','Córners observados'),'chart')+candidateDisclosure(a,'CORNERS');
}
function renderMaster() {
  const list=(dashboard?.matches||[]).filter(a=>a.master);
  const preferred=preferredMatch()?.fixture_id;
  const a=selectMatch('MASTER',[...list].sort((x,y)=>Number(y.fixture_id===preferred)-Number(x.fixture_id===preferred)));
  if(!a)return card('Cadena de decisión',noData('Sin expediente de Master','La vista se completa al recibirse un análisis del motor.'),'crown');
  const m=a.master, lifecycle=a.candidate_lifecycle||{}, trace=a.data_provenance||{};
  const recheck=m.recheck_resolution;
  const phases=[
    ['Captura','camera',trace.snapshot_id!=null?'Captura #'+trace.snapshot_id:'Sin captura enlazada',trace.snapshot_id!=null],
    ['Investigación','search',humanCode(lifecycle.state),lifecycle.ready===true],
    ['Verificación','shield',humanCode(recheck?.verification_status||a.openai?.review_state||'NOT_REVIEWED'),recheck?.verification_status==='COMPLETED'||a.openai?.valid_for_current_snapshot===true],
    ['Decisión','crown',m.official_status==='NO_BET'?'Sin publicación oficial':humanCode(m.official_status),m.official_can_publish===true],
  ];
  const path='<ol class="phase-grid">'+phases.map(([name,glyph,state,ok])=>'<li class="glass phase-tile">'+icon(glyph)+'<b>'+name+'</b>'+
    badge(state,ok?'ok':'quiet')+'</li>').join('')+'</ol>';
  const decision=m.shadow_admission||{}, rows=supportedBrains.map(k=>{
    const b=a.brains?.[k], verdict=decision.by_brain?.[k];
    return [viTag(k),escapeHTML(forecastLine(b,k)),escapeHTML(pct(b?.probability)),
      badge(verdict?verdict.allowed?'Admisible SHADOW':'Retenida':humanCode(b?.state),verdict?.allowed?'ok':'quiet'),
      escapeHTML((verdict?.reasons||[]).map(humanCode).join(' · ')||humanCode(b?.reason))]
  });
  const reasons=[m.official_reason,...(m.reason_codes||[])].filter(Boolean);
  return matchPicker('MASTER',list,a)+path+card('Evaluación actual · '+namedMatch(a),
    dataTable(['Cerebro','Evento','Probabilidad','Estado','Fundamento'],rows,'Evaluación de Master')+
    '<dl class="fact-list">'+pair('Autoridad',m.decision_authority||decision.authority||'No informada')+
    pair('Fundamento oficial',[...new Set(reasons)].map(humanCode).join(' · ')||'Sin motivo registrado')+
    pair('Comprobación',humanCode(recheck?.master_response||m.candidate_review?.check_requested||'NOT_CHECKED'))+
    pair('Cambios materiales',(a.evidence_context?.material_change_reasons||a.market_sync?.material_change_reasons||[]).map(humanCode).join(' · ')||'Sin cambio expuesto')+
    pair('Revisión vinculada',humanCode(decision.review_disposition||a.openai?.review_state||'NOT_REVIEWED'))+'</dl>','file');
}

function renderOpenAI() {
  const h=sysHealth||dashboard?.health||{}, entries=reviews?.entries||[], provider=reviews?.providers||h.openai||{};
  const budget=reviews?.budget||h.openai_budget||{};
  const row=entries.find(x=>String(x.id)===focusedReview)||entries[0];
  const a=focusedOpenAIMatch?.fixture_id===row?.fixture_id?focusedOpenAIMatch:null;
  const latest=a?.openai;
  const sameReview=!!row?.at&&latest?.at===row.at;
  const linked=sameReview&&latest?.valid_for_current_snapshot===true;
  const age=row?.at?(Date.now()-Date.parse(row.at))/1000:NaN;
  const answer=row?.answer;
  const state=linked?'Vigente para la captura':sameReview&&latest.review_state?humanCode(latest.review_state):row
    ? (row.status==='SUCCESS'?(age>180?'Fuera de vigencia temporal':'Respuesta registrada · vigencia por comprobar'):humanCode(row.status))
    : humanCode(provider.state||'NOT_REVIEWED');
  const summary='<div class="two-grid">'+[
    metricCard('Expediente',row?'#'+row.id:'—','file',row?'Partido '+row.fixture_id:'Sin revisión registrada'),
    metricCard('Presupuesto diario',digits(h.openai_requests_local??budget.requests_total)+' / '+digits(h.openai_limit_calls),'stack',
      'USD estimados '+(Number.isFinite(budget.local_estimated_usd)?budget.local_estimated_usd.toFixed(4):'—')+
      ' / '+(Number.isFinite(budget.daily_max_local_usd)?budget.daily_max_local_usd.toFixed(2):'—')),
  ].join('')+'</div>';
  const selector=entries.length?selectFor('Expediente revisado','openAIReview',entries.map(x=>[x.id,'#'+x.id+' · '+timeLocal(x.at)+' · partido '+x.fixture_id]),row?.id):'';
  const collaboration=(reviews?.collaboration||[]).find(x=>x.fixture_id===row?.fixture_id&&(
    x.details?.review_id===row?.id||(linked&&x.snapshot_hash&&x.snapshot_hash===latest?.detail?.snapshot_hash)));
  const facts=[
    ['Evidencia',(answer?.evidence_refs||[]).join(' · ')||'—'],
    ['Riesgos',[...(answer?.contradictions||[]),...(answer?.uncertainties||[])].join(' · ')||'—'],
    ['Respuesta',answer?.explanation||'—'],
    ['Vigencia',state+(row?.at?' · '+timeLocal(row.at):'')],
    ['Comprobación',answer?.check?humanCode(answer.check):'—'],
    ['Aplicación por Master',collaboration?humanCode(collaboration.details?.master_action||collaboration.master_after):
      linked?humanCode(a.master?.candidate_review?.master_action):'Sin vínculo exacto publicado'],
    ['Modelo',row?.model||budget.pricing_model||'—'],
  ];
  const recent=(reviews?.collaboration||[]).slice(0,12).map(x=>[
    escapeHTML(timeLocal(x.at)),escapeHTML(x.fixture_label),escapeHTML(humanCode(x.phase)),
    escapeHTML(humanCode(x.check_requested)),escapeHTML(humanCode(x.master_after))
  ]);
  return sectionWarning('reviews')+summary+card('Revisión del expediente',selector+
    '<dl class="fact-list">'+facts.map(([k,v])=>pair(k,v)).join('')+'</dl>'+
    badge(state,linked?'ok':'quiet')+(row?matchButton(row.fixture_id):''),'spark')+
    (recent.length?'<details class="glass disclosure"><summary>Colaboraciones registradas</summary>'+
      dataTable(['Fecha','Partido','Fase','Comprobación','Master'],recent,'Colaboraciones')+'</details>':'');
}
function resultFilters() {
  return '<div class="glass filter-stack">'+r4PeriodButtons()+'<div class="filter-row">'+
    ledgerVersionControl()+
    selectFor('Cerebro','ledgerBrain',[['all','Todos'],...supportedBrains.map(x=>[x,shortBrains[x]])],ledgerBrain)+
    selectFor('Contrato','ledgerEvent',[['all','Todos'],...Object.entries(eventNames)],ledgerEvent)+
    selectFor('Estado','ledgerState',[['all','Todos'],['WON','Acierto'],['LOST','Fallo'],['PENDING','Pendiente'],['VOID','Anulado']],ledgerState)+
    '</div></div>';
}
function trendChart(periods) {
  const keys=[['today','Hoy'],['yesterday','Ayer'],['3d','3 días'],['7d','7 días'],['30d','30 días']];
  const data=keys.map(([k,label],i)=>{
    const stats=periods?.[k]?.summary;
    const n=(stats?.won??0)+(stats?.lost??0);
    return {x:47+58*i,y:n?133-106*stats.won/n:null,label,n,value:n?stats.won/n:null};
  });
  if(!data.some(p=>p.n))return noData('Sin cierres para la curva','La precisión se mide sobre aciertos y fallos certificados.');
  const lines=[1,.75,.5,.25,0].map(y=>'<path d="M38 '+(133-106*y)+'H287"/><text x="4" y="'+(137-106*y)+'">'+Math.round(100*y)+'%</text>').join('');
  const dots=data.map((p,i)=>{
    const before=data[i-1];
    return (p.y!=null&&before?.y!=null?'<path class="trend-stroke" d="M'+before.x+' '+before.y+'L'+p.x+' '+p.y+'"/>':'')+
      (p.y!=null?'<circle class="trend-dot" cx="'+p.x+'" cy="'+p.y+'" r="4"><title>'+escapeHTML(p.label+' · '+pct(p.value)+' · '+p.n+' cierres')+'</title></circle>':'')+
      '<text text-anchor="middle" x="'+p.x+'" y="151">'+escapeHTML(p.label)+'</text>';
  }).join('');
  return '<figure class="data-chart"><svg viewBox="0 0 300 164" role="img" aria-label="Tasa de acierto por período de la versión evaluada">'+lines+dots+
    '</svg><figcaption>Porcentajes por periodo de entrada. Algunos rangos se superponen.</figcaption></figure>';
}
function eventTableRow(r) {
  const e=r.entry||{}, f=e.fixture||{}, o=r.outcome||{}, c=ledgerContract(r), tr=r.tracking_evidence||{};
  const st=viStatus(r.status,r.tracking_state), price=e.price_at_entry;
  return [
    '<span class="teams-line">'+safeImage(f.home_logo,'')+'<b>'+escapeHTML(namedMatch({fixture:f,fixture_id:r.fixture_id}))+'</b>'+safeImage(f.away_logo,'')+'</span>'+
      small(f.league||'Competición por verificar')+small(r.evaluated_release||e.engine_version||'Sin versión registrada'),
    escapeHTML(timeLocal(r.entry_at))+small((e.entry_minute??c.entry_minute??'—')+'′ · '+viScore(e.entry_score||c.entry_score))+
      small(r.entry_order===1?'Primera entrada':Number.isInteger(r.entry_order)?'Reentrada':'Orden no informado'),
    viTag(r.brain)+small(viExpected(r))+small(Number.isFinite(price)?'Cuota congelada '+price.toFixed(2):'Sin cuota congelada'),
    badge(st[0],st[1])+(Number.isFinite(tr.minute)?small('Evidencia al '+tr.minute+'′'):'')+
      ((o.final_score||r.tracking_evidence?.followup)?small(viEventOutcome(r)):'')+(r.settled_at?small(timeLocal(r.settled_at)):''),
    '<button type="button" class="soft-button tiny" data-event-simple="'+Number(r.id)+'">Expediente '+icon('arrow')+'</button>'
  ];
}
function visualResults() {
  const controls=resultFilters();
  const filters=eventLedger?.filters||{};
  if(!eventLedger||eventLedger.cohort_scope!=='current'||filters.period!==ledgerPeriod||filters.brain!==ledgerBrain||
    filters.state!==ledgerState||(filters.event_type??'all')!==ledgerEvent||(ledgerVersion&&ledgerVersion!==eventLedger.evaluated_version)){
    return controls+sectionWarning('ledger')+card('Resultados',noData('Consultando resultados','Esperando el corte solicitado del libro local.'),'chart');
  }
  const rows=eventLedger.events||[], groups=eventLedger.groups||[];
  const sum=(status,brain)=>groups.filter(g=>(!status||g.status===status)&&(!brain||g.brain===brain)).reduce((total,g)=>total+g.n,0);
  const w=sum('WON'),l=sum('LOST'),p=sum('PENDING'),accuracy=w+l?pct(w/(w+l)):'No disponible';
  const summary='<div class="three-grid">'+
    metricCard('Aciertos',digits(w),'check','Certificados','success')+
    metricCard('Fallos',digits(l),'fail','Certificados','failure')+
    metricCard('Pendientes',digits(p),'clock','En seguimiento')+'</div>';
  const brainTable=supportedBrains.map(b=>{
    const wins=sum('WON',b), losses=sum('LOST',b);
    return [viTag(b),digits(sum(null,b)),digits(wins),digits(losses),wins+losses?pct(wins/(wins+losses)):'—'];
  });
  const broad=ledgerBrain==='all'&&ledgerState==='all'&&ledgerEvent==='all';
  const overview=next32Overview?.evaluated_version===eventLedger.evaluated_version?next32Overview:null;
  const selectedPeriod=eventLedger.period_metadata||{};
  const scope=ledgerVersionLabel()+' · '+(selectedPeriod.period_label||ledgerPeriodNames[ledgerPeriod])+' · hora Bolivia';
  const range=selectedPeriod.range_start_utc?quiet(timeLocal(selectedPeriod.range_start_utc)+' → '+timeLocal(selectedPeriod.range_end_utc_exclusive)+' (fin exclusivo)'):'';
  const stats=card('Por cerebro',dataTable(['Mercado','Entradas','Aciertos','Fallos','Precisión'],brainTable,'Resultados por cerebro'),'chart');
  const trend=card('Rendimiento',broad&&overview?trendChart(overview.periods):noData('Curva por versión y periodo','Selecciona todos los cerebros, contratos y estados para ver la serie comparable.'),'activity');
  const countText='Mostrando '+digits(rows.length)+' de '+digits(eventLedger.matching_events)+' contratos';
  return controls+summary+'<div class="glass result-facts"><strong>Precisión '+escapeHTML(accuracy)+'</strong><span>'+
    escapeHTML(digits(eventLedger.unique_fixtures)+' partidos únicos · '+digits(eventLedger.first_entries)+' primeras entradas · '+digits(eventLedger.reentries)+' reentradas')+
    '</span></div><div class="split-grid results-grid">'+stats+trend+'</div>'+
    card('Expedientes',quiet(scope)+range+quiet(countText)+(rows.length?dataTable(['Partido','Entrada','Contrato','Seguimiento / cierre','Detalle'],rows.map(eventTableRow),'Libro de contratos')+
    (eventLedger.truncated?quiet('Indicadores de todo el filtro. El listado contiene las entradas más recientes.'):'' ):noData('Sin contratos en este corte','Puedes elegir otro periodo, cerebro o versión.')),'file');
}
function resultNavigation() {
  return '<nav class="segment-row subtabs" aria-label="Origen de resultados">'+
    [['actual','Versión evaluada'],['archive','Histórico anterior V3'],['legacy','Histórico NEXT 2']].map(([k,t])=>
      '<button type="button" data-result-tab="'+k+'" aria-pressed="'+(resultTab===k)+'"'+(resultTab===k?' class="active"':'')+'>'+t+'</button>').join('')+'</nav>';
}
function renderRecovery() {
  const rows=(observations?.entries||[]).filter(a=>a.mode!=='demo'||headerStatus?.mode==='demo').slice(0,14);
  const entries=rows.map(a=>{
    const detail=supportedBrains.filter(b=>a.brains?.[b]).map(b=>shortBrains[b]+': '+humanCode(a.brains[b].reason||a.brains[b].state)).join(' · ');
    return [escapeHTML(namedMatch(a))+small(timeLocal(a.at||a.decided_at)),
      escapeHTML(detail||'Motivo no publicado'),
      badge('Sin etiqueta individual publicada','quiet'),
      matchButton(a.fixture_id,'Evidencia')];
  });
  return RecoveryPanel.slot('detail')+
    card('Observaciones del motor',quiet('Historial local de observaciones. Las etiquetas de RecoveryAI están disponibles por cohorte.')+
      (entries.length?dataTable(['Encuentro','Motivo registrado','Resultado RecoveryAI','Expediente'],entries,'Observaciones y evidencia'):
       noData('Sin observaciones recuperadas','Los ficheros y expedientes de Recovery se conservan en el diagnóstico integral.')),'recovery');
}
function calibrationChart(stats) {
  const data=(stats?.reliability_bins||[]).filter(x=>x.n>0&&Number.isFinite(x.mean_predicted)&&Number.isFinite(x.observed_frequency));
  const grid=[0,.2,.4,.6,.8,1].map(x=>{
    const px=48+198*x,py=216-183*x,k=Number(x).toFixed(1);
    return '<path d="M48 '+py+'H246 M'+px+' 33V216"/><text x="18" y="'+(py+4)+'">'+k+'</text><text x="'+px+'" y="235" text-anchor="middle">'+k+'</text>';
  }).join('');
  const dots=data.map(x=>'<circle class="trend-dot" cx="'+(48+198*x.mean_predicted)+'" cy="'+(216-183*x.observed_frequency)+
    '" r="5"><title>'+escapeHTML(pct(x.mean_predicted)+' estimado · '+pct(x.observed_frequency)+' observado · '+digits(x.unique_fixtures)+' partidos')+'</title></circle>').join('');
  return '<figure class="data-chart calibration-chart"><svg viewBox="0 0 270 263" role="img" aria-label="Frecuencia observada frente a probabilidad del modelo">'+
    grid+'<path class="ideal-line" d="M48 216 246 33"/>'+dots+
    '<text x="143" y="255" text-anchor="middle">Probabilidad del modelo</text><text x="11" y="127" text-anchor="middle" transform="rotate(-90 11 127)">Frecuencia observada</text></svg>'+
    '<figcaption>'+(data.length?'Puntos de cierres registrados · diagonal ideal.':'Diagonal ideal. Sin cierres comparables publicados.')+'</figcaption></figure>';
}
function renderLab() {
  const meta=next32Overview?.temporal_history, models=Object.entries(calibration?.model_versions||{});
  const chosen=models.find(([k])=>k===labModel)||models[0];
  const selector=models.length?selectFor('Cohorte y modelo','labModel',models.map(([k])=>[k,k]),chosen?.[0]):'';
  const modelRows=models.slice(0,24).map(([k,m])=>[
    escapeHTML(k),shortNum(m.brier_score),shortNum(m.log_loss),digits(m.resolved),digits(m.unique_fixtures)
  ]);
  const horizons=['5','10','15'].map(k=>{
    const w=meta?.goal_horizons?.[k]||{};
    return [k+' minutos',digits(w.known),digits(w.common_comparison_n),digits(w.common_unique_fixtures),shortNum(w.reference_brier),shortNum(w.challenger_brier)];
  });
  const summary='<div class="split-grid"><div>'+card('Calibración del modelo',selector+calibrationChart(chosen?.[1]),'target')+'</div><div>'+
    card('Comparación de modelos',modelRows.length?dataTable(['Modelo y evento','Brier','Log Loss','Cierres','Partidos'],modelRows,'Modelos y resultados'):
      noData('Sin modelos puntuables en el corte','El endpoint local publica los modelos cuando hay resultados comparables.'),
      'stack')+'</div></div>';
  return sectionWarning('calibration')+summary+
    card('Horizontes GOLES · comparación pareada',dataTable(['Horizonte','Etiquetas','Pares','Partidos','Brier base','Brier xG'],horizons,'Horizontes GOLES')+
      quiet('Cohorte '+(next32Overview?.evaluated_version||'por comprobar')+' · hipótesis experimentales en SHADOW.'),'clock')+
    (readiness?'<details class="glass disclosure"><summary>Preparación y límites del modelo</summary>'+renderReadiness()+'</details>':'');
}
function diagnosticProgress() {
  const state=diagnostic?.status;
  const phases={INVENTARIO:'Inventario del código',CAPTURA_SQLITE:'Captura SQLite',TRAZABILIDAD_Y_CALIBRACION:'Trazabilidad y calibración',EMPAQUETADO:'Empaquetado',COMPLETO:'Informe disponible'};
  const stage=Object.keys(phases).indexOf(diagnostic?.progress)+1;
  const display=diagnosticError|| (state==='ERROR'?'El generador informó un error. Puedes volver a ejecutarlo.':
    state==='RUNNING'?(phases[diagnostic.progress]||'En ejecución'):state==='READY'?'Informe disponible para descargar':'Listo para generar el informe');
  return '<div class="diagnostic-status" role="status"><div><strong>'+escapeHTML(display)+'</strong>'+
    (state==='RUNNING'?(stage>0?'<progress max="5" value="'+stage+'" aria-label="Etapa del diagnóstico"></progress>'+small('Etapa '+stage+' de 5'):
      '<progress aria-label="Generando diagnóstico"></progress>'):'')+'</div>'+
    (state==='READY'?'<a class="soft-button" href="/api/diagnostic/download" download>Descargar diagnóstico ZIP '+icon('arrow')+'</a>':'')+'</div>';
}
const diagnosticPeriods=[['today','Hoy'],['yesterday','Ayer'],['3d','Últimos 3 días'],['7d','Últimos 7 días'],['30d','Últimos 30 días'],['all','Histórico']];
function renderDiagnostic() {
  const h=sysHealth||dashboard?.health||{}, checks=readiness?.checks||[];
  const data=checks.find(c=>c.id==='temporal');
  const status=h.worker_active==null?'Sin lectura':h.worker_active?'En ejecución':'Detenido';
  const report=diagnostic?.status==='READY';
  const badges='<div class="diagnostic-grid">'+[
    metricCard('Motor',status,'settings',h.last_scan?'Ciclo '+shortDate(h.last_scan):''),
    metricCard('DataTruth',data?humanCode(data.status):'Por comprobar','shield',data?.label||''),
    metricCard('SQLite',report?'Informe listo':checks.length?'Lectura disponible':'Por comprobar','database','Integridad en el informe'),
    metricCard('OpenAI',humanCode(h.openai?.state||'NOT_CHECKED'),'spark'),
    metricCard('API-Football',humanCode(h.api_football?.state||'NOT_CHECKED'),'live'),
  ].join('')+'</div>';
  const hints=checks.filter(x=>x.status!=='PASS').map(x=>[
    escapeHTML(x.label||x.id),badge(x.status==='BLOCKED'?'Bloqueado':'Pendiente',x.status==='BLOCKED'?'err':'warn'),
    escapeHTML(typeof x.detail==='string'?x.detail:Object.entries(x.detail||{}).map(([k,v])=>humanCode(k)+' '+String(v)).join(' · ')),
    escapeHTML(x.status==='BLOCKED'?'Alta':'Por evaluar')
  ]);
  if(h.last_error)hints.unshift(['Motor',badge('Error registrado','err'),escapeHTML(h.last_error),'Alta']);
  const action='<div class="diagnostic-action">'+selectFor('Periodo del diagnóstico','reportPeriod',diagnosticPeriods,diagPeriod)+
    '<button type="button" id="generateReport" class="gold-button"'+(diagnosticBusy||diagnostic?.status==='RUNNING'?' disabled':'')+'>'+icon('file')+
    (diagnostic?.status==='RUNNING'?'Generando informe…':'Generar informe')+'</button></div>'+
    '<div id="reportNotice">'+diagnosticProgress()+'</div>';
  const detail='<details class="glass disclosure"><summary>Controles verificables</summary>'+renderReadiness()+'</details>'+
    '<details class="glass disclosure" id="coverageDetails"'+(visibleCoverage?' open':'')+'><summary>Cobertura por competición</summary>'+
    (coverage?renderCoverage():noData('Por consultar','Se obtiene de los registros locales al abrir esta sección.'))+'</details>';
  return sectionWarning('readiness')+badges+card('Evidencia y controles',
    (hints.length?dataTable(['Componente','Hallazgo','Evidencia registrada','Prioridad'],hints,'Controles y hallazgos'):
      noData('Sin hallazgos publicados en esta lectura','El informe ZIP contiene la matriz causal y las comprobaciones de integridad.'))+action,'activity')+detail;
}
function renderAppearance() {
  const preview=wallpapers[appearancePreview||appearance.wallpaper];
  const thumbs=Object.entries(wallpapers).map(([id,w])=>{
    const selected=appearance.wallpaper===id,pending=appearancePreview===id;
    return '<button type="button" class="wall-tile'+(selected?' selected':'')+(pending?' previewing':'')+
      '" data-wallpaper="'+id+'" aria-pressed="'+(pending||!appearancePreview&&selected)+'" title="'+escapeHTML(w.name)+'">'+
      '<img src="/assets/wallpaper-thumbs/'+w.file.replace(/\.[^.]+$/,'.jpg')+'" loading="lazy" decoding="async" alt="">'+
      (selected?'<span class="wall-check">'+icon('check')+'<span class="sr-only">Aplicado</span></span>':'')+'<span>'+escapeHTML(w.name)+'</span></button>';
  }).join('');
  const previewControls='<div class="wall-actions"><span>'+escapeHTML((appearancePreview?'Vista previa · ':'Fondo aplicado · ')+preview.name)+'</span>'+
    '<div><button type="button" id="cancelWallpaper" class="soft-button"'+(!appearancePreview?' hidden':'')+'>Cancelar</button>'+
    '<button type="button" id="applyWallpaper" class="gold-button"'+(!appearancePreview?' disabled':'')+'>Aplicar fondo</button></div></div>';
  const gallery=card('Galería de fondos','<div class="wall-gallery" aria-label="Fondos cinematográficos">'+thumbs+'</div>'+previewControls,'stack');
  const slider=(id,label,value,min,max,glyph)=>'<label class="range-row" for="'+id+'"><span>'+icon(glyph)+escapeHTML(label)+'</span><input type="range" id="'+id+
    '" min="'+min+'" max="'+max+'" value="'+value+'"><output id="'+id+'Value" for="'+id+'">'+value+'%</output></label>';
  const display=slider('backgroundBrightness','Brillo del fondo',appearance.brightness,45,145,'sun')+
    slider('panelTransparency','Transparencia de paneles',appearance.transparency,8,38,'stack')+
    '<div class="filter-row">'+selectFor('Encuadre','wallFit',[['cover','Llenar la pantalla'],['contain','Mostrar imagen completa']],appearance.fit)+
    selectFor('Modalidad','appearanceMode',[['executive','Ejecutivo'],['cinema','Cinematográfico'],['analyst','Analista']],appearance.mode)+'</div>'+
    '<div class="card-actions"><button type="button" id="resetAppearance" class="soft-button">Restaurar apariencia</button></div>';
  const cfg=publicConfig||{}, h=sysHealth||dashboard?.health||{};
  const providers='<dl class="fact-list">'+pair('Motor instalado',headerStatus?.version||'—')+pair('Interfaz','Nexus Executive 1.0')+
    pair('Modo operativo',String(cfg.mode||headerStatus?.mode||'—').toUpperCase())+
    pair('API-Football · consultas UTC',digits(h.api_daily_requests_local)+' / '+digits(cfg.api_daily_limit??h.api_daily_limit))+
    pair('Reserva API-Football',digits(h.api_daily_reserved))+pair('OpenAI',humanCode(h.openai?.state||'NOT_CHECKED'))+
    pair('Intervalo nominal',digits(cfg.tick_seconds)+' s')+pair('Contratos simultáneos',digits(cfg.max_signals))+'</dl>';
  return gallery+card('Apariencia',display,'settings')+
    '<details class="glass disclosure"><summary>Operación y presupuestos</summary>'+providers+'</details>';
}
