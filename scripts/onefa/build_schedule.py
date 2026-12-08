"""Genera el calendario de la ONEFA y los grupos por temporada:

    onefa/schedule/onefa_schedule.parquet          una fila por partido
    onefa/team_seasons/onefa_team_seasons.parquet  conferencia y grupo de cada equipo por temporada

Fuentes:
  - covercero.games (Supabase, solo lectura): temporadas que se capturan ahi (2026 en adelante).
    Equipos traducidos con data-raw/onefa/covercero_team_crosswalk.csv. Sin juegos de prueba.
  - data-raw/onefa/schedule_historico.csv y team_seasons.csv: temporadas pasadas (Liga Mayor WIKI,
    ver scripts/onefa/import_wiki.py). Incluye la CONADEIP 2018-2019 con league = 'CONADEIP'.
  Si una temporada existe en covercero, se usa covercero y se ignora el historico de esa temporada.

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
RAW = ROOT / "data-raw" / "onefa"
SALIDA = ROOT / "onefa" / "schedule" / "onefa_schedule.parquet"
SALIDA_TS = ROOT / "onefa" / "team_seasons" / "onefa_team_seasons.parquet"

SB_URL = os.environ.get("SUPABASE_URL", "https://rlttycaajdsqovxjdjvx.supabase.co")
SB_KEY = os.environ.get(
    "SUPABASE_ANON_KEY",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InJsdHR5Y2FhamRzcW92eGpkanZ4Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODY5MTMyNDcsImV4cCI6MjEwMjQ4OTI0N30.XgFQSVBpjs6N8QdshnC_uSJc1Mql8v9ix5_BDemGuao",
)
SCHEMA = os.environ.get("SUPABASE_SCHEMA", "covercero")
POSTEMPORADA = ["WC", "QF", "SF", "F"]          # en este orden
NOMBRE_RONDA = {"WC": "Wild Card", "QF": "Cuartos de final", "SF": "Semifinal", "F": "Final"}


def sb(path: str):
    req = urllib.request.Request(
        f"{SB_URL}/rest/v1/{path}",
        headers={"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}", "Accept-Profile": SCHEMA},
    )
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def desde_covercero(teams: pd.DataFrame) -> pd.DataFrame:
    games = pd.DataFrame(sb(
        "games?select=id,slug,temporada,semana,status,aprobado,home_team_id,away_team_id,"
        "score_home,score_away,kickoff,sede&semana=neq.TEST"
    ))
    con_pbp = {r["game_id"] for r in sb("plays?select=game_id&seq=eq.1")}
    con_box = {r["game_id"] for r in sb("team_game_stats_manual?select=game_id")}
    con_box |= {r["game_id"] for r in sb("player_game_stats_manual?select=game_id")}

    cw = pd.read_csv(RAW / "covercero_team_crosswalk.csv")
    team_of = dict(zip(cw.covercero_team_id, cw.id))
    faltan = sorted((set(games.home_team_id) | set(games.away_team_id)) - set(team_of))
    if faltan:
        raise SystemExit("Equipos de covercero sin id en covercero_team_crosswalk.csv:\n  - " + "\n  - ".join(faltan))

    kick = pd.to_datetime(games.kickoff, utc=True).dt.tz_convert("America/Mexico_City")
    final = games.status == "final"
    return pd.DataFrame({
        "season": games.temporada.fillna(kick.dt.year.astype("string")),
        "league": "ONEFA",
        "week": games.semana,
        "date": kick.dt.strftime("%Y-%m-%d"),
        "time": kick.dt.strftime("%H:%M"),
        "game_id": games.id,
        "game_slug": games.slug,
        "status": games.status,
        "aprobado": games.aprobado,
        "home_team_id": games.home_team_id.map(team_of),
        "away_team_id": games.away_team_id.map(team_of),
        "home_score": games.score_home.where(final),
        "away_score": games.score_away.where(final),
        "venue": games.sede,
        "neutral": pd.NA,
        "notes": pd.NA,
        "has_pbp": games.id.isin(con_pbp),
        "has_box": games.id.isin(con_box) | games.id.isin(con_pbp),
        "source": "covercero",
    })


def desde_historico() -> pd.DataFrame:
    h = pd.read_csv(RAW / "schedule_historico.csv", dtype={"season": "string", "week": "string"})
    return pd.DataFrame({
        "season": h.season, "league": h.league, "week": h.week, "date": h.date, "time": h.time,
        "game_id": pd.NA, "game_slug": pd.NA,
        "status": "final", "aprobado": pd.NA,
        "home_team_id": h.home_team_id, "away_team_id": h.away_team_id,
        "home_score": h.home_score, "away_score": h.away_score,
        "venue": h.venue, "neutral": h.neutral, "notes": h.notes,
        "has_pbp": False, "has_box": False, "source": "historico",
    })


def main() -> int:
    teams = pd.read_csv(RAW / "teams.csv").set_index("id")

    cov = desde_covercero(teams)
    hist = desde_historico()
    hist = hist[~hist.season.isin(set(cov.season))]          # covercero manda en sus temporadas
    df = pd.concat([hist, cov], ignore_index=True)
    df.loc[df.status != "final", ["home_score", "away_score"]] = pd.NA

    # Conferencia y grupo por temporada: historico + temporadas de covercero (con teams.csv)
    ts = pd.read_csv(RAW / "team_seasons.csv", dtype={"season": "string"})
    ts = ts[~ts.season.isin(set(cov.season))]
    for season in sorted(set(cov.season)):
        jugaron = set(cov.loc[cov.season == season, "home_team_id"]) | set(cov.loc[cov.season == season, "away_team_id"])
        activos = teams[teams.conferencia.notna()]
        extra = pd.DataFrame({
            "season": season, "team_id": activos.index, "league": "ONEFA",
            "conferencia": activos.conferencia.values,
            "nivel": activos.conferencia.map({"14 Grandes": 1, "Nacional": 2}).values,
            "grupo": activos.conferencia.values,
        })
        faltan = jugaron - set(extra.team_id)
        if faltan:
            raise SystemExit(f"{season}: equipos con juegos pero sin conferencia en teams.csv: {sorted(faltan)}")
        ts = pd.concat([ts, extra], ignore_index=True)
    ts["nivel"] = pd.to_numeric(ts["nivel"], errors="coerce").astype("Int64")

    sin_equipo = (set(df.home_team_id) | set(df.away_team_id) | set(ts.team_id)) - set(teams.index)
    if sin_equipo:
        raise SystemExit(f"ids que no estan en teams.csv: {sorted(sin_equipo)}")

    g = ts.set_index(["season", "team_id"])
    for side in ("home", "away"):
        key = pd.MultiIndex.from_arrays([df.season, df[f"{side}_team_id"]])
        df[f"{side}_conferencia"] = g["conferencia"].reindex(key).values
        df[f"{side}_grupo"] = g["grupo"].reindex(key).values
        df[f"{side}_team"] = df[f"{side}_team_id"].map(teams.nombre_corto)
        df[f"{side}_abbr"] = df[f"{side}_team_id"].map(teams.abreviatura)
    # Conferencia del partido: la de los dos equipos si coincide
    df["conferencia"] = df.home_conferencia.where(df.home_conferencia == df.away_conferencia)
    df["nivel"] = g["nivel"].reindex(pd.MultiIndex.from_arrays([df.season, df.home_team_id])).values
    df.loc[df.conferencia.isna(), "nivel"] = pd.NA
    df["conference_game"] = df.home_conferencia == df.away_conferencia
    df["group_game"] = df.home_grupo == df.away_grupo

    df["season_type"] = df.week.map(lambda s: "postseason" if s in POSTEMPORADA else "regular")
    df["round"] = df.week.map(NOMBRE_RONDA)
    df["week_order"] = pd.to_numeric(df.week, errors="coerce")
    for (season, league), idx in df.groupby(["season", "league"]).groups.items():
        top = df.loc[idx, "week_order"].max()
        top = 0 if pd.isna(top) else int(top)
        for i, r in enumerate(POSTEMPORADA, start=1):
            df.loc[idx[df.loc[idx, "week"] == r], "week_order"] = top + i

    for c in ("home_score", "away_score", "week_order", "nivel"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
    df["margin"] = (df.home_score - df.away_score).astype("Int64")
    df["winner_team_id"] = pd.Series(pd.NA, index=df.index, dtype="string")
    df.loc[df.margin > 0, "winner_team_id"] = df.home_team_id
    df.loc[df.margin < 0, "winner_team_id"] = df.away_team_id
    for c in ("aprobado", "neutral", "has_pbp", "has_box", "conference_game", "group_game"):
        df[c] = df[c].astype("boolean")

    cols = ["season", "league", "conferencia", "nivel", "week", "week_order", "season_type", "round",
            "date", "time", "game_id", "game_slug", "status", "aprobado",
            "home_team_id", "away_team_id", "home_team", "away_team", "home_abbr", "away_abbr",
            "home_score", "away_score", "margin", "winner_team_id",
            "home_conferencia", "away_conferencia", "home_grupo", "away_grupo",
            "conference_game", "group_game", "venue", "neutral", "notes", "has_pbp", "has_box", "source"]
    df = df[cols]
    texto = [c for c in cols if df[c].dtype == object]
    df[texto] = df[texto].astype("string")
    df = df.sort_values(["season", "league", "week_order", "date", "home_team_id"], na_position="last").reset_index(drop=True)

    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(SALIDA, index=False)
    ts = ts.astype({c: "string" for c in ("season", "team_id", "league", "conferencia", "grupo")})
    ts = ts.sort_values(["season", "league", "nivel", "grupo", "team_id"]).reset_index(drop=True)
    SALIDA_TS.parent.mkdir(parents=True, exist_ok=True)
    ts.to_parquet(SALIDA_TS, index=False)

    print(f"OK: {len(df)} partidos -> {SALIDA.relative_to(ROOT)}")
    print(f"OK: {len(ts)} equipo-temporada -> {SALIDA_TS.relative_to(ROOT)}")
    print(df.groupby(["season", "league", "conferencia"], dropna=False).size().to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
