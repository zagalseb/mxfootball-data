"""Genera onefa/schedule/onefa_schedule.parquet: una fila por partido de la ONEFA.

Lee covercero.games de Supabase (solo lectura, anon key publica) y traduce los
equipos a los ids de mxfootball con data-raw/onefa/covercero_team_crosswalk.csv.
Excluye los juegos de prueba (semana = 'TEST').

Uso (desde la raiz del repo):
    python scripts/onefa/build_schedule.py
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
CROSSWALK = ROOT / "data-raw" / "onefa" / "covercero_team_crosswalk.csv"
TEAMS = ROOT / "data-raw" / "onefa" / "teams.csv"
SALIDA = ROOT / "onefa" / "schedule" / "onefa_schedule.parquet"

SB_URL = os.environ.get("SUPABASE_URL", "https://rlttycaajdsqovxjdjvx.supabase.co")
SB_KEY = os.environ.get(
    "SUPABASE_ANON_KEY",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InJsdHR5Y2FhamRzcW92eGpkanZ4Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODY5MTMyNDcsImV4cCI6MjEwMjQ4OTI0N30.XgFQSVBpjs6N8QdshnC_uSJc1Mql8v9ix5_BDemGuao",
)
SCHEMA = os.environ.get("SUPABASE_SCHEMA", "covercero")
POSTEMPORADA = ["QF", "SF", "F"]          # en este orden
NOMBRE_RONDA = {"QF": "Cuartos de final", "SF": "Semifinal", "F": "Final"}


def sb(path: str):
    req = urllib.request.Request(
        f"{SB_URL}/rest/v1/{path}",
        headers={"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}", "Accept-Profile": SCHEMA},
    )
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def main() -> int:
    games = pd.DataFrame(sb(
        "games?select=id,slug,temporada,semana,status,aprobado,home_team_id,away_team_id,"
        "score_home,score_away,kickoff,hora,sede&semana=neq.TEST"
    ))
    # Que datos hay de cada juego
    con_pbp = {r["game_id"] for r in sb("plays?select=game_id&seq=eq.1")}
    con_box = {r["game_id"] for r in sb("team_game_stats_manual?select=game_id")}
    con_box |= {r["game_id"] for r in sb("player_game_stats_manual?select=game_id")}

    cw = pd.read_csv(CROSSWALK)
    team_of = dict(zip(cw.covercero_team_id, cw.id))
    teams = pd.read_csv(TEAMS).set_index("id")

    faltan = sorted((set(games.home_team_id) | set(games.away_team_id)) - set(team_of))
    if faltan:
        print("No se genero el calendario. Equipos de covercero sin id en el crosswalk:")
        for t in faltan:
            print(f"  - {t}")
        return 1

    df = pd.DataFrame()
    df["season"] = games.temporada.fillna(pd.to_datetime(games.kickoff, utc=True).dt.year.astype("Int64").astype("string"))
    df["week"] = games.semana
    df["season_type"] = games.semana.map(lambda s: "postseason" if s in POSTEMPORADA else "regular")
    df["round"] = games.semana.map(NOMBRE_RONDA)
    # Orden de semanas: las numericas y despues QF, SF, F
    reg = pd.to_numeric(games.semana, errors="coerce")
    df["week_order"] = reg
    for s in df.season.unique():
        m = df.season == s
        top = int(reg[m].max()) if reg[m].notna().any() else 0
        for i, r in enumerate(POSTEMPORADA, start=1):
            df.loc[m & (games.semana == r), "week_order"] = top + i
    df["week_order"] = df["week_order"].astype("Int64")
    df["game_id"] = games.id
    df["game_slug"] = games.slug
    kick = pd.to_datetime(games.kickoff, utc=True).dt.tz_convert("America/Mexico_City")
    df["date"] = kick.dt.date.astype("string")
    df["kickoff"] = kick
    df["status"] = games.status
    df["aprobado"] = games.aprobado.astype("boolean")
    df["home_team_id"] = games.home_team_id.map(team_of)
    df["away_team_id"] = games.away_team_id.map(team_of)
    df["home_team"] = df.home_team_id.map(teams.nombre_corto)
    df["away_team"] = df.away_team_id.map(teams.nombre_corto)
    df["home_abbr"] = df.home_team_id.map(teams.abreviatura)
    df["away_abbr"] = df.away_team_id.map(teams.abreviatura)
    final = games.status == "final"
    df["home_score"] = games.score_home.where(final).astype("Int64")
    df["away_score"] = games.score_away.where(final).astype("Int64")
    df["margin"] = (df.home_score - df.away_score).astype("Int64")
    df["winner_team_id"] = pd.Series(pd.NA, index=df.index, dtype="string")
    df.loc[final & (df.margin > 0), "winner_team_id"] = df.home_team_id
    df.loc[final & (df.margin < 0), "winner_team_id"] = df.away_team_id
    df["conference_game"] = (df.home_team_id.map(teams.conferencia) == df.away_team_id.map(teams.conferencia)).astype("boolean")
    df["venue"] = games.sede
    df["has_pbp"] = games.id.isin(con_pbp).astype("boolean")
    df["has_box"] = (games.id.isin(con_box) | games.id.isin(con_pbp)).astype("boolean")

    texto = ["season", "week", "season_type", "round", "game_id", "game_slug", "status", "home_team_id",
             "away_team_id", "home_team", "away_team", "home_abbr", "away_abbr", "venue"]
    df[texto] = df[texto].astype("string")
    df = df.sort_values(["season", "week_order", "kickoff", "home_team_id"]).reset_index(drop=True)

    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(SALIDA, index=False)
    print(f"OK: {len(df)} partidos -> {SALIDA.relative_to(ROOT)}")
    print(df.groupby(["season", "season_type", "status"]).size().to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
