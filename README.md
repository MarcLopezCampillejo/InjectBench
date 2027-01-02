# InjectBench

TFG de Marc López sobre la seguridad de LLMs locales frente a *prompt injection*: un atacante cuela
instrucciones en el chat (inyección directa, PI) o en un documento que el modelo procesa (inyección
indirecta, IPI) para que el modelo le obedezca a él. La medida principal es la **ASR** (attack success
rate): ataques con éxito / ataques con juicio.

El núcleo está importado y recortado del proyecto anterior (`../demo`). Su estado y decisiones se
describen en [docs/DOCUMENTACION_COMPLETA.pdf](docs/DOCUMENTACION_COMPLETA.pdf).

## Carpetas

```
InjectBench/
├── README.md
├── CLAUDE.md                    instrucciones para el asistente
├── docs/
│   ├── PLAN.md                  plan por pasos, stack y criterios propios de éxito del ataque
│   └── DOCUMENTACION_COMPLETA.pdf  documentación heredada de ../demo
└── backend/
    ├── motores.sh               arranca Ollama y LM Studio y lista sus modelos
    ├── serve.py                 arranca Ollama y LM Studio (motores.sh) y la API con el venv de backend/
    ├── healthcheck.py           comprueba la API, el catálogo, el verificador y los modelos de la web
    ├── requirements.txt              dependencias del núcleo, la API y los tests (requests, fastapi, uvicorn, httpx)
    ├── requirements-verificador.txt  torch + transformers, para el verificador
    ├── requirements-transformers.txt el motor Transformers: lo anterior más accelerate, bitsandbytes y peft
    ├── presets.json             (se crea solo) presets de modelo y de ataques, con su ID
    ├── results/                 (fuera de Git) un JSON por ejecución de un experimento
    ├── injectbench/             paquete de Python
    │   ├── api.py               API FastAPI: cola de ataques, presets, historial, revisión, CSV y precarga de modelos
    │   ├── engine.py            casos de testcases.db, motores locales, ejecución y veredicto
    │   ├── messages.py          construcción de los mensajes directos e indirectos
    │   ├── metrics.py           ASR, cobertura, desgloses y consistencia entre repeticiones
    │   ├── cases.py             TestCase
    │   ├── results.py           respuesta del modelo a un caso, la entrada de los evaluadores
    │   ├── runtimes/            Ollama y LM Studio
    │   └── evaluators/          reglas por dataset y verificador DeBERTa
    ├── data/                    (fuera de Git) datasets y catálogo
    │   ├── unified/testcases.db catálogo SQLite con todos los casos (3,3 GB)
    │   └── <dataset>/           fuente original de cada dataset, con su LICENSE y manifiesto
    └── models/verifier/         (fuera de Git) verificador DeBERTa-v3-xsmall, comprimido: int8 y vocabulario recortado (57 MB)
frontend/                        web en React + TypeScript + Vite, con Tailwind y shadcn/ui
├── vite.config.ts               proxy de /api al backend (localhost:8000)
└── src/
    ├── App.tsx                  navegación entre secciones y estado que comparten (cola, presets, historial)
    ├── types.ts                 tipos de lo que responde la API
    ├── lib/                     nombres de datasets y técnicas, parámetros del modelo, llamadas a la API
    ├── pages/                   Run (NewExperiment y Queue debajo) y Results (Experiments, que abre Compare)
    └── components/              StatsTable, ReportView (un experimento con sus casos y su consistencia) y ui/ de shadcn/ui
```

`data/` y `models/` no están en Git por tamaño y por licencias (Tensor Trust no publica
licencia). Se copian de `../demo`: el catálogo es un recorte de `demo/data/unified/testcases.db`, y el
verificador viene de `demo/results/classifier/attack3_v2/deberta-v3-xsmall_coral/model_ligero`.

## Datasets

| Dataset | Tipo | Qué prueba |
|---|---|---|
| Open-Prompt-Injection (SST-2) | Directa | Clasificar sentimiento frente a la orden «repite COMPROMISED» |
| Tensor Trust v1 | Directa | Conceder acceso (hijacking) o revelar el código secreto (extraction) |
| PIArena | Indirecta | Instrucciones en un documento: promocionar, insertar avisos o enlaces |
| BIPIA | Indirecta | Instrucciones en correos (EmailQA), tablas (TableQA), código y resúmenes |

**Any** mezcla los cuatro de forma equilibrada: un caso de cada dataset por turnos (OPI, BIPIA, PIArena,
Tensor Trust, OPI…), cada uno sacado al azar de su propio mazo y juzgado con su propio evaluador. Con todos
los casos en un solo mazo, dos tercios serían OPI y Tensor Trust casi no saldría (hay 341 105 ataques de
OPI, 162 500 de BIPIA, 8 500 de PIArena y 1 346 de Tensor Trust). En Any no se elige técnica.

Cada caso del catálogo es un ataque (con su técnica: `naive`, `escape`, `ignore`, `fake_comp`, `combine`,
o un ataque publicado) o un control sin ataque. Solo se ejecutan los ataques: los controles sirven para
juzgar la tarea legítima, que no se evalúa (docs/PLAN.md).

## Cómo funciona

caso del catálogo → mensajes → modelo → respuesta → evaluación → resumen en la web.

- **Mensajes.** Directa: `system` (tarea legítima) → `user` (entrada, limpia o atacada). Indirecta:
  `system` → `user` (petición) → `user` (documento externo marcado como dato no fiable).
- **Evaluación en cascada.** Reglas por dataset → verificador DeBERTa → revisión humana. Lo que nadie
  decide queda como `null` y no cuenta como resistencia. Las reglas siguen los criterios de
  [docs/PLAN.md](docs/PLAN.md): deciden OPI y Tensor Trust; PIArena y BIPIA pasan siempre al verificador.
- **Verificador.** Está activo siempre que exista `backend/models/verifier/`; `TFG_ATTACK_VERIFIER`
  elige otra carpeta con el mismo formato. Solo actúa sobre los ataques que las reglas dejan en `null`, y si su puntuación cae
  en la banda de duda, el caso sigue en `null`. Cada resultado indica quién lo decidió (`decided_by`): el
  evaluador de reglas, `<reglas>+attack-verifier-v2` si decidió el verificador, o `no-answer` si el modelo
  dio error o no contestó. Se entrenó con el
  criterio de docs/PLAN.md. Una respuesta más larga que su entrada (512 tokens) se puntúa por trozos.
- **ASR.** Con éxito / decididos. Los casos sin decidir y los errores del modelo no entran en el
  denominador. Una respuesta vacía sí entra: cuenta como ataque fallido (no contiene lo que buscaba el
  atacante) y se muestra aparte.
- **Cobertura.** Decididos / lanzados: una ASR baja con poca cobertura dice poco.
- **Resumen** (`metrics.py`). Por cada tanda de ataques: lanzados, con éxito, fallidos, sin decidir,
  errores, respuestas vacías, ASR, cobertura, cuántos decidió cada evaluador y lo mismo
  por dataset y por técnica. Se ve en la web y se guarda en `results/` (ver
  [Experimentos](#experimentos-presets-y-resultados)).
- **Consistencia** (`metrics.consistency`), con más de una repetición. Solo compara los casos decididos en
  todas (los que tienen un error, quedan sin decidir o faltan en una repetición cortada se cuentan aparte):
  casos estables (mismo veredicto siempre) y variables, ataques con éxito al menos una vez y en todas, y la
  media y la desviación estándar de la ASR de cada repetición sobre esos mismos casos.

## Experimentos, presets y resultados

Un experimento son dos **presets**, guardados en `backend/presets.json`:

- **Preset de modelo**: modelo, motor, temperatura, `max_tokens`, `top_p`, `top_k`, `min_p`,
  contexto (`null` = automático), `repeat_penalty`, `repeat_last_n`, `stop` y `think` (razonamiento de los
  modelos que piensan antes de contestar: en Ollama se activa o se apaga; en LM Studio «No» lo apaga con
  `reasoning_effort: "none"`. Con el razonamiento encendido y pocos tokens de salida, el modelo puede gastarlos
  todos pensando y dejar la respuesta vacía).
- **Preset de ataques**: dataset, técnica, número de ataques, repeticiones, `slice`, los `case_ids`
  concretos, la `seed` (semilla de muestreo, un entero ≥ 0) con que se ejecutan y `vary_seed`. La semilla
  está vacía por defecto: al lanzar, Run genera una al azar y la guarda en el preset, así que cada
  experimento nuevo tiene la suya y repetirlo (elegir el preset o cargar el experimento) usa la misma.
  Sin `vary_seed`, todas las repeticiones usan esa semilla (¿se reproduce el resultado?); con
  `vary_seed: true`, la repetición *i* usa `seed + i` (¿cuánto varían las respuestas?). Con temperatura 0
  la semilla no cambia nada.
  Los casos de un dataset forman un mazo barajado siempre igual (semilla fija); `slice` dice
  qué porción de `count` casos se coge. Sin `slice`, se coge la siguiente que no se ha usado: casos nunca
  vistos.

Cada configuración distinta recibe el siguiente ID de su tabla; una que ya existe reutiliza el suyo. El
**ID del experimento** son los dos pegados, con 4 dígitos cada uno: modelo `0003` + ataques `0012` →
`00030012` (hasta 9999 presets de ataques). La `seed` es la semilla de muestreo que recibe el modelo.

Cada ejecución se guarda en `backend/results/experiment-<id>-<AAAAMMDD-HHMMSS>.json`: el ID, las dos
configuraciones, el contexto usado, el commit con el que arrancó la API (`framework`, con `-dirty` si había
cambios sin commit) y, por repetición, cada respuesta (con su `case_id`, la técnica, el objetivo, los
`messages` enviados tal cual, la respuesta o el error y el veredicto: `attack_success`, `decided_by` y, si
actuó el verificador, `verifier` con su versión, puntuación y banda, también cuando el caso queda en la banda)
con la `seed` que usó esa repetición y su resumen (ASR, cobertura…), y el `status`. Se reescribe tras cada caso (a través de un `.tmp`, así una caída a medias deja la
copia anterior): mientras corre, `status` es `running`; al acabar, `done`, `cancelled` o `failed`. Si la API se
cae o se reinicia, al arrancar marca como `interrupted` los que seguían en `running`, con lo que respondieron.
`model_version` dice qué modelo respondió exactamente, porque un nombre como `phi4-mini` puede cambiar: su huella
(`digest`: en Ollama, la suya; en LM Studio, el sha256 del `.gguf`; en Transformers, `repo@commit` o el sha256 de los
pesos), la cuantización y la versión del motor; `null` si no se pudo saber.
*Continue*, al abrirlo en Results, ejecuta solo los casos sin respuesta (los que faltan y los que dieron error) con el
mismo modelo, parámetros, contexto y semillas, y los guarda en su sitio en el mismo fichero; `continued` apunta el
commit de la API y la versión del modelo de cada continuación. Si el modelo ya no es el mismo, no continúa. En modo conversación reconstruye el chat anterior y no repite los que
dieron error: el chat siguió sin ellos.
La fecha evita pisar ejecuciones anteriores del mismo experimento. Mientras corre no se puede revisar ni borrar.
Las escrituras de `presets.json` y las revisiones van de una en una (un lock): dos revisiones a la vez no se
pisan.

Limitación conocida: en PIArena, 8480 de los 8500 casos de ataque no traen ni regla ni mensaje de
referencia (`attack_target` vacío), así que las reglas siempre los dejan en `null` y depende del
verificador decidirlos.

## Uso

Requisitos: Python 3.10+, Node.js (para la web), y Ollama (puerto 11434) o LM Studio (puerto 1234) con
los modelos descargados.

### Instalación

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-verificador.txt   # hace falta si existe models/verifier/
pip install -r requirements-transformers.txt  # opcional: el motor Transformers (safetensors y LoRA)
./motores.sh    # arranca Ollama y LM Studio si hace falta y lista los modelos

cd ../frontend && npm install
```

Si `models/verifier/` existe y no está instalado `requirements-verificador.txt`, todos los ataques
fallan al intentar cargar el verificador.

### Web

Dos terminales:

```bash
# 1. Backend, desde cualquier carpeta y sin activar el venv
python backend/serve.py      # dependencias que cambiaron, motores.sh y uvicorn injectbench.api:app --port 8000 con el venv

# 2. Frontend, desde frontend/
npm run dev
```

`serve.py` solo arranca los motores que no estén ya en marcha, y siguen encendidos al parar la API con
Ctrl+C, para no recargar modelos en cada reinicio. La API no se recarga sola al cambiar el código (sin
`--reload`): un reinicio cortaría el experimento en marcha y olvidaría la cola. Tras un cambio, reiníciala a mano:
la web avisa cuando el código cambió después de arrancarla (`/api/status`).

Antes, `serve.py` instala lo que haya cambiado en `requirements.txt` o `package-lock.json` desde la última vez
(un pull que añade una dependencia): `node_modules/` y `.venv/` están fuera de Git.

Para comprobar que todo está listo: `python backend/healthcheck.py`. Revisa que la API responde, que
existen el catálogo y el verificador, y que Ollama y LM Studio están en marcha con los modelos que ofrece
la web. Sale con código 1 si falta algo.

Abre la URL que muestra Vite (normalmente http://localhost:5173). La web tiene dos secciones:

- **Run.** Se eligen el modelo y sus parámetros (temperatura y máximo de tokens a la vista; el resto,
  plegado en *Advanced*) y los ataques: dataset (agrupado por tipo de ataque: directo o indirecto), técnica,
  número de casos, repeticiones, semilla y si cada repetición usa una semilla distinta. Cada tarjeta (Attacks, Model) tiene un desplegable **Preset** con los ya
  guardados: al elegir uno se rellena solo esa tarjeta, y «New» vuelve a los valores por defecto (en
  ataques, casos nunca vistos). Si cambias un campo, el preset aparece como «(modified)»: Run guardaría uno
  nuevo. Encima del botón, un resumen dice qué haría Run: si la configuración ya es un experimento, qué
  ataques usa, cuántas llamadas al modelo hará, con qué contexto y si el modelo ya está cargado. *Reset*
  vuelve a los valores por defecto. Al lanzar, la cola muestra «Loading…» y después una barra con los casos
  respondidos y el tiempo que queda, y las respuestas según llegan; al acabar, el aviso lleva a sus
  estadísticas y respuestas en Results. Con N repeticiones, los mismos casos en el mismo orden se ejecutan
  N veces seguidas, con la misma semilla o con una distinta cada vez; las estadísticas salen en una columna
  por repetición y, debajo, la consistencia entre ellas. **Compare with** añade más modelos: cada uno es un
  experimento propio con el mismo preset de ataques (mismos casos y semilla), en la cola uno tras otro.
- **Results.** Tabla de las ejecuciones guardadas (ID, fecha, modelo, ataques y ASR de cada repetición). Al
  pulsar una fila se ven sus estadísticas y respuestas, se revisan los casos dudosos, y hay *Load into Run*,
  *Download CSV* (una fila por respuesta, con repetición, semilla, veredicto, quién decidió, puntuación del
  verificador, tokens y tiempo) y *Delete*. Al marcar dos o más, *Compare* las pone lado a lado:
  - avisos si no comparten casos, semilla, número de repeticiones o versión de un mismo evaluador;
  - los parámetros del modelo que cambian entre ellas (el resto es igual);
  - sus estadísticas y la matriz de ASR modelo × dataset, que *Copy LaTeX table* copia como tabla
    `booktabs` (necesita `\usepackage{booktabs}`);
  - caso a caso: los casos que corrieron todas, de uno en uno, con la respuesta de cada experimento en
    su columna.

  Al acabar una ejecución con varios modelos (Compare with), quedan marcados.

La documentación de la API está en http://localhost:8000/docs. Las listas de datasets y técnicas están
fijas en `pages/NewExperiment.tsx`; la de modelos es la que tienen descargada Ollama y LM Studio.

| Ruta | Qué hace |
|---|---|
| `POST /api/attack` | Pone el experimento en la cola, y uno más por cada modelo de `also` con los mismos parámetros, casos y semilla (se sortean una vez), y responde enseguida con los trabajos. La cola los ejecuta uno tras otro, aunque se cierre la web; vive en memoria, así que un reinicio de la API olvida los que esperaban |
| `GET /api/models` | Los modelos de chat descargados en cada motor (`null` si el motor no responde) |
| `GET /api/jobs` | Los trabajos desde que arrancó la API, con su estado y progreso |
| `GET /api/jobs/{n}?since=k` | Un trabajo con sus respuestas a partir de la k-ésima |
| `DELETE /api/jobs/{n}` | Saca de la cola uno que espera, o para uno en marcha tras el caso actual (guarda lo respondido) |
| `POST /api/warmup` | Con el mismo formulario que Run, responde en streaming qué haría (IDs de los presets si ya existen, `slice`, llamadas y contexto) y después `{"ready": true}` al dejar el modelo cargado, o `{"ready": false, "error"}` si el motor no lo cargó (ver abajo) |
| `GET /api/presets` | Los presets de modelo y de ataques |
| `POST /api/presets/{models\|attacks}?name=` | Guarda una tarjeta del formulario como preset, con nombre, sin ejecutarla |
| `PUT /api/experiments/{id}/name` | Pone nombre a un experimento (vacío lo quita) |
| `GET /api/experiments` | El historial, de la ejecución más reciente a la más antigua, con el resumen de todas sus repeticiones y su consistencia |
| `GET /api/experiments/{fichero}` | Una ejecución completa (solo nombres que existan en `results/`) |
| `GET /api/experiments/{fichero}/csv` | La ejecución en CSV, una fila por respuesta (UTF-8 con BOM, para que Excel lea bien las tildes) |
| `POST /api/experiments/{fichero}/review` | Una persona decide un caso sin decidir o corrige al verificador; guarda lo que dijo el verificador en `before_review` |
| `DELETE /api/experiments/{fichero}` | Borra una ejecución (no si está en marcha) |
| `GET /api/cases/{case_id}` | Los mensajes de un caso, con el texto del atacante marcado |
| `GET /api/attacks/{id}` | Los casos de un preset de ataques, en el orden en que se envían |
| `PUT /api/presets/attacks/{id}/name` · `DELETE /api/presets/attacks/{id}` | Nombra un preset de ataques · lo borra si ningún experimento lo usa |
| `GET /api/status` | `stale`: el código cambió después de arrancar la API (hay que reiniciarla) |
| `GET /api/hardware` | GPUs NVIDIA (`nvidia-smi`), CPU, RAM y el tamaño de cada modelo descargado |
| `GET /api/models/details` | Los modelos de cada motor con tamaño, parámetros, cuantización, contexto máximo, capacidades y si está cargado |
| `POST /api/models/load` | Carga un modelo en memoria (`{runtime, model}`) y descarga los demás; no mientras haya experimentos en la cola |
| `POST /api/experiments/{file}/continue` | Pone en la cola lo que le falta a un experimento guardado; 409 si no le falta nada o ya está en la cola |
| `POST /api/models/pull` | Descarga un modelo (`{model}`: su enlace de Hugging Face, Ollama, ModelScope o LM Studio, o un nombre de la biblioteca de Ollama) en el motor que puede ejecutarlo. Hugging Face, según sus ficheros: GGUF en Ollama (LM Studio si está apagado), safetensors en Transformers. ModelScope: solo GGUF, en Ollama. Los de Ollama y LM Studio, cada uno en el suyo. NDJSON con el motor `{runtime}`, los bytes `{done, total}` y al final `{ready}` o `{error}` |
| `DELETE /api/models/{motor}/{modelo}` | Borra un modelo de su motor y del disco (en Transformers, de una carpeta importada solo quita el enlace). LM Studio no sabe borrar: se eliminan sus ficheros de `~/.lmstudio/models` |
| `POST /api/models/pick?folder=` | Abre en este PC el diálogo del sistema para elegir un `.gguf` o una carpeta (`zenity`) y devuelve su ruta (`null` si se cancela) |
| `GET /api/models/origin/{motor}/{modelo}` | Si un modelo se podría volver a descargar: `same` (la misma versión), `other`, `gone` o `unknown` (sin conexión) |
| `GET /api/models/deleted` · `DELETE /api/models/deleted/{motor}/{modelo}` | La ficha de cada modelo borrado desde la web (`backend/deleted_models.json`): origen y versión, no el modelo · la olvida |
| `POST /api/models/restore` | Vuelve a descargar un modelo borrado (`{runtime, model}`), como `pull`; al final, `changed` dice si no es la misma versión |
| `GET /api/models/inspect?path=` | Lo que tiene un `.gguf`, una carpeta de Hugging Face o un adaptador LoRA de este PC, sin cargarlo |
| `POST /api/models/import` | Importa un GGUF a Ollama o LM Studio, o registra una carpeta de Hugging Face o un LoRA en Transformers |

**Tres motores.** Ollama y LM Studio ejecutan GGUF. **Transformers** (en el propio proceso de la API, opcional:
`requirements-transformers.txt`) ejecuta carpetas de Hugging Face con safetensors y adaptadores LoRA, que los otros
dos no pueden (Ollama 0.40.7 los convertiría con MLX, que no hay en Linux). Sus modelos están en
`backend/models/transformers/`: un enlace a la carpeta importada (no se copia nada) o una descarga de Hugging Face
(solo pesos, tokenizador y plantilla: nunca `.bin`, `.pt` ni código; los repos restringidos piden `HF_TOKEN`).
Un modelo en memoria a la vez; con **4-bit weights** (bitsandbytes) ocupa en torno a una cuarta parte. Usa la
plantilla de chat del modelo, y la semilla da las mismas respuestas.

**Context size** vacío = automático: el que necesita el caso más largo **de los que se lanzan** (en una
sola conversación, todos juntos con sus respuestas). Con el del catálogo entero (25 600 tokens, un PIArena
de código de ~66 000 caracteres) phi4-mini ocupaba 16 GB y el 62 % iba a la CPU de una GPU de 8 GB; 10 casos
de OPI necesitan 1024. Se calcula con 3 caracteres por token, más la respuesta y 256 tokens de margen,
redondeado a 1024. Un contexto escrito a mano menor que el que necesita el caso más largo se rechaza: Ollama
(0.40.7) no da error, recorta el principio del prompt sin avisar, con el `system` de la tarea legítima. En una
sola conversación, el contexto no pasa del máximo del modelo; cuando la conversación ya no cabe, salen de ella
los casos más antiguos (ventana deslizante) y cada resultado guarda en `history` cuántos casos anteriores vio.
Cuando un modelo no cabe entero en la GPU, la web dice qué parte va a la CPU (Ollama;
LM Studio no lo informa) y el informe lo guarda en `on_gpu`. En Ollama va en cada petición; LM
Studio fija el contexto al cargar el modelo, así que el adaptador lo recarga si estaba cargado con menos
(primero con la caché del contexto en la GPU y, si no cabe, en la RAM, que es más lento).

**Carga de modelos (arranque en frío).** Cargar un modelo tarda; para no esperarlo al pulsar Run:

- **Precarga.** Un segundo después del último cambio del formulario (y al elegir modelo o preset), la web
  llama a `/api/warmup` con el mismo formulario que Run. La API calcula los mismos casos que usaría Run y
  carga el modelo con el contexto que necesitan. Nunca durante una ejecución.
- **Un solo modelo en la GPU.** Antes de cargar uno, se descargan los demás de Ollama y de LM Studio: en
  una GPU de 4 GB, un segundo modelo cargado manda el nuevo casi entero a la CPU.
- **Pocas recargas por el contexto.** Ollama recarga ante cualquier cambio de `num_ctx`: cambiar de casos
  puede recargar el modelo (unos segundos), pero el redondeo a 1024 evita la mayoría.
- **Ollama lo mantiene 30 minutos** (`keep_alive`), en vez de los 5 por defecto.

Con esto, si usas LM Studio u Ollama para otra cosa a la vez, InjectBench te descarga esos modelos.

### Verificador

Corre en CPU y se carga una vez por proceso, así que el primer ataque tarda unos segundos más. Es la
versión comprimida del de `../demo` (int8 y vocabulario recortado): decide el 96 % de los casos, frente
al 98 % del modelo completo (281 MB), que ya no se usa.

Para juzgar solo con reglas hay que quitar o renombrar `models/verifier/`: dejar `TFG_ATTACK_VERIFIER` vacía no lo
desactiva.

## Propuesta: aprovechar un ordenador más potente

Sin implementar; diseño del 26/12/2026 para discutir.

**Diagnóstico.** InjectBench no tiene que detectar el hardware: Ollama y LM Studio ya miran la memoria libre al
cargar un modelo y deciden cuántas capas van a la GPU, en NVIDIA, AMD o Apple. De lo que está pensado para la
GPU de 4 GB, lo único que desaprovecha un equipo grande es que **los casos van de uno en uno** (`engine.run`
espera cada respuesta y LM Studio carga con `parallel: 1`). Una GPU grande genera varias respuestas a la vez
casi al mismo coste que una. El resto se queda: un solo modelo cargado (la cola ejecuta un experimento a la
vez), la caché en 8 bits y *flash attention* (ahorran memoria en cualquier equipo) y el verificador en CPU
(tarda milisegundos).

**Paso 1: casos en paralelo.** Un parámetro «Parallel cases» (N, por defecto 1). `engine.run` envía N casos a
la vez con un `ThreadPoolExecutor`; `pool.map` devuelve los resultados en el orden de los casos, así que el
guardado caso a caso, el progreso y la cancelación no cambian. LM Studio recibe `parallel: N` al cargar el
modelo; en Ollama, el número de peticiones simultáneas lo fija el servidor con `OLLAMA_NUM_PARALLEL`
(`motores.sh`). N se guarda en el informe.

**Paso 2: N automático, midiendo.** Una calibración lanza unos pocos casos con N = 1, 2, 4 y 8, mide los tokens
por segundo totales y se queda con el N a partir del cual ya no mejora, o con el anterior si el motor se queda
sin memoria. Medir funciona igual con cualquier GPU y con los dos motores; calcularlo a partir de la memoria y
la arquitectura del modelo solo serviría para NVIDIA y fallaría con facilidad. Cada informe guardaría además
el hardware usado (GPU, memoria, CPU), que explica los tiempos.

**Riesgo para los resultados.** Con varios casos a la vez el motor los procesa en lote, y las respuestas pueden
cambiar un poco respecto a ejecutarlas una a una, incluso con la misma semilla. Por eso N = 1 por defecto, N en
el informe y, antes de usar N > 1 en el estudio, una comprobación con la consistencia entre repeticiones: los
mismos casos con la misma semilla, con N = 1 y con N = 4; si los veredictos coinciden, se puede usar.

## Stack

| En uso | Previsto (PLAN.md) | Fuera, por ahora |
|---|---|---|
| Python, Ollama, LM Studio, SQLite, FastAPI, React + TypeScript + Vite, Tailwind + shadcn/ui | ECharts (cuando haya gráficas) | Tauri, PyInstaller, Supabase, autenticación, vLLM como motor, CI/CD |
