"""Genera los parquet de la LFA a partir de data-raw/lfa/LFA_MXFOOTBALL.xlsx.

Uso (desde la raiz del repo):
    python scripts/lfa/build_lfa.py

Fuente: el Google Sheet "LFA MXFOOTBALL" descargado como .xlsx (Archivo >
Descargar > Microsoft Excel), guardado como data-raw/lfa/LFA_MXFOOTBALL.xlsx.
Pestanas que lee: teams_lfa, team_identities, logos_lfa, games_LFA, draft_LFA,
rosters_lfa. Los nombres de escuela se ligan a la ONEFA con
data-raw/lfa/school_crosswalk.csv.

Valida todo antes de escribir. Si algo falla, no escribe ningun parquet.
"""
import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
ENTRADA = ROOT / "data-raw" / "lfa" / "LFA_MXFOOTBALL.xlsx"
CROSSWALK = ROOT / "data-raw" / "lfa" / "school_crosswalk.csv"
SALIDA = ROOT / "lfa"

LOGO_BASE = "https://rlttycaajdsqovxjdjvx.supabase.co/storage/v1/object/public/API%20LOGOS"

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
         "agosto": 8, "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}


def clave(texto) -> str:
    """Mayusculas, sin acentos ni espacios dobles. Para comparar nombres."""
    if texto is None or pd.isna(texto):
        return ""
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t).strip().upper()


def vacio(v) -> bool:
    return v is None or pd.isna(v) or str(v).strip() in ("", "--")


def entero(v):
    return pd.NA if vacio(v) else int(float(str(v).strip()))


def decimal(v):
    return pd.NA if vacio(v) else float(str(v).strip())


def texto(v):
    return pd.NA if vacio(v) else str(v).strip()


class Liga:
    """Equipos, identidades por temporada y logos, para resolver nombres."""

    def __init__(self, teams, identities, logos):
        self.teams = teams.set_index("team_id")
        self.identities = identities
        self.logos = logos
        self.alias = {}
        for tid, fila in self.teams.iterrows():
            for a in [fila["team_abbr"], *str(fila["aliases"] or "").split(";")]:
                if clave(a):
                    self.alias.setdefault(clave(a), set()).add(tid)

    def resolver(self, nombre, errores, donde):
        ids = self.alias.get(clave(nombre), set())
        if len(ids) != 1:
            motivo = "no existe" if not ids else f"es ambiguo ({sorted(ids)})"
            errores.append(f"{donde}: el equipo '{nombre}' {motivo}. Agregalo a aliases en teams_lfa")
            return pd.NA
        return next(iter(ids))

    def identidad(self, tid, season):
        """(abbr, nombre, apodo) del equipo en esa temporada."""
        if pd.isna(tid):
            return (pd.NA, pd.NA, pd.NA)
        s = int(season)
        for _, f in self.identities[self.identities["team_id"] == tid].iterrows():
            if (pd.isna(f["season_start"]) or s >= f["season_start"]) and \
               (pd.isna(f["season_end"]) or s <= f["season_end"]):
                return (f["team_abbr"], f["team_name"], f["team_nickname"])
        t = self.teams.loc[tid]
        return (t["team_abbr"], t["team_name"], t["team_nickname"])


def leer_teams(x, errores):
    t = x["teams_lfa"].copy()
    t = t[t["team_id"].map(lambda v: not vacio(v))]
    for col in ("team_id", "team_abbr"):
        dup = t.loc[t[col].duplicated(), col].tolist()
        if dup:
            errores.append(f"teams_lfa: {col} repetido: {dup}")
    patron = re.compile(r"^#[0-9a-fA-F]{6}$")
    for col in ("color_primary", "color_secondary"):
        malos = t.loc[t[col].map(lambda v: not vacio(v) and not patron.match(str(v).strip())), "team_id"]
        if len(malos):
            errores.append(f"teams_lfa: {col} no es #RRGGBB en {malos.tolist()}")
    for col in ("team_location", "state", "stadium", "division", "color_primary", "color_secondary",
                "aliases", "team_name", "team_nickname", "team_abbr", "league"):
        t[col] = t[col].map(texto)
    t["first_season"] = t["first_season"].map(entero).astype("Int64")
    t["last_season"] = t["last_season"].map(entero).astype("Int64")
    t["is_active"] = t["is_active"].map(lambda v: clave(v) in ("TRUE", "VERDADERO", "1", "SI"))
    return t


def leer_identities(x):
    i = x["team_identities"].copy()
    i = i[i["team_id"].map(lambda v: not vacio(v))]
    for c in ("season_start", "season_end"):
        i[c] = i[c].map(entero).astype("Int64")
    for c in ("team_abbr", "team_name", "team_nickname"):
        i[c] = i[c].map(texto)
    return i


def leer_logos(x, teams, errores):
    lg = x["logos_lfa"].copy()
    lg = lg[lg["team_id"].map(lambda v: not vacio(v))]
    for c in ("season_start", "season_end"):
        lg[c] = lg[c].map(entero).astype("Int64")
    lg["logo_url"] = [f"{LOGO_BASE}/{str(b).strip()}/{str(f).strip()}" for b, f in zip(lg["bucket_path"], lg["file_name"])]
    faltan = sorted(set(lg["team_id"]) - set(teams["team_id"]))
    if faltan:
        errores.append(f"logos_lfa: team_id que no existe en teams_lfa: {faltan}")
    return lg[["team_id", "season_start", "season_end", "logo_url"]].reset_index(drop=True)


def logo_actual(logos, tid):
    filas = logos[(logos["team_id"] == tid) & logos["season_end"].isna()]
    if filas.empty:
        return pd.NA
    return filas.sort_values("season_start", na_position="first").iloc[-1]["logo_url"]


def logo_para(logos, tid, season):
    """Logo de un equipo en una temporada: el que tenga rango que la cubra; si no, el que no tiene rango."""
    propios = logos[logos["team_id"] == tid]
    if not pd.isna(season):
        for _, lg in propios.iterrows():
            con_rango = not (pd.isna(lg["season_start"]) and pd.isna(lg["season_end"]))
            if con_rango and (pd.isna(lg["season_start"]) or season >= lg["season_start"]) \
                    and (pd.isna(lg["season_end"]) or season <= lg["season_end"]):
                return lg["logo_url"]
    sin_rango = propios[propios["season_start"].isna() & propios["season_end"].isna()]
    return sin_rango.iloc[0]["logo_url"] if len(sin_rango) else pd.NA


def fecha_orden(v):
    """'abril 10, 2016' -> (2016, 4, 10). Solo se usa para ordenar los juegos."""
    m = re.match(r"\s*([a-zA-Z]+)\s+(\d+),\s*(\d{4})", str(v or ""))
    if not m or m.group(1).lower() not in MESES:
        return (9999, 99, 99)
    return (int(m.group(3)), MESES[m.group(1).lower()], int(m.group(2)))


def leer_games(x, liga, errores):
    g = x["games_LFA"].copy()
    g = g[g["VISITA"].map(lambda v: not vacio(v))].reset_index(drop=True)
    filas = []
    for n, f in g.iterrows():
        donde = f"games_LFA fila {n + 2}"
        season = entero(f["Season"])
        m = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", str(f["HORA | RESULTADOS"]))
        if not m:
            errores.append(f"{donde}: marcador '{f['HORA | RESULTADOS']}' no es 'visita - local'")
            continue
        tipo = clave(f["LIGA"])
        semana = texto(f["semana"])
        week = entero(semana) if semana is not pd.NA and str(semana).isdigit() else pd.NA
        rnd = semana if semana is not pd.NA and not str(semana).isdigit() else pd.NA
        filas.append({
            "season": str(season),
            "season_type": "postseason" if "PLAYOFF" in tipo else "regular",
            "week": week,
            "round": rnd,
            "away_team_id": liga.resolver(f["VISITA"], errores, donde),
            "home_team_id": liga.resolver(f["LOCAL"], errores, donde),
            "away_score": int(m.group(1)),
            "home_score": int(m.group(2)),
            "_orden": fecha_orden(f["FECHA"]),
            "_fila": n,
        })
    df = pd.DataFrame(filas)
    if df.empty:
        return df
    df = df.sort_values(["season", "_orden", "_fila"]).reset_index(drop=True)
    df["game_id"] = df["season"] + "-" + (df.groupby("season").cumcount() + 1).map("{:03d}".format)
    df["game_id"] = "LFA-" + df["game_id"]
    for lado in ("home", "away"):
        ident = [liga.identidad(t, s) for t, s in zip(df[f"{lado}_team_id"], df["season"])]
        df[f"{lado}_abbr"] = [i[0] for i in ident]
        df[f"{lado}_team"] = [i[2] for i in ident]
    df["margin"] = df["home_score"] - df["away_score"]
    df["winner_team_id"] = [h if mg > 0 else (a if mg < 0 else pd.NA)
                            for h, a, mg in zip(df["home_team_id"], df["away_team_id"], df["margin"])]
    df["week"] = df["week"].astype("Int64")
    cols = ["game_id", "season", "season_type", "week", "round",
            "home_team_id", "away_team_id", "home_team", "away_team", "home_abbr", "away_abbr",
            "home_score", "away_score", "margin", "winner_team_id"]
    return df[cols]


def ligar_escuela(serie, crosswalk):
    return serie.map(lambda s: crosswalk.get(clave(s), pd.NA))


def leer_draft(x, liga, crosswalk, errores):
    d = x["draft_LFA"].copy()
    d = d[d["Nombre"].map(lambda v: not vacio(v))].reset_index(drop=True)
    df = pd.DataFrame({
        "season": d["Año"].map(entero).astype("Int64").astype("string"),
        "round": d["Ronda"].map(entero).astype("Int64"),
        "pick": d["Pick"].map(entero).astype("Int64"),
        "team_id": [liga.resolver(e, errores, f"draft_LFA fila {i + 2}") for i, e in enumerate(d["Equipo"])],
        "position": d["Posición"].map(texto),
        "player_name": d["Nombre"].map(lambda v: str(v).strip().upper()),
        "school": d["Equipo de Origen"].map(texto),
        "notes": d["Nota"].map(texto) if "Nota" in d.columns else pd.NA,
    })
    df.loc[df["school"].map(clave) == "POR CONFIRMAR", "school"] = pd.NA
    df["school_onefa_id"] = ligar_escuela(df["school"], crosswalk)
    ident = [liga.identidad(t, s) for t, s in zip(df["team_id"], df["season"])]
    df["team_abbr"] = [i[0] for i in ident]
    df["team"] = [i[2] for i in ident]
    for col in ("season", "round", "pick"):
        if df[col].isna().any():
            errores.append(f"draft_LFA: {col} vacio en {df.index[df[col].isna()].map(lambda n: n + 2).tolist()} (fila)")
    dup = df[df.duplicated(["season", "pick"], keep=False)]
    if len(dup):
        errores.append(f"draft_LFA: picks repetidos: {dup[['season', 'pick']].drop_duplicates().values.tolist()}")
    cols = ["season", "round", "pick", "team_id", "team", "team_abbr", "position", "player_name",
            "school", "school_onefa_id", "notes"]
    return df[cols].sort_values(["season", "pick"]).reset_index(drop=True)


def leer_rosters(x, liga, crosswalk, errores):
    r = x["rosters_lfa"].copy()
    r = r[r["Jugador"].map(lambda v: not vacio(v))].reset_index(drop=True)
    if "Temporada" not in r.columns or r["Temporada"].map(vacio).any():
        errores.append("rosters_lfa: falta la columna Temporada o tiene celdas vacias")
        return pd.DataFrame()
    df = pd.DataFrame({
        "season": r["Temporada"].map(entero).astype("Int64").astype("string"),
        "team_id": [liga.resolver(e, errores, f"rosters_lfa fila {i + 2}") for i, e in enumerate(r["Equipo"])],
        "jersey": r["#"].map(texto),
        "player_name": r["Jugador"].map(lambda v: str(v).strip().upper()),
        "position": r["Posición"].map(texto),
        "age": r["Edad"].map(entero).astype("Int64"),
        "height_m": r["Altura"].map(decimal).astype("Float64"),
        "weight_kg": r["Peso"].map(decimal).astype("Float64"),
        "school": r["Universidad"].map(texto),
    })
    df["school_onefa_id"] = ligar_escuela(df["school"], crosswalk)
    ident = [liga.identidad(t, s) for t, s in zip(df["team_id"], df["season"])]
    df["team_abbr"] = [i[0] for i in ident]
    df["team"] = [i[2] for i in ident]
    raras = df[(df["height_m"] < 1.4) | (df["height_m"] > 2.2) | (df["weight_kg"] < 55) | (df["weight_kg"] > 200)]
    for _, f in raras.iterrows():  # no detiene la generacion, solo avisa
        print(f"Aviso: rosters_lfa {f['team_id']} #{f['jersey']} {f['player_name']}: "
              f"altura {f['height_m']} m, peso {f['weight_kg']} kg (revisar)")
    cols = ["season", "team_id", "team", "team_abbr", "jersey", "player_name", "position",
            "age", "height_m", "weight_kg", "school", "school_onefa_id"]
    return df[cols]


def main() -> int:
    x = pd.read_excel(ENTRADA, sheet_name=None, dtype=str)
    faltan = [p for p in ("teams_lfa", "team_identities", "logos_lfa", "games_LFA", "draft_LFA", "rosters_lfa")
              if p not in x]
    if faltan:
        print(f"No se genero nada: faltan pestanas {faltan}")
        return 1
    cw = pd.read_csv(CROSSWALK, dtype=str)
    crosswalk = {clave(s): i for s, i in zip(cw["school"], cw["onefa_team_id"])}

    errores = []
    teams = leer_teams(x, errores)
    identities = leer_identities(x)
    logos = leer_logos(x, teams, errores)
    liga = Liga(teams, identities, logos)
    schedule = leer_games(x, liga, errores)
    draft = leer_draft(x, liga, crosswalk, errores)
    rosters = leer_rosters(x, liga, crosswalk, errores)

    if errores:
        print("No se genero nada:")
        for e in dict.fromkeys(errores):
            print(f"  - {e}")
        return 1

    teams["logo_url"] = teams["team_id"].map(lambda t: logo_actual(logos, t))
    teams = teams[["team_id", "league", "team_abbr", "team_name", "team_nickname", "team_location", "state",
                   "stadium", "division", "color_primary", "color_secondary", "logo_url",
                   "first_season", "last_season", "is_active", "aliases"]]

    # Identidades: una fila por nombre que ha tenido cada equipo (incluye el actual)
    filas = []
    for _, t in teams.iterrows():
        propias = identities[identities["team_id"] == t["team_id"]]
        if propias.empty:
            filas.append({"team_id": t["team_id"], "season_start": t["first_season"], "season_end": t["last_season"],
                          "team_abbr": t["team_abbr"], "team_name": t["team_name"], "team_nickname": t["team_nickname"]})
        else:
            filas += propias.to_dict("records")
    ident = pd.DataFrame(filas)
    ident["logo_url"] = [logo_para(logos, r["team_id"], r["season_start"]) for _, r in ident.iterrows()]
    for c in ("season_start", "season_end"):
        ident[c] = ident[c].astype("Int64")

    salidas = {
        "teams": teams, "team_identities": ident, "logos": logos,
        "schedule": schedule, "draft": draft, "rosters": rosters,
    }
    for nombre, df in salidas.items():
        df = df.convert_dtypes()
        destino = SALIDA / nombre / f"lfa_{nombre}.parquet"
        destino.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(destino, index=False)
        print(f"OK: {len(df):>4} filas -> {destino.relative_to(ROOT)}")

    sin_onefa = sorted(set(draft.loc[draft["school"].notna() & draft["school_onefa_id"].isna(), "school"]))
    if sin_onefa:
        print(f"Aviso: escuelas del draft sin id de ONEFA (agregalas a school_crosswalk.csv si son ONEFA): {sin_onefa}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
