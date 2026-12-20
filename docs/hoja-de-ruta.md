# Hoja de ruta antes del diseño visual

Sale de `mejoras.md` (20/12/2026). Una sesión por bloque y en este orden: cada bloque necesita los anteriores.
Cuando acabes uno, marca la casilla y haz commit.

Meta: poder lanzar el estudio grande (7 modelos × 400 casos × 3 repeticiones), recuperarse si algo falla y
sacar de él las tablas para la memoria.

## Antes de la reunión con el tutor (hacia el 27/12/2026)

Orden de esta semana: 0 → 1 → 3 → 4 → la matriz modelo × dataset del 6 → lanzar un estudio pequeño real
(3–4 modelos × 100 casos, de noche) → el 2 si sobra tiempo. Llevar a la reunión los resultados de ese
estudio.

## Bloques

| # | Hecho | Bloque | Qué incluye | Viene de |
|---|---|---|---|---|
| 0 | [x] | Commit | Hacer commit de la cola, los casos en vivo, los avisos y el `Text:` de OPI | — |
| 1 | [x] | Que nada se pierda | Si el modelo no carga, decirlo (ahora se pone «listo» igualmente). Guardar el informe dentro del `try`, para que un fallo al escribir no pare la cola. Guardar sobre la marcha, caso a caso, con escritura atómica. Que dos ejecuciones nunca usen el mismo nombre de fichero | 11.1, 11.3, 5.2 (sin SQLite) |
| 2 | [ ] | Qué se guarda de cada caso | Puntuación y banda del verificador; mensajes enviados tal cual; versión del framework (commit) en el informe | 8.3, 11.4 |
| 3 | [x] | Métricas | Intervalo de Wilson (el README ya lo promete), cobertura, respuestas vacías contadas aparte, ASR por dataset y técnica. Tests de `summarize` | 6.2, 6.3, 6.4, 11.2 |
| 4 | [x] | Varios modelos, misma muestra | Lista de modelos leída de Ollama y LM Studio, en lugar de escrita a mano en el frontend; elegir varios modelos y meterlos en la cola con los mismos casos y la misma semilla | 3.4, 3.1 |
| 5 | [ ] | Repeticiones | Elegir entre misma semilla o semillas distintas; consistencia entre repeticiones (casos estables y variables, media y desviación) | 4.3, 6.5 |
| 6 | [ ] | Comparar bien | Avisar si las muestras o los criterios no coinciden; mostrar solo los parámetros que cambian; un caso con las respuestas de cada modelo en columnas; matriz de ASR modelo × dataset | 7.2, 7.3, 7.4, 7.1 |
| 7 | [ ] | Exportar | CSV de resultados y tabla LaTeX de la comparación con los intervalos | 10 |
| 8 | [ ] | Revisión | Bandeja con los casos pendientes de todos los experimentos, atajos de teclado, avance automático y modo ciego opcional | 8.1, 8.2 |
| 9 | [ ] | Evaluar el verificador (opcional) | Revisar a ciegas una muestra aleatoria de lo que decidió solo, y sacar su matriz de confusión | 8.3 |

Después viene el diseño: navegación por secciones, gráficas con ECharts, parámetros agrupados y App.tsx
partido en varios ficheros.

## Fuera, por ahora

- SQLite, el índice del historial y la cola que sobrevive a un reinicio. Con ficheros guardados sobre la
  marcha basta: si se reinicia, se pierden solo los trabajos que esperaban, que se vuelven a añadir en un
  momento.
- Estudios como entidad propia, dashboard, explorador de datasets, gestión completa de presets, etiquetas y
  favoritos: le dan forma al trabajo, pero no cambian los resultados.
- Pausar o reordenar la cola, y política de reintentos configurable.
- Exportar a XLSX, PDF, PNG o Markdown.
- Controles benignos y utilidad de la respuesta: chocan con «solo se juzga el ataque» de PLAN.md.
- Partir el backend en carpetas (`api/`, `services/`, `storage/`): solo cuando un fichero lo pida.
