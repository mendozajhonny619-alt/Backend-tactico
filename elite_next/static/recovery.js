'use strict';
/* Presentation only. Read the local observer snapshot, never issue provider calls. */
const RecoveryPanel = (()=>{
 let snapshot=null, problem='', pending=false;
 const staleMs=120000;
 const esc=v=>String(v??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const number=v=>Number.isSafeInteger(v)&&v>=0?v.toLocaleString('es-BO'):'—';
 const validMap=v=>!!v&&typeof v==='object'&&!Array.isArray(v);
 const count=(m,k)=>validMap(m)?number(Object.prototype.hasOwnProperty.call(m,k)?m[k]:0):'—';
 const time=t=>{const d=new Date(t||'invalid');return Number.isFinite(d.getTime())?new Intl.DateTimeFormat('es-BO',{timeZone:'America/La_Paz',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(d)+' (BO)':'Sin registro';};
 const recent=(t,now)=>{const delta=now-new Date(t||'invalid').getTime();return Number.isFinite(delta)&&delta>=-30000&&delta<=staleMs;};
 const states={RUNNING:'En ejecución',WAITING:'Esperando primer ciclo',PAUSED_BY_USER:'Pausado por el usuario',STOPPED:'Detenido',DISABLED_DEMO_OR_NOT_CONFIGURED:'No activo en DEMO o sin configuración LIVE',DISABLED_KEEPER_UNAVAILABLE:'No se pudo abrir la conexión de lectura',DEFERRED_SQLITE_BUSY_OR_READ_ERROR:'Lectura aplazada',BLOCKED_CHECK_SOURCE_OR_COHORT:'Revisión de origen o cohorte requerida',DEGRADED_CHAMPION_UNCHANGED:'Observador parcialmente disponible',OBSERVER_ERROR_CHAMPION_UNCHANGED:'Error del observador'};
 const state=s=>states[s]||'Estado no confirmado';
 const tag=(v,t='quiet')=>`<span class="badge ${t}">${esc(v)}</span>`;
 const box=(label,value,note='')=>`<div class="vi-summary"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></div>`;
 const card=(title,note,body,action='')=>`<section class="vi-card"><div class="vi-heading"><div><h2>${esc(title)}</h2><p>${esc(note)}</p></div>${action}</div>${body}</section>`;
 const cohorts=(j,name,now)=>{const c=j?.cohorts?.[name];return c?.status==='RUNNING'&&recent(c.summary_at,now)&&validMap(c.counts)?c:null;};
 const labelNames={WON:'Aciertos observados',LOST:'Fallos observados',PENDING_LABEL:'Pendientes de resultado',NOT_CHECKED:'Todavía sin comprobar',UNKNOWN:'Resultado desconocido o contradictorio',UNSEALED:'Registro sin sello válido',CHAMPION_SAME_CONTRACT:'Mismo contrato observado en campeón',NOT_OBSERVED_BY_LABEL_CHECK:'No observado hasta la última comprobación',groups_seen:'Grupos observados',included:'Grupos incluidos',not_included:'Grupos no seleccionados'};
 const countsTable=(m,keys,overrides={})=>`<dl class="rp-counts">${keys.map(k=>`<div><dt>${esc(overrides[k]||labelNames[k]||k)}</dt><dd>${esc(count(m,k))}</dd></div>`).join('')}</dl>`;
 const labelKeys=['WON','LOST','PENDING_LABEL','NOT_CHECKED','UNKNOWN','UNSEALED'];
 function render(j,err,detail=false,now=Date.now()){
  const fresh=!!j&&!err&&j.status==='RUNNING'&&recent(j.last_cycle_at,now);
  const a=fresh?cohorts(j,'sample_1b',now):null,b=fresh?cohorts(j,'policy_1c',now):null;
  const status=err?'Sin conexión con RecoveryAI':!j?'Conectando con el observador':j.status==='RUNNING'&&!fresh?'Estado sin actualización reciente':state(j.status);
  const statusTag=tag(status,fresh?'ok':'warn');
  const description='Observación experimental · Sin autoridad sobre MasterDecisionAI · Sin publicación oficial';
  const main=card('OpportunityRecoveryAI',description,`<div class="rp-status">${statusTag}<span>Último ciclo: ${esc(time(j?.last_cycle_at))}</span></div><div class="vi-stat-grid rp-grid">${box('Grupos observados',count(a?.counts,'groups_seen'),'Muestreo de descartes, fase 1B')}${box('Grupos incluidos',count(a?.counts,'included'),'No equivale a partidos únicos')}${box('Cierres del retador',b?number(b.closed_n):'—','Solo resultados WON / LOST')}${box('Consultas extra',fresh&&j.provider_calls===0&&j.openai_calls===0?'0':'—','API-Football + OpenAI · observador')}</div><p class="rp-note">${esc(!fresh?'No se muestran cifras como actuales si el observador está desconectado, pausado o sin datos recientes.':!a||!b?'Alguna cohorte todavía no tiene un resumen reciente.': 'Los descartes y las hipótesis se registran por separado. No se modifican las decisiones de NEXT 3.0.')}</p>`,detail?'':'<button type="button" class="small-button" data-view="recovery">Ver aprendizaje ↗</button>');
  if(!detail)return main;
  const sample=card('Fase 1B · Aprendizaje de descartes','Los grupos de contratos pueden compartir el mismo partido.',countsTable(a?.counts,['groups_seen','included','not_included',...labelKeys])+`<p class="rp-note">${esc(a?'Resumen: '+time(a.summary_at):'Esperando un resumen válido.')} · Cursor inicial: ${esc(a?number(a.initial_cursor):'—')} · Actual: ${esc(a?number(a.cursor):'—')}</p>`);
  const retador=card('Fase 1C · Retador CÓRNERS','Hipótesis fija: analizar evidencia certificada entre los minutos 25 y 29. No es entrenamiento ni una mejora demostrada.',countsTable(b?.counts,labelKeys)+`<h3>Coincidencia con el campeón</h3>${countsTable(b?.champion_overlap,['CHAMPION_SAME_CONTRACT','NOT_OBSERVED_BY_LABEL_CHECK','UNKNOWN'],{UNKNOWN:'Coincidencia no comprobada'})}<p class="rp-note">${esc(b?'Resumen: '+time(b.summary_at):'Esperando un resumen válido.')} · Cursor inicial: ${esc(b?number(b.initial_cursor):'—')} · Actual: ${esc(b?number(b.cursor):'—')}</p><p class="rp-note">La ausencia de coincidencia hasta la última comprobación no prueba una oportunidad recuperable.</p>`);
  const safety=card('Protección del campeón','Los resultados experimentales no se suman al historial del campeón.',`<div class="rp-status">${tag('MasterDecisionAI · autoridad del campeón','neutral')}${tag('Retador · sin promoción','warn')}</div><p class="rp-note">Los cierres pendientes o desconocidos no son fallos. Los resultados observados pueden tener sesgo por ausencia de cierres. No se declara superioridad predictiva.</p><a class="rp-tech" href="/api/next31/recovery">Abrir diagnóstico técnico (JSON)</a>`);
  return main+`<div class="vi-columns rp-columns">${sample}${retador}</div>`+safety;
 }
 function slot(kind){return `<div id="recovery-v31" data-rp-kind="${kind==='detail'?'detail':'summary'}"></div>`;}
 function paint(){const el=document.getElementById('recovery-v31');if(el)el.innerHTML=render(snapshot,problem,el.dataset.rpKind==='detail');}
 async function update(){if(pending)return;pending=true;let timer;try{const controller=typeof AbortController==='function'?new AbortController():null;if(controller)timer=setTimeout(()=>controller.abort(),10000);const r=await fetch('/api/recovery',{cache:'no-store',...(controller?{signal:controller.signal}:{})});if(!r.ok)throw Error('HTTP '+r.status);const j=await r.json();if(!validMap(j)||typeof j.status!=='string')throw Error('Contrato');snapshot=j;problem='';}catch(_){problem='Sin conexión';}finally{if(timer)clearTimeout(timer);pending=false;paint();}}
 return {slot,paint,render,update};
})();
