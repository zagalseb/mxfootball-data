"""Convierte cada out/onefa_pbp_*.csv en parquet con tipos limpios.

Uso: python scripts/onefa/csv_to_parquet.py out
"""
import sys
from pathlib import Path

import pandas as pd

TEXTO = ["season", "week", "game_id", "game_slug", "play_id", "clock", "home_team", "away_team",
         "pos_team", "def_pos_team", "end_pos_team"]

carpeta = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
for csv in sorted(carpeta.glob("onefa_pbp_*.csv")):
    df = pd.read_csv(csv, dtype={c: "string" for c in TEXTO}, low_memory=False)
    df = df.convert_dtypes()  # enteros con nulos -> Int64, true/false -> boolean, texto -> string
    salida = csv.with_suffix(".parquet")
    df.to_parquet(salida, index=False)
    print(f"OK: {salida.name}: {len(df)} jugadas, {df.shape[1]} columnas")
