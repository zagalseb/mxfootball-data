# Yardas en el play-by-play de la ONEFA

Cada jugada tiene dos numeros de yardas (definicion de PFF):

| Columna | Que es |
|---|---|
| `yards` | Lo que avanzo la jugada. Corta en el spot foul; si un castigo la anula conserva lo corrido (y `no_play` = true, no cuenta en estadisticas); 0 en incompletos; en un TD llega hasta la goal line |
| `net_yards` | Cuanto cambio la linea de scrimmage de esta jugada a la siguiente, desde la perspectiva del equipo que tenia el balon al empezar. **Nunca vacio** |

## Reglas de `net_yards` (columna `net_yards_rule`)

| Regla | Caso | Valor |
|---|---|---|
| `los_siguiente` | Caso general | LOS de esta jugada → LOS de la siguiente |
| `td` | TD de la ofensiva | Distancia a la goal line (pase de 23 desde el 15 = 15) |
| `intercepcion` | Intercepcion, aunque haya castigo en el regreso | 0. Si un castigo anula la jugada, se usa `los_siguiente` |
| `incompleto` | Pase incompleto sin castigo aceptado | 0. Con castigo, `los_siguiente` |
| `fg_bueno` | Field goal bueno | 0. Fallado o bloqueado: `los_siguiente` |
| `pat` | Punto extra / dos puntos | 0 |
| `safety` | Safety | Hasta la goal line propia |
| `td_defensa` | La defensa anota con el balon que se perdio | Hasta donde lo recupero la defensa |
| `fin_de_jugada` | Ultima jugada de la mitad (no hay siguiente LOS) | Hasta donde termino la jugada o el castigo |

En patadas, la LOS es el punto de la patada (kickoff) o del snap (punt), y la
siguiente LOS es donde empieza la ofensiva del otro equipo. Ejemplo: kickoff
desde el 35, touchback al 25 → `net_yards` 40; regresada al 23 → 42; con
castigo de 10 al equipo que regresa → 52.

## Columnas relacionadas

| Columna | Que es |
|---|---|
| `yds_penalty` | La parte de `net_yards` que viene de castigos (`net_yards - yards`, cuando no hay fumble) |
| `kick_yards` | Distancia de la patada (kickoff, punt) o del intento de FG |
| `return_yards` | Yardas del regreso de kickoff o punt |
| `net_yards_db` | El `net_yards` guardado en covercero.plays, solo como referencia |
| `net_check` | `ok` / `revisar`: sin castigo ni fumble, `net_yards` debe ser igual a `yards`; en un castigo, igual a la nueva LOS capturada. `revisar` casi siempre es un spot mal capturado |

## Ejemplos del documento

| Jugada | `yards` | `net_yards` |
|---|---|---|
| Carrera de 4 | 4 | 4 |
| Carrera de 4 anulada por holding en el backfield | 4 | -10 |
| Holding 2 yardas pasando la LOS (spot foul) | 2 | -8 |
| Fumble a las 4, la defensa recupera 2 mas adelante | 4 | 6 |
| Fumble a las 4, retrocede 2 y recupera un companero | 4 | 2 |
