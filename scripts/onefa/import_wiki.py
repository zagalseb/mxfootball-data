"""Convierte la Liga Mayor WIKI (Excel) en dos CSV limpios del historico:

    data-raw/onefa/schedule_historico.csv   una fila por partido (2018-2025)
    data-raw/onefa/team_seasons.csv         grupo y conferencia de cada equipo por temporada

Uso (desde la raiz del repo):
    python scripts/onefa/import_wiki.py

Se corre a mano cuando se actualiza el Excel; los CSV son los que se versionan
y los que usa build_schedule.py. Si un nombre de equipo no se reconoce, no se
escribe nada y se lista lo que falta (agregarlo a ALIAS).
"""
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
WIKI = ROOT / "data-raw" / "onefa" / "wiki" / "Liga_Mayor_WIKI.xlsx"
SALIDA_SCHED = ROOT / "data-raw" / "onefa" / "schedule_historico.csv"
SALIDA_TS = ROOT / "data-raw" / "onefa" / "team_seasons.csv"

# Nombres de la wiki que no coinciden con nombre_oficial / nombre_corto
ALIAS = {
    "Anáhuac CUN": "anahuac_cun", "Leones UA Cancún": "anahuac_cun", "Leones UA Cancùn": "anahuac_cun",
    "Borregos Puebla": "borregos_pue",
    "Borregos Salvajes ITESM Qro.": "borregos_qro",
    "Borregos TOL": "borregos_tol",
    "Búhos IPN": "buhos_ipn",
    "Frailes UT": "frailes_ut", "Frales UT": "frailes_ut",
    "Leones Anáhuac Norte": "anahuac_mx", "Leones UAMN": "anahuac_mx",
    "Leones Anáhuac QRO": "anahuac_qro", "Leones UA Qro.": "anahuac_qro", "Leones UA Querétaro": "anahuac_qro",
    "Linces UVM Mèxico": "linces_uvm",
    "Lobos UAC": "lobos_uadec",
    "Panteras US21": "panteras_21", "Panteras US21*": "panteras_21",
    "Pumas Acatlàn UNAM": "pumas_aca",
    "Pumas CU UNAM": "pumas_cu",
    "Red Wolves ASU": "redwolves_qro",
    "Toros Salvajes UACH": "toros_chapingo", "Toros Salvajes UACh": "toros_chapingo",
}

# Pestana -> (liga, conferencia, nivel). nivel 1 = conferencia principal, 2 = Nacional.
HOJAS = {
    "2018 ONEFA": ("ONEFA", "Liga Mayor", 1),
    "2018 CONADEIP": ("CONADEIP", "CONADEIP", None),
    "2019 ONEFA": ("ONEFA", "Jacinto Licea", 1),
    "2019 ONEFA Nacional": ("ONEFA", "Nacional", 2),
    "2019 CONADEIP": ("CONADEIP", "CONADEIP", None),
    "2021": ("ONEFA", "14 Grandes", 1), "Nacional 2021": ("ONEFA", "Nacional", 2),
    "2022": ("ONEFA", "14 Grandes", 1), "Nacional 2022": ("ONEFA", "Nacional", 2),
    "2023": ("ONEFA", "14 Grandes", 1), "Nacional 2023": ("ONEFA", "Nacional", 2),
    "2024": ("ONEFA", "14 Grandes", 1), "Nacional 2024": ("ONEFA", "Nacional", 2),
    "2025": ("ONEFA", "14 Grandes", 1), "Nacional 2025": ("ONEFA", "Nacional", 2),
}

# Grupo de la pestana Equipos -> (liga, conferencia, nivel), por temporada
GRUPOS = {
    "2018": {"Verde": ("ONEFA", "Liga Mayor", 1), "Blanca": ("ONEFA", "Liga Mayor", 1),
             "Independencia": ("CONADEIP", "CONADEIP", None), "Libertad": ("CONADEIP", "CONADEIP", None)},
    "2019": {"Jacinto Licea": ("ONEFA", "Jacinto Licea", 1), "Norte": ("ONEFA", "Nacional", 2),
             "Sur": ("ONEFA", "Nacional", 2),
             "Independencia": ("CONADEIP", "CONADEIP", None), "Libertad": ("CONADEIP", "CONADEIP", None)},
    "2021": {"Verde": ("ONEFA", "14 Grandes", 1), "Rojo": ("ONEFA", "14 Grandes", 1),
             "Norte": ("ONEFA", "Nacional", 2), "Centro-Sur 1": ("ONEFA", "Nacional", 2),
             "Centro-Sur 2": ("ONEFA", "Nacional", 2)},
    "2022": {"Oro": ("ONEFA", "14 Grandes", 1), "Azul": ("ONEFA", "14 Grandes", 1),
             "Revolución": ("ONEFA", "Nacional", 2), "Centro": ("ONEFA", "Nacional", 2),
             "Independencia": ("ONEFA", "Nacional", 2)},
    "2023": {"Grupo A": ("ONEFA", "14 Grandes", 1), "Grupo B": ("ONEFA", "14 Grandes", 1),
             "Grupo Norte": ("ONEFA", "Nacional", 2), "Grupo Bajío": ("ONEFA", "Nacional", 2),
             "Grupo Centro": ("ONEFA", "Nacional", 2)},
    "2024": {"14 Grandes": ("ONEFA", "14 Grandes", 1), "Norte": ("ONEFA", "Nacional", 2),
             "Bajío": ("ONEFA", "Nacional", 2), "Centro": ("ONEFA", "Nacional", 2)},
}
GRUPOS["2025"] = GRUPOS["2024"]

SEMANA = {"final": "F", "final conferencia norte": "F", "semifinal": "SF", "semifinales": "SF",
          "cuartos de final": "QF", "cuarto de final": "QF", "wild card": "WC", "wiild card": "WC"}


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


DIAS = {"lun": 0, "mar": 1, "mie": 2, "jue": 3, "vie": 4, "sab": 5, "dom": 6}


def fecha(valor, hora, anio: int, dia=None):
    """Fecha y hora en hora local. Excel leyo dd/mm como mm/dd en algunas hojas y
    puso el ano actual en otras; se corrige con el ano de la pestana y, cuando la
    hoja trae el dia de la semana (sab, dom...), con ese dia."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)) or valor is pd.NaT:
        return None, None
    if isinstance(valor, str):
        try:
            d = datetime.strptime(valor.strip(), "%d/%m/%Y %H:%M")
        except ValueError:
            return None, None
    else:
        d = pd.Timestamp(valor).to_pydatetime()
        if d.year != anio:                                   # ano equivocado (p. ej. 2026)
            d = d.replace(year=anio)
        if d.day <= 12:                                      # dd/mm leido como mm/dd?
            otra = d.replace(month=d.day, day=d.month)
            esperado = DIAS.get(norm(dia)[:3]) if isinstance(dia, str) else None
            if esperado is not None:
                if d.weekday() != esperado and otra.weekday() == esperado:
                    d = otra
                elif d.weekday() == otra.weekday() == esperado and d.month < 8:   # empate: la temporada va de ago a dic
                    d = otra
            elif d.month < 8:                                # sin dia: temporada va de ago a dic
                d = otra
    h = d.strftime("%H:%M") if (d.hour or d.minute) else None
    if hora is not None and not (isinstance(hora, float) and pd.isna(hora)):
        h = str(hora)[:5]
    return d.strftime("%Y-%m-%d"), h


def main() -> int:
    x = pd.ExcelFile(WIKI)
    eq = x.parse("Equipos")
    conocidos = {}
    for _, r in eq.iterrows():
        for c in ("nombre_oficial", "nombre_corto"):
            conocidos[norm(r[c])] = r["id"]
    for k, v in ALIAS.items():
        conocidos[norm(k)] = v
    team_id = lambda n: conocidos.get(norm(n))

    filas, sin_id = [], set()
    for hoja, (liga, conf, nivel) in HOJAS.items():
        d = x.parse(hoja)
        anio = int(re.search(r"(20\d\d)", hoja).group(1))
        for _, r in d.iterrows():
            if pd.isna(r.get("Local")) or pd.isna(r.get("Visita")):
                continue
            h, a = team_id(r["Local"]), team_id(r["Visita"])
            for n, t in ((r["Local"], h), (r["Visita"], a)):
                if t is None:
                    sin_id.add(n)
            sem = str(r["Semana"]).strip()
            sem = SEMANA.get(sem.lower(), sem)
            if re.fullmatch(r"\d+(\.0)?", sem):
                sem = str(int(float(sem)))
            f, hr = fecha(r.get("Fecha", r.get("Día y Hora")), r.get("Hora"), anio, r.get("Unnamed: 0"))
            neutral = r.get("Neutral")
            notas = r.get("Observaciones", r.get("Notas"))
            filas.append({
                "season": str(anio), "league": liga, "conferencia": conf, "nivel": nivel,
                "week": sem, "date": f, "time": hr,
                "home_team_id": h, "away_team_id": a,
                "home_score": r["Pts Local"], "away_score": r["Pts Visita"],
                "venue": r.get("Lugar", r.get("Campo")),
                "neutral": None if neutral is None or pd.isna(neutral) else bool(neutral),
                "notes": None if notas is None or pd.isna(notas) else str(notas),
                "source_sheet": hoja,
            })
    if sin_id:
        print("No se escribio nada. Nombres de equipo sin id (agregar a ALIAS):")
        for n in sorted(sin_id):
            print(f"  - {n!r}")
        return 1

    sched = pd.DataFrame(filas)
    for c in ("home_score", "away_score", "nivel"):
        sched[c] = pd.to_numeric(sched[c], errors="coerce").astype("Int64")
    sched.to_csv(SALIDA_SCHED, index=False)

    # Grupos por temporada
    ts = []
    for col in [c for c in eq.columns if c.startswith("grupo ")]:
        season = col.split()[-1]
        for _, r in eq.iterrows():
            g = r[col]
            if pd.isna(g):
                continue
            if g not in GRUPOS[season]:
                print(f"Grupo sin conferencia: {season} {g!r}")
                return 1
            liga, conf, nivel = GRUPOS[season][g]
            ts.append({"season": season, "team_id": r["id"], "league": liga,
                       "conferencia": conf, "nivel": nivel, "grupo": g})
    ts = pd.DataFrame(ts)
    ts["nivel"] = ts["nivel"].astype("Int64")
    ts.sort_values(["season", "nivel", "grupo", "team_id"]).to_csv(SALIDA_TS, index=False)

    print(f"OK: {len(sched)} partidos -> {SALIDA_SCHED.relative_to(ROOT)}")
    print(f"OK: {len(ts)} equipo-temporada -> {SALIDA_TS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
