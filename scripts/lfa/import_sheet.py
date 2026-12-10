"""Convierte el export del Google Sheet "LFA MXFOOTBALL" en los CSV de data-raw/lfa/.

En Google Sheets: Archivo > Descargar > Microsoft Excel (.xlsx). Luego:

    python scripts/lfa/import_sheet.py ~/Downloads/LFA_MXFOOTBALL.xlsx

Escribe teams.csv, team_identities.csv, logos.csv, games.csv y draft.csv tal como vienen en el
Sheet (mismas columnas). La traduccion al formato de mxfootball la hace build_lfa.py.
"""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data-raw" / "lfa"

PESTANAS = {
    "teams_lfa": "teams.csv",
    "team_identities": "team_identities.csv",
    "logos_lfa": "logos.csv",
    "games_LFA": "games.csv",
    "draft_LFA": "draft.csv",
}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    hojas = pd.read_excel(sys.argv[1], sheet_name=None, dtype=str)
    faltan = [p for p in PESTANAS if p not in hojas]
    if faltan:
        print(f"Faltan pestanas en el Excel: {faltan}")
        return 1
    RAW.mkdir(parents=True, exist_ok=True)
    for pestana, archivo in PESTANAS.items():
        df = hojas[pestana].dropna(how="all")
        df = df.loc[:, ~df.columns.astype(str).str.startswith("Unnamed")]
        df = df.apply(lambda s: s.str.strip() if s.dtype == object else s)
        # Excel guarda los anos como numero: 2024.0 -> 2024
        df = df.replace(r"^(\d+)\.0$", r"\1", regex=True)
        df.to_csv(RAW / archivo, index=False)
        print(f"OK: {pestana} -> data-raw/lfa/{archivo} ({len(df)} filas)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
