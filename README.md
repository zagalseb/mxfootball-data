# mxfootball-data

Datos de futbol americano en Mexico en archivos parquet, para leerlos desde Python.
Una carpeta por liga (`onefa/` y `lfa/`). Inspirado en `sportsdataverse-data`.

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
| `lfa/teams/lfa_teams.parquet` | Una fila por equipo de la LFA (activos e historicos), con colores y logo actual |
| `lfa/team_identities/lfa_team_identities.parquet` | Nombre, abreviatura y logo de cada equipo por rango de temporadas (Fundidores 2017-2024 -> Osos 2025-) |
| `lfa/logos/lfa_logos.parquet` | Logos de Supabase Storage por equipo y rango de temporadas |
| `lfa/schedule/lfa_schedule.parquet` | Resultados 2016-2026, una fila por partido |
| `lfa/draft/lfa_draft.parquet` | Draft 2025, 2026 y 2027, una fila por pick |
| `lfa/rosters/lfa_rosters.parquet` | Rosters por temporada (por ahora 2026) |
| `data-raw/lfa/LFA_MXFOOTBALL.xlsx` | Fuente de todo lo de la LFA: el Google Sheet "LFA MXFOOTBALL" descargado como Excel |
| `data-raw/lfa/school_crosswalk.csv` | Nombre de escuela (como viene en draft/rosters) -> `id` de equipo ONEFA |
| `scripts/lfa/build_lfa.py` | Valida el Excel y genera todos los parquet de la LFA |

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

## Actualizar la LFA

Todo sale del Google Sheet **LFA MXFOOTBALL** (pestanas `teams_lfa`, `team_identities`,
`logos_lfa`, `games_LFA`, `draft_LFA`, `rosters_lfa`).

1. En el Sheet: Archivo > Descargar > Microsoft Excel (.xlsx).
2. Guardarlo como `data-raw/lfa/LFA_MXFOOTBALL.xlsx` y subirlo a `main`.
3. La Action `build-lfa.yml` regenera los parquet de `lfa/`. X roja = el log dice que fila falla.

Reglas que revisa el script:

- Todo equipo que aparezca en juegos, draft o rosters tiene que resolverse con `team_abbr`
  o con la columna `aliases` de `teams_lfa` (separados por `;`, sin importar acentos ni mayusculas).
- Marcador en `games_LFA` como `visita - local` (`13 - 29`).
- `semana`: numero = semana de temporada regular; texto (`Semifinal`, `Final`) = ronda de playoffs.
- `draft_LFA`: sin picks repetidos por ano; `Nota` es opcional (trades).
- `rosters_lfa`: necesita la columna `Temporada`. Alturas o pesos raros solo generan un aviso.

`game_id` es `LFA-<temporada>-<nnn>` en orden de fecha dentro de la temporada. La fecha
se usa solo para ordenar y no se publica. Si cambia el orden de los juegos de una temporada,
cambian sus `game_id`.
