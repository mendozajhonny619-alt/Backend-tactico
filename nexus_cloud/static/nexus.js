'use strict';
const $ = id => document.getElementById(id);
const number = x => Number.isInteger(x) && x >= 0 ? x.toLocaleString('es-BO') : '—';
const utc = stamp => {
  const d = new Date(stamp);
  return stamp && !Number.isNaN(d.getTime()) ?
    d.toLocaleString('es-BO', {timeZone:'America/La_Paz',dateStyle:'short',timeStyle:'medium'}) + ' (Bolivia)' : null;
};
const messages = {LIVE:'Motor conectado · LIVE SHADOW',DEMO:'Modo DEMO · no usa datos en vivo',
  STALE:'Datos desactualizados',WAITING:'Esperando datos de la nube',OFFLINE:'Sin conexión con NEXUS'};
let inFlight = false;
function fill(a) {
  const phase = Object.hasOwn(messages,a.status) ? a.status : 'WAITING';
  $('state').textContent = messages[phase];
  $('state').dataset.tone = phase;
  const time = utc(a.last_source_at);
  const tick = utc(a.last_cycle_at);
  $('freshness').textContent = time ? 'Última lectura del proveedor: '+time :
    tick ? 'Último ciclo del motor: '+tick : '';
  $('evaluated').textContent = number(a.evaluated_fixtures);
  for (const [id,key] of [['goles','GOLES'],['ft','FT'],['corners','CORNERS']])
    $(id).textContent = number(a.candidates?.[key]);
  $('matches').replaceChildren();
  $('fixtures').hidden = !(a.matches_enabled && phase === 'LIVE');
  for (const m of a.matches || []) {
    const row = document.createElement('li');
    const teams = document.createElement('span');
    teams.className = 'teams';
    teams.textContent = m.home+' '+m.home_score+'–'+m.away_score+' '+m.away;
    const clock = document.createElement('small');
    clock.className = 'muted';
    clock.textContent = [m.league,m.period==='HT'?'Descanso':Number.isInteger(m.minute)?m.minute+'′':''].filter(Boolean).join(' · ');
    row.append(teams, clock); $('matches').append(row);
  }
  if (!$('fixtures').hidden && !$('matches').childElementCount) {
    const empty=document.createElement('li');
    empty.textContent='No hay partidos con marcador disponible en este momento.';
    $('matches').append(empty);
  }
}
async function poll() {
  if (inFlight || document.visibilityState === 'hidden') return;
  inFlight=true;
  const controller = new AbortController();
  const timeout = setTimeout(()=>controller.abort(), 8000);
  try {
    const r = await fetch('/api/public/status',{cache:'no-store',signal:controller.signal});
    if (!r.ok) throw Error('Estado no disponible');
    fill(await r.json());
  } catch {fill({status:'OFFLINE'});}
  finally{clearTimeout(timeout);inFlight=false;}
}
document.addEventListener('visibilitychange',poll);
poll();
setInterval(poll,30000);
