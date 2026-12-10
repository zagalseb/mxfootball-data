"""Genera los parquet de la LFA a partir de data-raw/lfa/ (export del Google Sheet):

    lfa/teams/lfa_teams.parquet                      una fila por franquicia (identidad actual)
    lfa/team_identities/lfa_team_identities.parquet  una fila por etapa de nombre/logo (rebrandings)
    lfa/schedule/lfa_schedule.parquet                una fila por partido
    lfa/draft/lfa_draft.parquet                      una fila por seleccion del draft

Valida todo antes de escribir. Si algo falla, no escribe nada.

Uso (desde la raiz del repo):
    python scripts/lfa/build_lfa.py
"""
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import quote

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data-raw" / "lfa"
SALIDAS = {
    "teams": ROOT / "lfa" / "teams" / "lfa_teams.parquet",
    "identities": ROOT / "lfa" / "team_identities" / "lfa_team_identities.parquet",
    "schedule": ROOT / "lfa" / "schedule" / "lfa_schedule.parquet",
    "draft": ROOT / "lfa" / "draft" / "lfa_draft.parquet",
}
ONEFA_TEAMS = ROOT / "data-raw" / "onefa" / "teams.csv"

LOGO_BASE = "https://rlttycaajdsqovxjdjvx.supabase.co/storage/v1/object/public/"
LOGO_BUCKET = "API LOGOS"

# Mismos codigos de postemporada que la ONEFA (build_schedule.py)
POSTEMPORADA = ["WC", "QF", "SF", "F"]
NOMBRE_RONDA = {"WC": "Wild Card", "QF": "Cuartos de final", "SF": "Semifinal", "F": "Final"}
SEMANA_A_CODIGO = {"comodin": "WC", "wild card": "WC", "cuartos de final": "QF",
                   "semifinal": "SF", "final": "F"}

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
MARCADOR = re.compile(r"^\s*(\d+)\s*-\s*(\d+)\s*$")


def norm(s) -> str:
    """Mayusculas, sin acentos ni espacios extra: para cruzar nombres."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().upper()


def entero(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").astype("Int64")


def logo_url(bucket_path: str, file_name: str) -> str:
    return LOGO_BASE + quote(f"{LOGO_BUCKET}/{bucket_path}/{file_name}")


def cargar():
    teams = pd.read_csv(RAW / "teams.csv", dtype=str)
    ident = pd.read_csv(RAW / "team_identities.csv", dtype=str)
    logos = pd.read_csv(RAW / "logos.csv", dtype=str)
    games = pd.read_csv(RAW / "games.csv", dtype=str)
    return teams, ident, logos, games


def validar_equipos(teams, ident, logos, errores):
    dup = teams.loc[teams.team_id.duplicated(), "team_id"].tolist()
    if dup:
        errores.append(f"team_id repetido: {dup}")
    for col in ("team_id", "team_abbr", "team_name", "team_nickname", "first_season", "aliases"):
        vacios = teams.loc[teams[col].isna(), "team_id"].tolist()
        if vacios:
            errores.append(f"teams.csv: {col} vacio en {vacios}")
    for col in ("color_primary", "color_secondary"):
        malos = teams.loc[teams[col].notna() & ~teams[col].astype(str).str.match(HEX), "team_id"].tolist()
        if malos:
            errores.append(f"teams.csv: {col} no es #RRGGBB en {malos}")

    alias_de = {}
    for tid, aliases in zip(teams.team_id, teams.aliases.fillna("")):
        for a in filter(None, (norm(x) for x in aliases.split(";"))):
            if a in alias_de and alias_de[a] != tid:
                errores.append(f"alias {a} repetido en {alias_de[a]} y {tid}")
            alias_de[a] = tid

    for nombre, df in (("team_identities.csv", ident), ("logos.csv", logos)):
        raros = sorted(set(df.team_id) - set(teams.team_id))
        if raros:
            errores.append(f"{nombre}: team_id que no esta en teams.csv: {raros}")
    sin_logo = sorted(set(teams.team_id) - set(logos.team_id))
    if sin_logo:
        errores.append(f"equipos sin logo en logos.csv: {sin_logo}")
    return alias_de


def etapa_de(df: pd.DataFrame, team_id: str, season: int):
    """Fila de df (identities o logos) que aplica a team_id en season. Vacios = sin limite."""
    x = df[df.team_id == team_id]
    ini = entero(x.season_start).fillna(-1)
    fin = entero(x.season_end).fillna(9999)
    x = x[(ini <= season) & (season <= fin)]
    return x.iloc[0] if len(x) else None


def construir_identidades(teams, ident, logos, errores) -> pd.DataFrame:
    filas = []
    for t in teams.itertuples():
        propias = ident[ident.team_id == t.team_id]
        if len(propias):
            etapas = propias
        else:  # sin rebranding: una sola etapa con los datos de teams.csv
            etapas = pd.DataFrame([{
                "team_id": t.team_id, "season_start": t.first_season, "season_end": t.last_season,
                "team_abbr": t.team_abbr, "team_name": t.team_name, "team_nickname": t.team_nickname,
            }])
        for e in etapas.itertuples():
            ini = int(e.season_start) if pd.notna(e.season_start) else int(t.first_season)
            logo = etapa_de(logos, t.team_id, ini)
            if logo is None:
                errores.append(f"{t.team_id}: no hay logo para la etapa que empieza en {ini}")
            filas.append({
                "team_id": t.team_id,
                "season_start": ini,
                "season_end": int(e.season_end) if pd.notna(e.season_end) else pd.NA,
                "abreviatura": e.team_abbr,
                "nombre": e.team_name,
                "nombre_corto": e.team_nickname,
                "logo_url": logo_url(logo.bucket_path, logo.file_name) if logo is not None else pd.NA,
            })
    df = pd.DataFrame(filas)
    # Las etapas de un mismo equipo no se pueden encimar
    for tid, x in df.groupby("team_id"):
        x = x.sort_values("season_start")
        fin_prev = None
        for r in x.itertuples():
            if fin_prev is not None and (pd.isna(fin_prev) or r.season_start <= fin_prev):
                errores.append(f"{tid}: etapas de team_identities se enciman")
            fin_prev = r.season_end
    df["season_start"] = df.season_start.astype("Int64")
    df["season_end"] = df.season_end.astype("Int64")
    return df


def construir_equipos(teams, identidades) -> pd.DataFrame:
    actual = identidades.sort_values("season_start").groupby("team_id").tail(1).set_index("team_id")
    df = pd.DataFrame({
        "id": teams.team_id,
        "nombre": teams.team_name,
        "nombre_corto": teams.team_nickname,
        "abreviatura": teams.team_abbr,
        "ciudad": teams.team_location,
        "estado": teams.state,
        "logo_url": teams.team_id.map(actual.logo_url),
        "color_primario": teams.color_primary,
        "color_secundario": teams.color_secondary,
        "estadio": teams.stadium,
        "primera_temporada": entero(teams.first_season),
        "ultima_temporada": entero(teams.last_season),
        "activo": teams.is_active.str.upper().map({"TRUE": True, "FALSE": False}).astype("boolean"),
        "aliases": teams.aliases,
    })
    texto = [c for c in df.columns if df[c].dtype == object]
    df[texto] = df[texto].astype("string")
    return df.sort_values("id").reset_index(drop=True)


def construir_calendario(games, alias_de, identidades, errores) -> pd.DataFrame:
    g = games.copy()
    g["season"] = g.Season.astype("string")
    g["away_team_id"] = g.VISITA.map(lambda s: alias_de.get(norm(s)))
    g["home_team_id"] = g.LOCAL.map(lambda s: alias_de.get(norm(s)))
    for side, col in (("away", "VISITA"), ("home", "LOCAL")):
        sin = sorted(set(g.loc[g[f"{side}_team_id"].isna(), col]))
        if sin:
            errores.append(f"games.csv: nombres sin alias en teams.csv: {sin}")

    # "VISITA a - b LOCAL": a = puntos de visita, b = de local
    m = g["HORA | RESULTADOS"].astype(str).str.extract(MARCADOR)
    malos = g.loc[m[0].isna(), "HORA | RESULTADOS"].tolist()
    if malos:
        errores.append(f"games.csv: marcadores que no se entienden: {malos[:5]}")
    g["away_score"] = entero(m[0])
    g["home_score"] = entero(m[1])

    playoff = g.LIGA.str.contains("PLAYOFF", case=False, na=False)
    semana = g.semana.fillna("").astype(str).str.strip()
    codigo = semana.map(lambda s: SEMANA_A_CODIGO.get(s.lower(), s))
    g["week"] = codigo.replace("", pd.NA).astype("string")
    mal_po = g.loc[playoff & g.week.notna() & ~g.week.isin(POSTEMPORADA)].index.tolist()
    mal_rs = g.loc[~playoff & g.week.notna() & ~g.week.str.fullmatch(r"\d+", na=False)].index.tolist()
    if mal_po or mal_rs:
        errores.append(f"games.csv: semana no coincide con LIGA (regular/playoffs) en filas {[i + 2 for i in mal_po + mal_rs]}")
    g["season_type"] = pd.Series(["postseason" if p else "regular" for p in playoff], index=g.index, dtype="string")
    g["round"] = g.week.map(NOMBRE_RONDA).astype("string")

    # Un equipo no puede jugar dos veces en la misma semana
    con_semana = g[g.week.notna()]
    for (season, week), x in con_semana.groupby(["season", "week"]):
        equipos = list(x.home_team_id) + list(x.away_team_id)
        rep = sorted({e for e in equipos if equipos.count(e) > 1 and e is not None})
        if rep and week not in POSTEMPORADA:
            errores.append(f"{season} semana {week}: equipos con dos juegos: {rep}")

    g["week_order"] = pd.to_numeric(g.week, errors="coerce").astype("Int64")
    for season, idx in g.groupby("season").groups.items():
        top = g.loc[idx, "week_order"].max()
        top = 0 if pd.isna(top) else int(top)
        for i, r in enumerate(POSTEMPORADA, start=1):
            g.loc[idx[g.loc[idx, "week"] == r], "week_order"] = top + i

    # Nombre, apodo y abreviatura de la etapa que corresponde a esa temporada
    for side in ("home", "away"):
        nombres, abbrs = [], []
        for tid, season in zip(g[f"{side}_team_id"], g.season):
            e = etapa_de(identidades, tid, int(season)) if tid else None
            nombres.append(e.nombre_corto if e is not None else pd.NA)
            abbrs.append(e.abreviatura if e is not None else pd.NA)
        g[f"{side}_team"] = pd.array(nombres, dtype="string")
        g[f"{side}_abbr"] = pd.array(abbrs, dtype="string")

    g["margin"] = (g.home_score - g.away_score).astype("Int64")
    g["winner_team_id"] = pd.Series(pd.NA, index=g.index, dtype="string")
    g.loc[g.margin > 0, "winner_team_id"] = g.home_team_id
    g.loc[g.margin < 0, "winner_team_id"] = g.away_team_id

    df = pd.DataFrame({
        "season": g.season,
        "league": "LFA",
        "week": g.week,
        "week_order": g.week_order,
        "season_type": g.season_type,
        "round": g["round"],
        "date": pd.NA,            # las fechas de la fuente no son confiables todavia
        "game_id": pd.NA,
        "status": "final",
        "home_team_id": g.home_team_id,
        "away_team_id": g.away_team_id,
        "home_team": g.home_team,
        "away_team": g.away_team,
        "home_abbr": g.home_abbr,
        "away_abbr": g.away_abbr,
        "home_score": g.home_score,
        "away_score": g.away_score,
        "margin": g.margin,
        "winner_team_id": g.winner_team_id,
        "source": "lfa_sheet",
    })
    for c in ("league", "date", "game_id", "status", "home_team_id", "away_team_id", "source"):
        df[c] = df[c].astype("string")
    return df.sort_values(["season", "week_order", "home_team_id"], na_position="last").reset_index(drop=True)


def construir_draft(alias_de, identidades, errores, avisos) -> pd.DataFrame:
    d = pd.read_csv(RAW / "draft.csv", dtype=str)
    cw = pd.read_csv(RAW / "draft_college_crosswalk.csv", dtype=str)
    onefa = set(pd.read_csv(ONEFA_TEAMS, dtype=str)["id"])

    d["season"] = d["Año"].astype("string")
    d["team_id"] = d.Equipo.map(lambda s: alias_de.get(norm(s)))
    sin = sorted(set(d.loc[d.team_id.isna(), "Equipo"]))
    if sin:
        errores.append(f"draft.csv: equipos sin alias en teams.csv: {sin}")

    col_de = {norm(a): b for a, b in zip(cw.college, cw.onefa_team_id)}
    sin = sorted({c for c in d["Equipo de Origen"].dropna() if norm(c) not in col_de})
    if sin:
        errores.append(f"draft.csv: escuelas que no estan en draft_college_crosswalk.csv: {sin}")
    raros = sorted(set(cw.onefa_team_id.dropna()) - onefa)
    if raros:
        errores.append(f"draft_college_crosswalk.csv: ids que no estan en onefa/teams.csv: {raros}")

    d["pick"] = entero(d.Pick)
    for season, x in d.groupby("season"):
        rep = x.loc[x.pick.duplicated(), "pick"].tolist()
        if rep:
            errores.append(f"draft {season}: picks repetidas {rep}")
        faltan = sorted(set(range(1, int(x.pick.max()) + 1)) - set(x.pick.dropna().astype(int)))
        if faltan:
            avisos.append(f"draft {season}: no hay registro de las picks {faltan}")

    teams_cortos, abbrs = [], []
    for tid, season in zip(d.team_id, d.season):
        e = etapa_de(identidades, tid, int(season)) if tid else None
        teams_cortos.append(e.nombre_corto if e is not None else pd.NA)
        abbrs.append(e.abreviatura if e is not None else pd.NA)

    df = pd.DataFrame({
        "season": d.season,
        "round": entero(d.Ronda),
        "pick": d.pick,
        "team_id": d.team_id.astype("string"),
        "team": pd.array(teams_cortos, dtype="string"),
        "team_abbr": pd.array(abbrs, dtype="string"),
        "position": d["Posición"].astype("string"),
        "player_name": d.Nombre.astype("string"),
        "college": d["Equipo de Origen"].astype("string"),
        "college_team_id": d["Equipo de Origen"].map(lambda c: col_de.get(norm(c))).astype("string"),
    })
    return df.sort_values(["season", "pick"]).reset_index(drop=True)


def main() -> int:
    teams, ident, logos, games = cargar()
    errores: list[str] = []
    avisos: list[str] = []
    alias_de = validar_equipos(teams, ident, logos, errores)
    identidades = construir_identidades(teams, ident, logos, errores)
    equipos = construir_equipos(teams, identidades)
    calendario = construir_calendario(games, alias_de, identidades, errores)
    draft = construir_draft(alias_de, identidades, errores, avisos)

    if errores:
        print("No se generaron los parquet:")
        for e in errores:
            print(f"  - {e}")
        return 1

    for nombre, df in (("teams", equipos), ("identities", identidades), ("schedule", calendario), ("draft", draft)):
        SALIDAS[nombre].parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(SALIDAS[nombre], index=False)
        print(f"OK: {len(df)} filas -> {SALIDAS[nombre].relative_to(ROOT)}")

    for a in avisos:
        print(f"Aviso: {a}")
    sin_semana = calendario[calendario.week.isna()].groupby("season").size()
    if len(sin_semana):
        print("Partidos sin semana (se publican con week vacio):")
        print(sin_semana.to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
