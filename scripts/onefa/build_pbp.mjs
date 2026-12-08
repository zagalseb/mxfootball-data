#!/usr/bin/env node
// Genera el play-by-play plano de la ONEFA (una fila por jugada) a partir de
// covercero.plays, usando shared/stats-lib.js del repo FOOTBALL-RANK-MX para
// todo lo que ya calcula el viewer (texto, yardas, drives, primeros downs).
// Nunca escribe en Supabase: solo lee con la anon key publica.
//
// Uso:
//   node scripts/onefa/build_pbp.mjs --lib ../FOOTBALL-RANK-MX/shared/stats-lib.js \
//        [--temporada 2026] [--game <uuid|slug>] [--incluir-no-aprobados] [--out out/]
//
// Por defecto solo entran juegos status='final' y aprobado=true.
// --incluir-no-aprobados agrega los final sin aprobar (columna `aprobado`
// dice cual es cual); sirve para probar, no para publicar.

import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

// ── Argumentos ──────────────────────────────────────────────────────────────
const args = process.argv.slice(2)
const opt = name => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : null }
const flag = name => args.includes(name)
const LIB = opt('--lib')
const TEMPORADA = opt('--temporada')
const GAME = opt('--game')
const INCLUIR_NO_APROBADOS = flag('--incluir-no-aprobados')
const OUT = opt('--out') || 'out'
if (!LIB) { console.error('Falta --lib <ruta a stats-lib.js>'); process.exit(1) }

const lib = await import(pathToFileURL(path.resolve(LIB)).href)
const {
  formatPlay, playNetYards, playTouchdown, resolvePlay, computeDrives, driveEndLabel,
  _firstDownsOnPlay, downDistLabel, isGoalToGo, flagOutcome, flagEnforcement,
} = lib

// ── Supabase (solo lectura, anon key publica) ───────────────────────────────
const SB_URL = process.env.SUPABASE_URL || 'https://rlttycaajdsqovxjdjvx.supabase.co'
const SB_KEY = process.env.SUPABASE_ANON_KEY ||
  'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InJsdHR5Y2FhamRzcW92eGpkanZ4Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODY5MTMyNDcsImV4cCI6MjEwMjQ4OTI0N30.XgFQSVBpjs6N8QdshnC_uSJc1Mql8v9ix5_BDemGuao'
const SCHEMA = process.env.SUPABASE_SCHEMA || 'covercero'
async function sb(q) {
  const res = await fetch(`${SB_URL}/rest/v1/${q}`, {
    headers: { apikey: SB_KEY, Authorization: `Bearer ${SB_KEY}`, 'Accept-Profile': SCHEMA },
  })
  if (!res.ok) throw new Error(`HTTP ${res.status} en ${q}: ${await res.text()}`)
  return res.json()
}

// ── Utilidades ──────────────────────────────────────────────────────────────
const UUID_RE = /^[0-9a-f-]{36}$/i
const clockSecs = c => {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(c ?? '').trim())
  return m ? +m[1] * 60 + +m[2] : null
}
// Referencia de jugador → nombre, numero e id (dos formatos conviven en play_data).
function ref(r) {
  if (Array.isArray(r)) r = r[0]
  if (!r || typeof r !== 'object') return { name: null, jersey: null, id: null }
  const name = [r.nombre, r.apellido].filter(Boolean).join(' ').trim() || (r.name || '').trim() || null
  return { name, jersey: r.number ?? null, id: r.id ?? r.player_id ?? null }
}
// Yardas que le faltan a `team` para anotar desde `spot` ({team, yard}).
const toGoal = (team, spot) => (spot && spot.team != null && spot.yard != null)
  ? (spot.team === team ? 100 - spot.yard : spot.yard) : null

// Castigos aceptados de una jugada (flag_1/flag_2, o la jugada PENALTY sola).
function acceptedFlags(p) {
  if (p.play_type === 'PENALTY') {
    if (p.penalty_result !== 'accepted') return []
    return [{ n: 0, team: p.penalty_team, infraction: p.penalty_infraction, enforced: 'previous',
              timing: 'dead', new_los: p.penalty_new_los, foul_spot: null, by: p.penalty_by,
              down_result: p.penalty_down_result }]
  }
  return [1, 2].filter(n => flagEnforcement(p, n)).map(n => ({
    n, team: p[`flag_${n}_team`], infraction: p[`flag_${n}_infraction`], enforced: flagEnforcement(p, n),
    timing: p[`flag_${n}_timing`] ?? null, new_los: p[`flag_${n}_new_los`] ?? null,
    foul_spot: p[`flag_${n}_foul_spot`] ?? null, by: p[`flag_${n}_by`], down_result: p[`flag_${n}_down_result`],
  }))
}
const anyFlag = p => p.play_type === 'PENALTY' || [1, 2].some(n => p[`flag_${n}_infraction`])

const yardText = fp => (fp && fp.team != null && fp.yard != null)
  ? (fp.yard === 50 ? '50' : `${fp.team} ${fp.yard}`) : null

// Catalogo estilo ESPN (type.text) para poder reusar modelos/pipelines de sportsdataverse.
function typeText(p, td) {
  switch (p.play_type) {
    case 'RUSH': return td ? 'Rushing Touchdown' : 'Rush'
    case 'PASS': {
      const r = p.pass_result
      if (r === 'sack') return 'Sack'
      if (r === 'scramble') return td ? 'Rushing Touchdown' : 'Rush'
      if (r === 'intercepted') return 'Pass Interception Return'
      if (r === 'complete') return td ? 'Passing Touchdown' : 'Pass Reception'
      return 'Pass Incompletion'
    }
    case 'KICK':
      if (p.kick_type === 'field_goal') {
        if (p.fg_result === 'good') return 'Field Goal Good'
        if (p.fg_result === 'blocked') return 'Blocked Field Goal'
        return 'Field Goal Missed'
      }
      return p.kickoff_result === 'returned' ? 'Kickoff Return (Offense)' : 'Kickoff'
    case 'PUNT': return p.punt_result === 'blocked' ? 'Blocked Punt' : 'Punt'
    case 'PENALTY': return 'Penalty'
    case 'PAT_TRY': return 'Extra Point'
    case 'SNAP_FUMBLE':
      return p.snap_fumble_recovery_team && p.snap_fumble_recovery_team !== p.possession
        ? 'Fumble Recovery (Opponent)' : 'Fumble Recovery (Own)'
    default: return p.play_type
  }
}

// ── Juegos ──────────────────────────────────────────────────────────────────
const teams = await sb('teams?select=id,abreviatura')
const abbrById = Object.fromEntries(teams.map(t => [t.id, t.abreviatura]))

let gq = 'games?select=id,slug,temporada,semana,status,aprobado,home_team_id,away_team_id,score_home,score_away,kickoff&status=eq.final'
if (!INCLUIR_NO_APROBADOS) gq += '&aprobado=is.true'
if (TEMPORADA) gq += `&temporada=eq.${encodeURIComponent(TEMPORADA)}`
if (GAME) gq += UUID_RE.test(GAME) ? `&id=eq.${GAME}` : `&slug=eq.${encodeURIComponent(GAME.toUpperCase())}`
const games = await sb(gq)
if (!games.length) { console.error('No hay juegos que cumplan el filtro.'); process.exit(1) }

// ── Una fila por jugada ─────────────────────────────────────────────────────
const rows = []
for (const g of games) {
  const raw = await sb(`plays?select=*&game_id=eq.${g.id}&order=seq.asc`)
  const plays = raw.map(({ play_data, ...rest }) => ({ ...rest, ...(play_data || {}) }))
                   .filter(p => p.play_type !== 'GAME_CTRL')
  if (!plays.length) continue
  const home = abbrById[g.home_team_id], away = abbrById[g.away_team_id]
  const other = t => (t === home ? away : t === away ? home : null)

  // Drives (mismo calculo que el viewer)
  const drives = computeDrives(plays, home, away)
  const driveOf = new Map()
  drives.forEach((d, i) => {
    const result = driveEndLabel(d.plays, i === drives.length - 1, plays[0].teams)
    d.plays.forEach((p, j) => driveOf.set(p.id, { n: i + 1, j: j + 1, pos: d.possession, result }))
  })

  let seriesStart = null
  plays.forEach((p0, i) => {
    const p = resolvePlay(p0)
    const next = plays[i + 1]
    const pos = p.possession, def = other(pos)
    const td = playTouchdown(p)
    const yds = playNetYards(p)
    if (p.down === 1) seriesStart = p.yardline_100
    const fd = _firstDownsOnPlay(p, seriesStart)
    const fo = flagOutcome(p)
    const homeScore = p.score_home ?? 0, awayScore = p.score_away ?? 0
    const endHome = next ? (next.score_home ?? 0) : (g.score_home ?? homeScore)
    const endAway = next ? (next.score_away ?? 0) : (g.score_away ?? awayScore)
    const scored = endHome !== homeScore || endAway !== awayScore
    const lostFumble = (p.fumble_recovery_team && p.fumble_recovery_team !== pos) ||
      (p.snap_fumble_recovery_team && p.snap_fumble_recovery_team !== pos)
    const isScrimmage = ['RUSH', 'PASS', 'SNAP_FUMBLE'].includes(p.play_type)
    const flags = acceptedFlags(p)
    const lastFlag = flags[flags.length - 1] || null
    const pen = lastFlag?.infraction || p.penalty_infraction || p.flag_1_infraction || null
    // ── Yardas (definicion PFF: ver docs/net_yards.md) ──────────────────────
    // yards: lo que avanzo la jugada (stats-lib: corta en el spot foul; si un
    //        castigo la anula conserva lo corrido y no_play=true; 0 en incompletos;
    //        hasta la goal line en TD).
    // net_yards: de la LOS de esta jugada a la LOS de la siguiente, desde la
    //        perspectiva del equipo que tenia el balon. Nunca vacio.
    const incompleta = p.play_type === 'PASS' && !['complete', 'sack', 'scramble', 'intercepted'].includes(p.pass_result)
    const startToGoal = toGoal(pos, p.field_pos) ?? p.yardline_100
    // Jugada anulada por castigo: yards conserva lo que se corrio (no_play=true
    // indica que no cuenta para estadisticas), como en el ejemplo del holding.
    const voidedYards = fo?.voided && p.at ? startToGoal - toGoal(pos, p.at) : 0
    const yardsGained = p.play_type === 'PENALTY' ? 0
      : isScrimmage ? (fo?.voided ? (incompleta ? 0 : voidedYards) : (yds ?? (p.play_type === 'PASS' ? 0 : null)))
      : null
    const newLos = lastFlag?.new_los || null
    const afterToGoal = newLos ? toGoal(pos, newLos) : null
    const fumble = !!lib._fumbleOccurred?.(p) || p.result === 'fumble'
    const half = q => (q <= 2 ? 1 : q <= 4 ? 2 : `OT${q}`)
    const nextHomeS = next ? (next.score_home ?? 0) : (g.score_home ?? 0)
    const nextAwayS = next ? (next.score_away ?? 0) : (g.score_away ?? 0)
    const scorer = nextHomeS > (p.score_home ?? 0) ? home : nextAwayS > (p.score_away ?? 0) ? away : null
    const fgGood = p.play_type === 'KICK' && p.kick_type === 'field_goal' && p.fg_result === 'good'
    const sameHalf = next && half(next.quarter) === half(p.quarter) && next.play_type !== 'PAT_TRY'
    let net = null, netRule = null
    if (p.play_type === 'PAT_TRY') { net = 0; netRule = 'pat' }
    else if (fgGood) { net = 0; netRule = 'fg_bueno' }
    else if (p.pass_result === 'intercepted' && !fo?.voided) { net = 0; netRule = 'intercepcion' }
    else if (incompleta && !flags.length) { net = 0; netRule = 'incompleto' }
    else if (scorer && scorer === pos && td) { net = startToGoal; netRule = 'td' }
    else if (scorer && scorer !== pos && p.result === 'safety') { net = startToGoal - 100; netRule = 'safety' }
    else if (scorer && scorer !== pos && td === false && !fgGood && p.play_type !== 'PAT_TRY' && (nextHomeS + nextAwayS) - ((p.score_home ?? 0) + (p.score_away ?? 0)) >= 6) {
      // TD de la defensa (regreso de fumble/patada bloqueada): hasta donde se perdio el balon
      const rec = p.fumble_recovered_at || p.punt_recovered_at
      net = rec ? startToGoal - toGoal(pos, rec) : startToGoal - 100; netRule = 'td_defensa'
    }
    else if (sameHalf && next.field_pos) { net = startToGoal - toGoal(pos, next.field_pos); netRule = 'los_siguiente' }
    else {
      // Ultima jugada de la mitad: hasta donde termino esta jugada
      const end = newLos || p.at || p.punt_fair_catch_at || p.punt_downed_at || p.punt_oob_at || p.kick_return_at || p.kicked_to
      net = end ? startToGoal - toGoal(pos, end) : (yardsGained ?? 0); netRule = end ? 'fin_de_jugada' : 'sin_spot'
    }
    // Patadas
    let kickYards = null, returnYards = null
    if (p.play_type === 'KICK' && p.kick_type === 'kickoff' || p.play_type === 'PUNT') {
      const recv = other(pos)
      const caught = p.play_type === 'PUNT'
        ? (p.punt_kicked_to || p.punt_fair_catch_at || p.punt_downed_at || p.punt_oob_at)
        : (p.kicked_to || p.kickoff_oob_at)
      const retEnd = p.play_type === 'PUNT' ? p.punt_return_at : p.kick_return_at
      if (caught) kickYards = startToGoal - toGoal(pos, caught)
      else if (p.punt_result === 'touchback' || p.kickoff_result === 'touchback') kickYards = startToGoal
      if (caught && retEnd) returnYards = toGoal(recv, caught) - toGoal(recv, retEnd)
    }
    if (p.play_type === 'KICK' && p.kick_type === 'field_goal') kickYards = p.kick_distance ?? null
    // Castigo: la parte de net_yards que viene de castigos (positiva = a favor
    // del equipo que tenia el balon al empezar).
    let ydsPenalty = 0
    if (flags.length) {
      const isKick = p.play_type === 'PUNT' || (p.play_type === 'KICK' && p.kick_type === 'kickoff')
      if (fo?.voided || p.play_type === 'PENALTY') ydsPenalty = net                     // no play: todo es castigo
      else if (isKick) {                                                                 // desde el foul spot o el fin del regreso
        const before = lastFlag.foul_spot || (p.play_type === 'PUNT' ? p.punt_return_at : p.kick_return_at) ||
          (p.play_type === 'PUNT' ? (p.punt_kicked_to || p.punt_fair_catch_at) : p.kicked_to)
        ydsPenalty = before && afterToGoal != null ? toGoal(pos, before) - afterToGoal : null
      }
      else if (!fumble && p.pass_result !== 'intercepted') ydsPenalty = net - (yardsGained ?? 0)
      else ydsPenalty = afterToGoal != null ? startToGoal - afterToGoal - (yardsGained ?? 0) : null
    }
    // Revision: sin castigo, fumble ni patada, net_yards debe ser igual a yards.
    // En un castigo solo, net_yards debe coincidir con la nueva LOS capturada.
    let netCheck = null
    if (netRule === 'incompleto' && sameHalf && next.field_pos && next.possession === pos) {
      netCheck = startToGoal === toGoal(pos, next.field_pos) ? 'ok' : 'revisar'   // la LOS no debe moverse
    }
    if (netRule === 'los_siguiente') {
      if (isScrimmage && !flags.length && !fumble) netCheck = net === yardsGained ? 'ok' : 'revisar'
      else if (flags.length && afterToGoal != null && !fumble) netCheck = (startToGoal - afterToGoal) === net ? 'ok' : 'revisar'
    }
    const drv = driveOf.get(p0.id) || {}
    const qbL = p.qbmap_launch, qbT = p.qbmap_target
    const passer = ref(p.pass_by), rusher = ref(p.rush_by ?? (p.pass_result === 'scramble' || p.pass_result === 'sack' ? p.pass_by : null))
    const receiver = ref(p.received_by), target = ref(p.intended_for ?? p.received_by)
    const tacklers = Array.isArray(p.tackle_by) ? p.tackle_by : (p.tackle_by ? [p.tackle_by] : [])
    const t1 = ref(tacklers[0]), t2 = ref(tacklers[1])
    const kicker = ref(p.kicked_by), punter = ref(p.punted_by)
    const returner = ref(p.kick_returned_by ?? p.punt_returned_by ?? p.returned_by)
    const sack = ref(p.sack_by), intc = ref(p.intercepted_by), pbu = ref(p.broken_up_by), hurry = ref(p.qb_hurried_by)
    const penP = ref(lastFlag?.by ?? p.penalty_by ?? p.flag_1_by)

    rows.push({
      // identificacion
      season: g.temporada ?? (g.kickoff ? String(new Date(g.kickoff).getFullYear()) : null), week: g.semana, game_id: g.id, game_slug: g.slug ?? null,
      aprobado: g.aprobado === true, home_team: home, away_team: away,
      play_id: p0.id, seq: p.seq, game_play_number: i + 1,
      drive_number: drv.n ?? null, drive_play_number: drv.j ?? null, drive_result: drv.result ?? null,
      // situacion al inicio
      period: p.quarter, clock: p.clock, clock_secs_rem_qtr: clockSecs(p.clock),
      pos_team: pos, def_pos_team: def, pos_is_home: pos === home,
      down: p.down >= 1 ? p.down : null, distance: p.down >= 1 ? p.distance : null,
      yardline_100: p.yardline_100, yard_line_text: yardText(p.field_pos),
      down_distance_text: p.down >= 1 ? downDistLabel(p.down, p.distance, pos, p.field_pos) : null,
      goal_to_go: p.down >= 1 ? isGoalToGo(p.down, p.distance, pos, p.field_pos) : null,
      home_score: homeScore, away_score: awayScore,
      pos_score_diff_start: pos === home ? homeScore - awayScore : awayScore - homeScore,
      // jugada
      play_type: p.play_type, play_result: p.result ?? null, pass_result: p.pass_result ?? null,
      kick_type: p.kick_type ?? null, type_text: typeText(p, td), text: formatPlay(p0),
      yards: yardsGained, net_yards: net, net_yards_rule: netRule, net_check: netCheck,
      yds_penalty: ydsPenalty, kick_yards: kickYards, return_yards: returnYards,
      net_yards_db: p0.net_yards ?? null,
      scrimmage_play: isScrimmage, rush: p.play_type === 'RUSH' || ['scramble'].includes(p.pass_result),
      pass: p.play_type === 'PASS' && p.pass_result !== 'scramble',
      complete: p.pass_result === 'complete', sack: p.pass_result === 'sack',
      touchdown: td, scoring_play: scored, first_down: fd > 0,
      interception: p.pass_result === 'intercepted', fumble_lost: !!lostFumble,
      turnover: p.pass_result === 'intercepted' || !!lostFumble,
      no_play: !!fo?.voided, kneel: p.result === 'kneel',
      fg_result: p.fg_result ?? null, pat_result: p.pat_kick_result ?? null,
      kick_distance: p.kick_distance ?? null,
      // castigos
      penalty_flag: anyFlag(p), penalty_accepted: flags.length > 0, penalty_count: flags.length,
      penalty_code: pen?.code ?? null, penalty_label: pen?.label ?? null,
      penalty_team: lastFlag?.team ?? p.penalty_team ?? p.flag_1_team ?? null,
      penalty_on_offense: lastFlag ? lastFlag.team === pos : null,
      penalty_result: p.play_type === 'PENALTY' ? (p.penalty_result ?? null) : (p.flag_2_result ? `${p.flag_1_result}/${p.flag_2_result}` : (p.flag_1_result ?? null)),
      penalty_enforced: lastFlag?.enforced ?? null, penalty_timing: lastFlag?.timing ?? null,
      penalty_down_result: lastFlag?.down_result ?? null,
      penalty_foul_spot_yardline_100: lastFlag?.foul_spot ? toGoal(pos, lastFlag.foul_spot) : null,
      penalty_new_los_yardline_100: afterToGoal,
      penalty_player_name: penP.name, penalty_player_jersey: penP.jersey,
      // jugadores
      passer_player_name: passer.name, passer_player_jersey: passer.jersey, passer_player_id: passer.id,
      rusher_player_name: rusher.name, rusher_player_jersey: rusher.jersey, rusher_player_id: rusher.id,
      receiver_player_name: receiver.name, receiver_player_jersey: receiver.jersey, receiver_player_id: receiver.id,
      target_player_name: target.name, target_player_jersey: target.jersey,
      sack_player_name: sack.name, sack_player_jersey: sack.jersey,
      interception_player_name: intc.name, interception_player_jersey: intc.jersey,
      pass_breakup_player_name: pbu.name, pass_breakup_player_jersey: pbu.jersey,
      qb_hurry_player_name: hurry.name, qb_hurry_player_jersey: hurry.jersey,
      tackler_1_player_name: t1.name, tackler_1_player_jersey: t1.jersey,
      tackler_2_player_name: t2.name, tackler_2_player_jersey: t2.jersey,
      kicker_player_name: kicker.name, kicker_player_jersey: kicker.jersey,
      punter_player_name: punter.name, punter_player_jersey: punter.jersey,
      returner_player_name: returner.name, returner_player_jersey: returner.jersey,
      // QB Map (coordenadas absolutas 0-100 del campo, cuando existen)
      qbmap_launch_abs: qbL?.abs ?? null, qbmap_launch_lat: qbL?.lat ?? null,
      qbmap_target_abs: qbT?.abs ?? null, qbmap_target_lat: qbT?.lat ?? null,
      // situacion al final (= inicio de la siguiente jugada)
      end_pos_team: next?.possession ?? null,
      end_down: next && next.down >= 1 ? next.down : null,
      end_distance: next && next.down >= 1 ? next.distance : null,
      end_yardline_100: next?.yardline_100 ?? null,
      end_home_score: endHome, end_away_score: endAway,
    })
  })

}

const malas = rows.filter(r => r.net_check === 'revisar')
console.log(`Revision de yardas: ${rows.filter(r => r.net_check === 'ok').length} ok, ${malas.length} a revisar`)
for (const r of malas) console.log(`  REVISAR ${r.game_slug || r.game_id} seq ${r.seq}: yards ${r.yards}, net ${r.net_yards} | ${r.text}`)

// ── Salida ──────────────────────────────────────────────────────────────────
fs.mkdirSync(OUT, { recursive: true })
const cols = Object.keys(rows[0])
const esc = v => {
  if (v == null) return ''
  const s = String(v)
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}
const writeCsv = (file, rs) =>
  fs.writeFileSync(file, [cols.join(','), ...rs.map(r => cols.map(c => esc(r[c])).join(','))].join('\n') + '\n')
if (GAME) {
  const csvPath = path.join(OUT, `onefa_pbp_${games[0].slug || games[0].id}.csv`)
  writeCsv(csvPath, rows)
  console.log(`OK: ${rows.length} jugadas, ${cols.length} columnas -> ${csvPath}`)
} else {
  // Un archivo por temporada: onefa_pbp_2026.csv (como play_by_play_2024 de sportsdataverse)
  const bySeason = Map.groupBy(rows, r => r.season ?? 'sin_temporada')
  for (const [season, rs] of bySeason) {
    const csvPath = path.join(OUT, `onefa_pbp_${season}.csv`)
    writeCsv(csvPath, rs)
    console.log(`OK: temporada ${season}: ${rs.length} jugadas de ${new Set(rs.map(r => r.game_id)).size} juego(s) -> ${csvPath}`)
  }
}
