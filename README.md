# mxfootball-data

Datos de futbol americano en Mexico en archivos parquet, para leerlos desde Python.
Una carpeta por liga (`onefa/`, despues `lfa/`). Inspirado en `sportsdataverse-data`.

Se leen con el paquete [`mxfootball`](https://github.com/zagalseb/mxfootball-py):

```python
from mxfootball import load_onefa_teams

teams = load_onefa_teams()
```

O directo con pandas:

```python
import pandas as pd

url = "https://raw.githubusercontent.com/zagalseb/mxfootball-data/main/onefa/teams/onefa_teams.parquet"
teams = pd.read_parquet(url)
```

## Donde vive cada cosa

| Tipo de dato | Donde |
|---|---|
| Archivos chicos (equipos, catalogos) | Dentro del repo: `<liga>/<dato>/<liga>_<dato>.parquet` |
| Archivos grandes (play-by-play por temporada) | Releases de GitHub, un tag por dataset (`onefa_pbp`), un archivo por temporada |
| Fuentes editables | `data-raw/<liga>/` |
| Scripts que generan los parquet | `scripts/<liga>/` |

## Contenido actual

| Archivo | Contenido |
|---|---|
| `onefa/teams/onefa_teams.parquet` | Una fila por equipo de la ONEFA: nombres, colores, logos y estadio. Los equipos historicos (que ya no juegan) tienen `conferencia` vacia |
| `onefa/schedule/onefa_schedule.parquet` | Calendario y resultados desde 2018: covercero para las temporadas capturadas ahi y la Liga Mayor WIKI para las anteriores (incluye CONADEIP 2018-2019 con `league = 'CONADEIP'`) |
| `onefa/team_seasons/onefa_team_seasons.parquet` | Liga, conferencia, nivel (1 = principal, 2 = Nacional) y grupo de cada equipo por temporada |
| `data-raw/onefa/wiki/Liga_Mayor_WIKI.xlsx` | Fuente del historico. `scripts/onefa/import_wiki.py` la convierte en `schedule_historico.csv` y `team_seasons.csv` |
| `data-raw/onefa/covercero_team_crosswalk.csv` | Equipos de covercero -> `id` de mxfootball |
| `data-raw/onefa/teams.csv` | Fuente editable; de aqui se genera el parquet |
| `scripts/onefa/build_teams.py` | Valida el CSV y genera el parquet |

## LFA

| Archivo | Contenido |
|---|---|
| `lfa/teams/lfa_teams.parquet` | Una fila por franquicia de la LFA, con su nombre y logo actuales. Incluye equipos que ya no juegan (`activo = False`) |
| `lfa/team_identities/lfa_team_identities.parquet` | Una fila por etapa de nombre y logo de cada franquicia (`season_start`, `season_end`). Ejemplo: `LFA-OSO` fue Fundidores de Monterrey 2017-2024 y es Osos de Monterrey desde 2025 |
| `lfa/schedule/lfa_schedule.parquet` | Resultados desde 2016, una fila por partido. Mismas columnas base que `onefa_schedule`. `home_team` / `away_team` usan el nombre que el equipo tenia esa temporada |
| `lfa/draft/lfa_draft.parquet` | Draft de la LFA, una fila por seleccion. `college_team_id` es el `id` de la escuela en `onefa_teams` |
| `data-raw/lfa/draft_college_crosswalk.csv` | Nombre de la escuela como viene en el draft -> `id` de la ONEFA |
| `data-raw/lfa/*.csv` | Export del Google Sheet "LFA MXFOOTBALL" (`scripts/lfa/import_sheet.py`) |
| `scripts/lfa/build_lfa.py` | Valida los CSV y genera los parquet de la LFA |

Notas de la LFA:
- `week` esta vacio en las temporadas cuya semana todavia no se confirma (2019, 2020, 2023-2025 y los playoffs de 2022). `date` esta vacio en todas por ahora.
- Los nombres de los equipos en la fuente se cruzan con la columna `aliases` de `teams.csv` (separados por `;`).
- Postemporada con los mismos codigos que la ONEFA: `WC`, `QF`, `SF`, `F`.

## Columnas de `onefa_teams`

| Columna | Descripcion |
|---|---|
| `id` | Identificador estable (`borregos_mty`). Nunca se cambia |
| `nombre`, `nombre_corto` | Nombre completo y como se muestra en tablas |
| `abreviatura` | Clave corta unica (`MTY`, `ABS`) |
| `institucion` | Universidad o instituto |
| `ciudad`, `estado` | Ubicacion de la sede |
| `conferencia` | Conferencia en la que juega |
| `logo_url` | Logo en PNG para fondo claro |
| `logo_oscuro_url` | Logo para fondo oscuro (puede estar vacio) |
| `color_primario`, `color_secundario` | Colores en hex |
| `color_primario_texto`, `color_secundario_texto` | Color de texto legible sobre cada uno |
| `estadio` | Nombre del estadio |
| `estadio_lat`, `estadio_lng` | Coordenadas en grados decimales |

## Actualizar los equipos de la ONEFA

Solo hay que subir `data-raw/onefa/teams.csv`. Una GitHub Action
(`.github/workflows/build-onefa-teams.yml`) valida el CSV, regenera
`onefa/teams/onefa_teams.parquet` y lo guarda sola.

1. Editar `data-raw/onefa/teams.csv` (mismos nombres de columna) y subirlo a `main`.
2. Revisar la pestana **Actions**: palomita verde = parquet actualizado; X roja = el CSV tiene un error (el log dice cual) y el parquet anterior sigue intacto.

La validacion rechaza IDs o abreviaturas repetidos, colores que no sean `#RRGGBB`,
campos obligatorios vacios y coordenadas fuera de Mexico.

Para generarlo a mano: `python scripts/onefa/build_teams.py` (necesita `pandas` y `pyarrow`).
Si trabajas en local, haz `git pull` antes de editar, porque la Action agrega commits.

El `id` de un equipo no cambia aunque cambie su nombre; todo lo demas (juegos,
jugadores, jugadas) se va a referenciar con ese `id`.
