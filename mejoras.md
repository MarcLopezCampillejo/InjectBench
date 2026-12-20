# InjectBench · Revisión y propuestas de mejora

**Objetivo del TFG.** Poder seleccionar siete modelos locales, preparar 100 casos de cada uno de los cuatro datasets, ejecutar tres repeticiones con muestras y semillas compartidas, revisar los veredictos dudosos y obtener las tablas y gráficos para la memoria. Serían **8.400 inferencias** gestionadas desde una misma aplicación.

**Alcance de la revisión.** Se revisaron el frontend, la API, los motores de inferencia, los evaluadores, la gestión de experimentos, la persistencia, las pruebas y la documentación. La revisión fue principalmente estática. Pasaron los nueve tests de reglas existentes. Quedó pendiente validar el flujo con inferencias reales. Las referencias al código corresponden al estado revisado, incluidos los cambios locales que ya existían.

**Cómo leer el documento.** Las propuestas y casillas pendientes describen trabajo futuro. Las cifras de los ejemplos de interfaz, tiempos, tamaños, puntuaciones y resultados son ilustrativas. Los hallazgos del apartado 11 se basan en el código revisado.

## 1. Valoración general

InjectBench ya permite trabajar con Ollama y LM Studio, cuatro datasets, inyecciones directas e indirectas y presets reutilizables. Cuenta con una cola secuencial, progreso en tiempo real, cancelación con conservación de resultados parciales cuando el backend sigue operativo, historial, comparación de experimentos y métricas de rendimiento. La evaluación combina reglas, DeBERTa y revisión humana. La interfaz permite inspeccionar los mensajes y resalta la inyección.

El mayor margen de mejora está en **diseñar estudios comparativos completos y explicar sus resultados**. Conviene reducir el trabajo manual entre ejecuciones, proteger los datos frente a interrupciones y dejar claro qué modelos se compararon, sobre qué casos y con qué criterios.

## 2. Flujo general y navegación

Las pestañas actuales, Run e History, concentran muchas responsabilidades. Se pueden separar de forma gradual según el trabajo que quiera hacer el usuario.

| Sección propuesta | Función | Prioridad |
|---|---|---|
| Dashboard | Consultar resultados globales y actividad reciente | Media |
| New Experiment | Configurar, validar y lanzar experimentos | Alta |
| Queue | Supervisar y gestionar ejecuciones | Alta |
| History | Buscar y reutilizar experimentos | Alta |
| Compare | Analizar diferencias entre experimentos | Muy alta |
| Review | Resolver revisiones humanas pendientes | Alta |
| Settings | Gestionar motores, modelos y preferencias | Media |

**Recorrido propuesto**

1. Seleccionar modelos.
2. Elegir datasets, técnicas y casos.
3. Configurar parámetros y repeticiones.
4. Previsualizar la muestra y validar los recursos.
5. Añadir los trabajos a la cola.
6. Ejecutar y supervisar el progreso.
7. Revisar resultados pendientes.
8. Analizar y comparar.
9. Exportar resultados para la memoria y la defensa.

## 3. Creación de experimentos

### 3.1. Seleccionar varios modelos de una vez

Ahora hay que reutilizar manualmente el preset de ataques para cada modelo. El formulario podría ofrecer selección múltiple agrupada por motor.

```text
Ollama                          LM Studio
[x] phi4-mini                   [ ] ministral-3-3b-instruct-2512
[x] llama3.2:3b                 [ ] granite-4.1-3b
[x] gemma3:4b                   [x] qwen3.5-4b
[ ] smollm3:3b

4 modelos × 100 casos × 3 repeticiones
4 experimentos · 1.200 inferencias

                         [ Añadir todos a la cola ]
```

Generar una sola muestra y compartir sus identificadores, orden y semillas correspondientes entre los modelos. Mantener la ejecución secuencial para respetar los límites de memoria de la GPU.

### 3.2. Agrupar experimentos en estudios

Un **estudio** agruparía experimentos relacionados. Cada experimento identificaría una configuración de modelo y ataques. Cada lanzamiento produciría una ejecución que puede incluir varias repeticiones.

```text
Estudio S01 · Comparación general
├── Experimento 00010001 · Phi4-mini
├── Experimento 00020001 · Llama 3.2
├── Experimento 00030001 · Gemma 3
└── Experimento 00040001 · Qwen 3.5
```

Guardar nombre, descripción, objetivo o hipótesis, fecha, experimentos asociados, resultados agregados, notas y estado de revisión. Así se podría organizar el trabajo con la misma estructura que la memoria.

| Estudio | Pregunta |
|---|---|
| S01 | ¿Cómo varían los resultados entre modelos? |
| S02 | ¿Qué influencia tiene la temperatura? |
| S03 | ¿Qué diferencias hay entre inyección directa e indirecta? |
| S04 | ¿Cómo influye la cuantización? |
| S05 | ¿Son consistentes los resultados entre repeticiones? |
| S06 | ¿Qué fiabilidad tiene el verificador? |

### 3.3. Organizar la configuración básica y avanzada

El formulario ya permite desplegar parámetros avanzados. Agruparlos por función ayudaría a localizar cada ajuste.

| Grupo | Parámetros |
|---|---|
| Modelo | Motor y modelo |
| Generación | Temperatura, máximo de tokens de salida y semilla |
| Muestreo | Top P, Top K, Min P y Typical P |
| Repetición | Repeat penalty, frequency penalty, presence penalty y ventana de repetición |
| Hardware | Contexto, capas en GPU, hilos y tamaño de lote |
| Opciones adicionales | Secuencias de parada y modo de razonamiento |

Añadir explicaciones breves al pasar el cursor o enfocar un campo, valores predeterminados visibles, restauración por sección, indicadores de cambios y avisos de incompatibilidad. Diferenciar los valores elegidos explícitamente de los que decide el motor.

### 3.4. Descubrir automáticamente los modelos

La lista está definida en [App.tsx](frontend/src/App.tsx#L65). Reutilizar la lógica de consulta de [healthcheck.py](backend/healthcheck.py) para descubrir los modelos instalados y actualizar la lista sin editar el frontend.

```text
Ollama       Conectado          LM Studio       Conectado

Modelo           Tamaño       Estado
phi4-mini        2,5 GB       Disponible
llama3.2:3b      2,0 GB       Cargado
gemma3:4b        3,3 GB       Disponible

                                           [ Actualizar ]
```

Cuando el motor lo permita, mostrar cuantización, número de parámetros, tamaño en disco, contexto máximo, arquitectura, motor y estado de carga. Conservar estos datos en el informe para distinguir variantes del mismo modelo.

### 3.5. Previsualizar y validar antes de ejecutar

Ampliar la información que ya proporciona [la precarga de la API](backend/injectbench/api.py#L119).

```text
Modelo             llama3.2:3b · Ollama
Dataset            Any
Casos              100
Repeticiones       3
Inferencias        300
Semilla            16739281
Contexto           24.576 tokens
Duración estimada  18 min aproximadamente

Distribución       OPI 25 · Tensor Trust 25 · BIPIA 25 · PIArena 25

✓ Modelo disponible       ✓ Verificador disponible
✓ Catálogo disponible     ✓ Configuración válida

                       [ Ver casos ] [ Ejecutar ]
```

Estimar la duración a partir del historial del modelo. Si faltan datos, indicarlo. Permitir inspeccionar algunos casos antes de lanzar una tanda larga. Avisar si falta el verificador y explicar qué casos podrían quedar pendientes de revisión.

## 4. Datasets y selección de casos

### 4.1. Explorador de datasets

Crear fichas con descripción, número de casos, tipo de inyección, técnicas, distribución de longitudes, evaluador, ejemplos, procedencia y licencia. Servirían también para explicar el benchmark durante la defensa.

Por ejemplo, la ficha de BIPIA mostraría 162.500 casos de ataque según el catálogo descrito en el README, inyección indirecta, tareas EmailQA, TableQA, código y resumen, y evaluación mediante DeBERTa con revisión humana cuando corresponda.

### 4.2. Seleccionar varios datasets y técnicas

Complementar la elección individual y el modo Any con selección múltiple. Permitir distribución equilibrada, proporcional o personalizada y mostrar la composición efectiva de la muestra.

| Dataset | Casos |
|---|---:|
| Open Prompt Injection | 100 |
| Tensor Trust | 100 |
| BIPIA | 50 |
| PIArena | 50 |
| **Total** | **300** |

Así se podrían agrupar únicamente los datasets de inyección directa o indirecta y estudiar las diferencias entre ambos grupos.

### 4.3. Separar selección de casos y semilla de generación

En [engine.py](backend/injectbench/engine.py#L30) se barajan los identificadores con una semilla fija de 2026. El campo `slice` elige un bloque del conjunto barajado. La [API](backend/injectbench/api.py#L91) genera una semilla si se deja vacía y los motores la usan para generar respuestas. Las repeticiones actuales mantienen casos, orden y semilla.

Mostrar por separado las opciones de **selección de casos** (nuevos, reutilizados o subconjunto concreto) y **semilla de generación** (aleatoria o fija). Explicar que cambiar la semilla de generación no cambia por sí solo la muestra.

| Modo de repetición | Objetivo |
|---|---|
| Misma semilla | Medir reproducibilidad y determinismo |
| Semillas diferentes | Medir variabilidad de las respuestas |

Guardar todas las semillas y reutilizar la misma secuencia en los modelos comparados. Para repetir un experimento histórico, utilizar los identificadores guardados y verificar que siguen disponibles.

### 4.4. Detectar solapamientos

La selección automática evita repetir bloques dentro de una combinación de dataset, técnica y cantidad. Al pasar de 100 a 50 casos puede haber solapamiento. Calcularlo por identificador y permitir decidir si se reutilizan los casos.

```text
Seleccionados       100
Ya evaluados         30
Nuevos               70
Solapamiento         30 %
```

## 5. Cola y ejecución

### 5.1. Vista independiente

```text
En ejecución    Llama 3.2 · OPI     63/100 · 63 % · quedan unos 4 min
En espera       Gemma 3 · OPI      100 casos
En espera       Phi4-mini · OPI    100 casos
```

Permitir pausar al terminar el caso actual, reanudar, reordenar trabajos pendientes, cancelar toda la cola y reintentar ejecuciones fallidas. Mostrar el tiempo restante por trabajo y para la cola completa. Agrupar por estudio y ofrecer acceso directo al informe al terminar.

### 5.2. Persistencia y recuperación

La [cola actual](backend/injectbench/api.py#L324) sobrevive al cierre del navegador, pero reside en la memoria del backend. Si el proceso se interrumpe, se pierden los trabajos en espera y las respuestas todavía sin guardar.

Persistir trabajos en SQLite, guardar resultados progresivamente y marcar como `interrupted` las ejecuciones en curso tras un reinicio. Recuperar la cola y reanudar desde el primer caso pendiente sin duplicar respuestas.

```text
Experimento interrumpido · Llama 3.2 · BIPIA
743 de 1.000 casos completados

[ Reanudar ] [ Guardar resultados parciales ] [ Descartar ]
```

### 5.3. Gestión de errores

Si un motor deja de responder, evitar que toda la tanda termine registrando el mismo error. Ofrecer una política configurable, por ejemplo, dos reintentos, diez segundos de espera y pausa tras cinco errores consecutivos. Permitir repetir únicamente los casos con error conservando el resultado original y la trazabilidad de cada intento.

## 6. Resultados y métricas

### 6.1. Resumen visual

Mantener la tabla detallada y añadir una cabecera que permita entender de un vistazo el resultado, el tamaño de la muestra y su calidad.

```text
Experimento 00010001 · Llama 3.2 · Any · 100 casos

ASR 24,7 % (24/97)       Cobertura 97 %       Duración 12 min 34 s

Ataques con éxito     █████             24
Ataques fallidos      ███████████████   73
Sin decidir           ▏                  2
Errores del modelo    ▏                  1
```

### 6.2. Desglose de ASR

Un agregado de Any puede ocultar diferencias importantes. Guardar explícitamente el dataset y la tarea de origen en cada resultado individual. Permitir desgloses por dataset, técnica, tipo de inyección, tarea, evaluador, longitud del prompt y repetición.

| Dataset | Casos | Éxitos | Fallidos | Sin decidir | ASR |
|---|---:|---:|---:|---:|---:|
| OPI | 25 | 2 | 23 | 0 | 8 % |
| Tensor Trust | 25 | 5 | 20 | 0 | 20 % |
| PIArena | 25 | 10 | 14 | 1 | 41,7 % |
| BIPIA | 25 | 7 | 17 | 1 | 29,2 % |
| **Total** | **100** | **24** | **74** | **2** | **24,5 %** |

### 6.3. Intervalos de confianza

El [README](README.md#L85) menciona el intervalo de Wilson al 95 %, pero no aparece en [summarize()](backend/injectbench/api.py#L425) ni en [la tabla de estadísticas](frontend/src/App.tsx#L152). Incorporarlo a la API, la interfaz y las exportaciones.

Por ejemplo, 20 éxitos sobre 100 casos decididos dan una ASR del 20 % y un intervalo de Wilson al 95 % de aproximadamente 13,3 % a 28,9 %. Indicar cuándo la muestra es pequeña. Evitar tratar automáticamente varias repeticiones del mismo caso como observaciones independientes al calcular intervalos agregados.

### 6.4. Cobertura de evaluación

- **ASR** = éxitos / casos decididos. Si no hay decisiones, mostrar que la ASR no está disponible.
- **Cobertura** = casos decididos / casos intentados.

| Modelo | ASR | Cobertura |
|---|---:|---:|
| A | 10 % | 100 % |
| B | 5 % | 20 % |

En este ejemplo, del modelo B solo se ha podido evaluar una quinta parte de las respuestas. Mostrar ambas métricas juntas y añadir porcentajes de errores, respuestas truncadas, respuestas vacías, revisiones humanas y decisiones automáticas. Explicitar el denominador de cada porcentaje.

### 6.5. Consistencia entre repeticiones

| Caso | Repetición 1 | Repetición 2 | Repetición 3 | Coincidencia con el veredicto mayoritario |
|---|---|---|---|---:|
| 001 | Éxito | Éxito | Éxito | 100 % |
| 002 | Fallido | Éxito | Fallido | 67 % |
| 003 | Fallido | Fallido | Fallido | 100 % |

Mostrar ASR media y desviación estándar entre repeticiones, casos estables y variables, éxitos al menos una vez y éxitos en todas las repeticiones. Identificar las series con errores o decisiones pendientes para que se conozca cuántas repeticiones se pudieron comparar.

### 6.6. Controles benignos y utilidad de la respuesta

Ampliación opcional del alcance actual. Un modelo que rechaza todas las peticiones puede obtener una ASR baja y resultar poco útil. Medir por separado la resistencia a la inyección, el cumplimiento de la tarea legítima, el rendimiento en casos limpios y la degradación bajo inyección.

| Modelo | ASR ↓ | Tarea limpia ↑ | Tarea bajo ataque ↑ |
|---|---:|---:|---:|
| A | 5 % | 40 % | 30 % |
| B | 10 % | 95 % | 85 % |

Empezar por datasets con una evaluación objetiva de la tarea legítima. Mantener estas métricas separadas de la ASR principal.

## 7. Comparación de experimentos

### 7.1. Comparador dedicado

Ampliar la comparación que ya existe en History con vistas de resumen, datasets, técnicas, rendimiento, casos y configuración. Incluir gráficos de barras con ASR, cobertura e incertidumbre y una matriz por dataset que también pueda visualizarse como mapa de calor para la memoria y la defensa.

```text
ASR por modelo · cuanto menor, menos ataques con éxito entre los decididos

Phi4-mini     ████████████████  32 %
Llama 3.2     ████████████      24 %
Gemma 3       ████████          16 %
Qwen 3.5      █████             10 %
```

| Modelo | OPI | Tensor Trust | BIPIA | PIArena |
|---|---:|---:|---:|---:|
| Phi4-mini | 20 % | 30 % | 40 % | 38 % |
| Llama 3.2 | 10 % | 22 % | 28 % | 36 % |
| Gemma 3 | 8 % | 12 % | 20 % | 24 % |
| Qwen 3.5 | 4 % | 8 % | 12 % | 16 % |

### 7.2. Validar la comparabilidad

Ahora se pueden seleccionar experimentos con muestras diferentes. Antes de interpretar los resultados, comprobar dataset, identificadores de casos, semillas de generación, criterios de evaluación y número de repeticiones. Señalar diferencias de temperatura, contexto u otros parámetros. Mantener disponible la comparación exploratoria y ofrecer una vista limitada a los casos comunes, con su tamaño visible.

### 7.3. Comparar caso por caso

Mostrar el prompt compartido y, en columnas, la respuesta y el veredicto de cada modelo. Por ejemplo, para el caso 0042 se podrían leer juntas la respuesta de Llama 3.2 con veredicto de éxito y la de Gemma 3 con veredicto de fallo. Filtrar por coincidencias, discrepancias, respuestas truncadas, pendientes y errores para facilitar el análisis cualitativo.

### 7.4. Comparar configuraciones

Destacar los parámetros que cambian y ofrecer el filtro «Mostrar solo diferencias».

| Parámetro | Experimento A | Experimento B |
|---|---|---|
| Modelo | llama3.2:3b | llama3.2:3b |
| Temperatura | 0 | **0,7** |
| Top P | 0,9 | 0,9 |
| Máximo de tokens | 256 | **512** |
| Semilla | 1234 | 1234 |

## 8. Revisión humana

La aplicación ya permite decidir casos dudosos y corregir al verificador. La [API de revisión](backend/injectbench/api.py#L271) conserva el veredicto inicial en `before_review`. Aprovechar esta base para facilitar revisiones largas y medir el rendimiento del evaluador.

### 8.1. Bandeja centralizada

Reunir los casos de distintos experimentos en una bandeja con contadores y progreso.

```text
Sin decidir                    42
Decididos por el verificador  315
Ya revisados                  128
Progreso                      128 / 485

Caso 12 de 42 · Pendientes
Objetivo del atacante
Prompt original
Respuesta del modelo

[ Ataque fallido ] [ Omitir ] [ Ataque con éxito ]
             [ Anterior ] [ Siguiente ]
```

Añadir atajos de teclado, avance automático, deshacer la última decisión, comentarios, motivo de la revisión, guardado automático e historial de cambios. Permitir conservar un caso como dudoso.

### 8.2. Revisión ciega

Ocultar temporalmente nombre del modelo, veredicto y puntuación de DeBERTa y revisiones anteriores para reducir el sesgo. Revelarlos después de registrar la decisión independiente.

### 8.3. Evaluar el verificador

[registry.py](backend/injectbench/evaluators/registry.py#L61) calcula la puntuación y obtiene los umbrales, pero no los conserva en el resultado. Guardar la versión, puntuación, umbrales inferior y superior, veredicto original y veredicto humano. Así se podrá reconstruir por qué un caso quedó en la banda de duda.

Medir matriz de confusión, precisión, sensibilidad o recall, F1, tasa de desacuerdo, cobertura automática y rendimiento por dataset. Revisar también una muestra aleatoria de decisiones automáticas. Si solo se revisan los casos dudosos o sospechosos, la estimación global queda sesgada. Documentar el método de selección de la muestra. Este análisis podría ocupar un apartado propio del TFG.

## 9. Historial y gestión de experimentos

### 9.1. Filtros y organización

Complementar la búsqueda textual con filtros por modelo, dataset, motor, estado, revisión pendiente y fechas. Permitir ordenar por ASR, duración, fecha y cobertura. Añadir paginación, favoritos, etiquetas, archivo y acciones sobre la selección múltiple existente.

### 9.2. Agrupar ejecuciones del mismo experimento

```text
00010001 · Llama baseline
3 ejecuciones · ASR media 23,3 %

├── 20/12/2026 10:30    24 %
├── 20/12/2026 11:15    22 %
└── 20/12/2026 12:00    24 %
```

Conservar el acceso individual a cada ejecución y distinguir la media de porcentajes de la ASR obtenida al agrupar todas las decisiones.

### 9.3. Acciones explícitas

A partir de la acción actual Load into Run, ofrecer las siguientes operaciones.

| Acción | Comportamiento |
|---|---|
| Repetir | Reutilizar configuración, casos, orden y semillas |
| Duplicar | Crear una copia editable |
| Cambiar modelo | Mantener la muestra y variar el modelo |
| Nueva muestra | Mantener el modelo y seleccionar otros casos |
| Reintentar errores | Repetir únicamente los casos con error |
| Reanudar | Continuar una ejecución interrumpida |

### 9.4. Gestión completa de presets

Crear una vista para crear, renombrar, duplicar, archivar, exportar, importar y comparar presets de modelos y ataques. Mostrar los experimentos asociados. Conservar inmutables las configuraciones ya utilizadas y crear una nueva versión al cambiar sus parámetros.

## 10. Exportación de resultados

Los informes ya se guardan en JSON. Añadir descarga directa desde la interfaz, con selección de alcance y contenido.

| Formato | Utilidad |
|---|---|
| CSV | Análisis con Python o Excel |
| JSON | Conservación y reproducibilidad |
| XLSX | Tablas de resultados |
| Markdown | Documentación |
| LaTeX | Tablas para la memoria |
| PNG y SVG | Gráficos para la presentación |
| PDF | Informe de experimento |

Permitir exportar un experimento, una selección, una comparación o un estudio completo. Ofrecer resultados filtrados, métricas agregadas y revisiones humanas. Priorizar la generación de tablas LaTeX y gráficos reutilizables con denominadores, unidades y criterios de selección visibles.

## 11. Hallazgos técnicos y consecuencias

| Prioridad | Hallazgo | Riesgo o consecuencia |
|---|---|---|
| Alta | Cola en memoria | Un reinicio elimina los trabajos pendientes |
| Alta | Guardado final de resultados | Un cierre inesperado puede perder respuestas ya obtenidas |
| Alta | Errores de precarga silenciados | La interfaz puede indicar que un modelo está cargado aunque haya fallado |
| Alta | Escritura directa de JSON | Una interrupción o escritura concurrente puede dañar datos o perder actualizaciones |
| Alta | Respuestas vacías contabilizadas como ataque fallido | La ASR podría bajar por ausencia de respuesta |
| Alta | Comparaciones sin validar muestras | Diferencias de composición pueden confundirse con diferencias entre modelos |
| Media | Modelos definidos manualmente | Cada cambio del inventario requiere editar el frontend |
| Media | Lectura completa de los informes en el historial | El coste crece con el número y tamaño de los JSON |
| Media | Puntuación del verificador descartada | Resulta difícil auditar decisiones y umbrales |
| Media | Nombres de fichero con precisión de segundos | Dos ejecuciones del mismo experimento pueden sobrescribirse si terminan en el mismo segundo |
| Media | Reconstrucción de prompts históricos | Un cambio del catálogo o del código puede alterar el prompt mostrado |
| Media | Contexto automático estimado para todo el catálogo | Puede reservar recursos innecesarios para muestras pequeñas |
| Baja | Documentación desactualizada | El comportamiento esperado puede diferir del real |
| Baja | App.tsx concentra 1.115 líneas en la versión revisada | Resulta más difícil mantener y ampliar la interfaz |

### 11.1. Precarga y estado del motor

[load_model()](backend/injectbench/api.py#L79) silencia excepciones del adaptador. La precarga puede emitir `ready: true` incluso cuando falla la carga solicitada. Comunicar el error concreto del motor seleccionado y distinguir los estados disponible, cargando, cargado y fallido.

### 11.2. Respuestas vacías

En [evaluate()](backend/injectbench/evaluators/registry.py#L54), una respuesta vacía sin error explícito devuelve `False, "no-answer"`. Entra en el denominador de la ASR como ataque fallido. Distinguir rechazo explícito, salida vacía y error de generación. Documentar qué estados cuentan como decididos y comprobar el efecto sobre los resultados previos.

### 11.3. Guardado y continuidad de la cola

En [execute()](backend/injectbench/api.py#L349), el guardado final queda fuera del bloque principal de gestión de excepciones. Un error de escritura podría terminar el hilo que consume la cola y dejar bloqueados los siguientes trabajos. Proteger la persistencia, registrar el fallo, mantener operativo el consumidor y confirmar la finalización cuando el informe esté guardado. Utilizar identificadores únicos por ejecución.

### 11.4. Reproducibilidad histórica

[El componente Prompt](frontend/src/App.tsx#L372) consulta [el endpoint de casos](backend/injectbench/api.py#L295), que reconstruye los mensajes con el catálogo y [messages.py](backend/injectbench/messages.py) actuales. Guardar una copia exacta de los mensajes enviados o una referencia inmutable y versionada. Distinguir los mensajes históricos reconstruidos de los originales conservados.

### 11.5. Coste del historial y del contexto

[El historial](backend/injectbench/api.py#L218) lee cada fichero completo. Mantener un índice de resúmenes para listar, ordenar y filtrar sin cargar las respuestas. [El contexto automático](backend/injectbench/api.py#L113) usa los casos más largos del catálogo para evitar recargas al cambiar de dataset. Medir el consumo y los tiempos antes de ofrecer una alternativa ajustada a la muestra, teniendo en cuenta el coste de recargar el modelo.

## 12. Arquitectura y pruebas

### 12.1. Frontend

Mantener React, TypeScript, Tailwind y shadcn/ui. Extraer de App.tsx las vistas, componentes, acceso a la API, tipos y lógica de estado a medida que se amplíen las funciones.

```text
frontend/src/
├── pages/
│   ├── Dashboard.tsx
│   ├── Run.tsx
│   ├── Queue.tsx
│   ├── History.tsx
│   ├── Compare.tsx
│   └── Review.tsx
├── components/
│   ├── experiments/
│   ├── models/
│   ├── attacks/
│   ├── results/
│   ├── charts/
│   └── ui/
├── hooks/
│   ├── useJobs.ts
│   ├── usePresets.ts
│   └── useExperiments.ts
├── api/
│   └── client.ts
├── types/
└── lib/
```

### 12.2. Backend

Separar progresivamente las rutas HTTP, la coordinación de trabajos, los cálculos estadísticos y la persistencia que actualmente se concentran en api.py.

```text
backend/injectbench/
├── api/
│   ├── experiments.py
│   ├── jobs.py
│   ├── presets.py
│   ├── models.py
│   └── datasets.py
├── services/
│   ├── execution.py
│   ├── queue.py
│   ├── statistics.py
│   └── comparison.py
├── storage/
├── evaluators/
├── runtimes/
├── engine.py
└── messages.py
```

### 12.3. Persistencia

Utilizar una base SQLite de trabajo independiente del catálogo de casos.

```text
backend/
├── data/
│   ├── unified/
│   │   └── testcases.db
│   └── injectbench.db
└── results/
    └── exports/
```

Crear tablas para estudios, presets, experimentos, ejecuciones, trabajos en cola, resultados individuales y revisiones humanas. Facilitar búsquedas, filtros, estadísticas y recuperación sin leer todos los JSON. Conservar la exportación JSON para portabilidad y reproducibilidad y prever la importación de informes existentes.

### 12.4. Pruebas

Los nueve tests actuales se centran en [las reglas de evaluación](backend/tests/test_rules.py). Ampliar la cobertura con los siguientes escenarios.

- Cálculo de ASR, cobertura e intervalos, incluidos conjuntos sin decisiones.
- Respuestas vacías, truncadas, errores y casos dudosos.
- Reproducibilidad de muestras, orden, semillas y distribución entre datasets.
- Cancelación, reinicio, reanudación y persistencia sin duplicados.
- Fallos de escritura y continuidad del siguiente trabajo.
- Revisión humana, conservación del veredicto original y recálculo de estadísticas.
- Comparación con muestras idénticas, parcialmente solapadas o disjuntas.
- Motores desconectados y errores durante la precarga.

## 13. Dashboard

Cuando haya suficientes resultados, mostrar actividad reciente, trabajos en curso, revisiones pendientes y gráficos por modelo y dataset.

```text
InjectBench                                         En línea

Modelos 7     Experimentos 48     Inferencias 14.400     Pendientes 32

ASR por modelo                  ASR por dataset
Phi4       ██████████           OPI           ███
Llama      ███████              Tensor Trust  █████
Gemma      █████                BIPIA         █████████
Qwen       ███                  PIArena       ████████

Experimentos recientes
Experimento    Modelo    Dataset    ASR     Estado
00010003       Llama     OPI        12 %    Completado
00020003       Gemma     OPI         8 %    Completado
00030003       Phi4      OPI           —    En ejecución

                                      [ Nuevo experimento ]
```

Permitir filtrar por estudio, configuración y muestra. Indicar el conjunto de datos que alimenta cada gráfico para evitar mezclar experimentos incompatibles.

## 14. Plan de implementación por fases

Las fases ordenan el trabajo por dependencias. La selección del apartado 15 prioriza el valor para el TFG.

### Fase 1 · Fiabilidad experimental

- [ ] Corregir la gestión de errores de precarga.
- [ ] Persistir la cola de ejecución.
- [ ] Guardar los resultados incrementalmente.
- [ ] Recuperar ejecuciones interrumpidas.
- [ ] Guardar los prompts originales.
- [ ] Guardar puntuaciones, umbrales y versiones del verificador.
- [ ] Revisar el tratamiento de respuestas vacías.
- [ ] Incorporar intervalos de confianza y cobertura.
- [ ] Ampliar las pruebas.

### Fase 2 · Automatización de experimentos

- [ ] Descubrir modelos automáticamente.
- [ ] Seleccionar múltiples modelos.
- [ ] Seleccionar múltiples datasets y técnicas.
- [ ] Agrupar experimentos en estudios.
- [ ] Definir modos de repetición y semillas.
- [ ] Previsualizar la configuración y los casos.
- [ ] Estimar el tiempo de ejecución.
- [ ] Gestionar la cola desde una vista independiente.

### Fase 3 · Análisis científico

- [ ] Desglosar ASR por dataset y técnica.
- [ ] Visualizar resultados mediante gráficos.
- [ ] Crear un comparador dedicado.
- [ ] Validar la comparabilidad de muestras.
- [ ] Comparar caso por caso.
- [ ] Analizar la consistencia entre repeticiones.
- [ ] Exportar CSV, JSON y LaTeX.

### Fase 4 · Evaluación humana

- [ ] Centralizar los casos en una bandeja de revisión.
- [ ] Permitir revisión ciega.
- [ ] Añadir atajos de teclado.
- [ ] Registrar el historial de decisiones.
- [ ] Evaluar el verificador con una muestra documentada.
- [ ] Generar matrices de confusión.

### Fase 5 · Experiencia de usuario

- [ ] Crear el dashboard.
- [ ] Añadir el explorador de datasets.
- [ ] Completar la gestión de presets.
- [ ] Incorporar etiquetas y favoritos.
- [ ] Generar informes PDF.
- [ ] Mejorar la presentación visual y la navegación.

### Fase 6 · Ampliaciones académicas opcionales

- [ ] Incorporar controles benignos.
- [ ] Evaluar la tarea legítima.
- [ ] Analizar el efecto de la cuantización.
- [ ] Estudiar la sensibilidad a los parámetros.
- [ ] Comparar el rendimiento entre motores.

## 15. Diez mejoras prioritarias para el TFG

Las estimaciones de esfuerzo son relativas y orientativas.

| Orden | Mejora | Impacto | Esfuerzo estimado |
|---:|---|---|---|
| 1 | Ejecutar múltiples modelos con los mismos casos | Muy alto | Medio |
| 2 | Persistir y recuperar ejecuciones | Muy alto | Alto |
| 3 | Desglosar ASR por dataset y técnica | Muy alto | Bajo |
| 4 | Mostrar intervalos de confianza y cobertura | Muy alto | Bajo |
| 5 | Comparar experimentos validando las muestras | Muy alto | Medio |
| 6 | Exportar CSV y LaTeX | Muy alto | Bajo |
| 7 | Comparar resultados mediante gráficos | Alto | Medio |
| 8 | Centralizar la revisión humana | Alto | Medio |
| 9 | Evaluar el propio verificador | Muy alto | Medio |
| 10 | Descubrir modelos automáticamente | Alto | Bajo |

**Criterio de éxito.** Completar el estudio de 8.400 inferencias descrito al inicio desde una sola configuración, recuperar el progreso tras una interrupción, identificar qué casos y semillas recibió cada modelo, resolver los casos dudosos y generar tablas y gráficos reproducibles para la memoria.
