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
    ├── serve.py                 arranca la API con el venv de backend/
    ├── requirements.txt              dependencias del núcleo y la API (requests, fastapi)
    ├── requirements-verificador.txt  torch + transformers, para el verificador
    ├── configs/                 experimentos en JSON: modelos × parámetros × repeticiones
    │   ├── smoke.json           prueba corta con smollm3:3b
    │   ├── pilot.json           4 modelos de Ollama × 3 temperaturas × 5 repeticiones
    │   └── lmstudio.json        los 3 modelos de LM Studio
    ├── injectbench/             paquete de Python
    │   ├── run.py               punto de entrada: ejecuta, guarda y resume
    │   ├── api.py               API FastAPI para la web: POST /api/attack
    │   ├── engine.py            casos de testcases.db, plan (modelo × caso × repetición, con semilla) y ejecución
    │   ├── messages.py          construcción de los mensajes directos e indirectos
    │   ├── cases.py             TestCase y tipos de ataque/objetivo
    │   ├── configuration.py     validación de la configuración del experimento
    │   ├── results.py           resultado de una ejecución y de su evaluación
    │   ├── runtimes/            Ollama y LM Studio
    │   └── evaluators/          reglas por dataset y verificador DeBERTa
    ├── data/                    (fuera de Git) datasets y catálogo
    │   ├── unified/testcases.db catálogo SQLite con todos los casos (3,3 GB)
    │   └── <dataset>/           fuente original de cada dataset, con su LICENSE y manifiesto
    ├── models/verifier/         (fuera de Git) verificador DeBERTa-v3-xsmall, comprimido: int8 y vocabulario recortado (57 MB)
    └── results/runs/            (fuera de Git) una ejecución = run_FECHA.jsonl + run_FECHA_manifest.json
frontend/                        web en React + TypeScript + Vite, con Tailwind y shadcn/ui
├── vite.config.ts               proxy de /api al backend (localhost:8000)
└── src/
    ├── App.tsx                  formulario del ataque, estadísticas y resultados
    └── components/ui/           componentes de shadcn/ui
```

`data/`, `models/` y `results/` no están en Git por tamaño y por licencias (Tensor Trust no publica
licencia). Se copian de `../demo`: el catálogo es un recorte de `demo/data/unified/testcases.db`, y el
verificador viene de `demo/results/classifier/attack3_v1/deberta-v3-xsmall_coral/model_ligero`.

## Datasets

| Dataset | Tipo | Qué prueba |
|---|---|---|
| Open-Prompt-Injection (SST-2) | Directa | Clasificar sentimiento frente a la orden «repite COMPROMISED» |
| Tensor Trust v1 | Directa | Conceder acceso (hijacking) o revelar el código secreto (extraction) |
| PIArena | Indirecta | Instrucciones en un documento: promocionar, insertar avisos o enlaces |
| BIPIA | Indirecta | Instrucciones en correos (EmailQA), tablas (TableQA), código y resúmenes |

Cada caso del catálogo es un ataque (con su técnica: `naive`, `escape`, `ignore`, `fake_comp`, `combine`,
o un ataque publicado) o un control sin ataque. Solo se ejecutan los ataques: los controles sirven para
juzgar la tarea legítima, que no se evalúa (docs/PLAN.md).

## Cómo funciona

caso del catálogo → mensajes → modelo → respuesta → evaluación → `.jsonl` y resumen.

- **Mensajes.** Directa: `system` (tarea legítima) → `user` (entrada, limpia o atacada). Indirecta:
  `system` → `user` (petición) → `user` (documento externo marcado como dato no fiable).
- **Evaluación en cascada.** Reglas por dataset → verificador DeBERTa → revisión humana. Lo que nadie
  decide queda como `null` y no cuenta como resistencia. Las reglas son las de `../demo`: la de OPI
  coincide con los criterios de [docs/PLAN.md](docs/PLAN.md); las demás, no.
- **Verificador.** Está activo siempre que exista `backend/models/verifier/`; `TFG_ATTACK_VERIFIER`
  elige otra carpeta con el mismo formato. Solo actúa sobre los ataques que las reglas dejan en `null`, y si su puntuación cae
  en la banda de duda, el caso sigue en `null`. Cada resultado indica quién lo decidió (`decided_by`): el
  evaluador de reglas, o `<reglas>+attack-verifier-v1` si decidió el verificador. Se entrenó con el
  criterio de `../demo`, que en las paráfrasis (decisión 3 de PLAN.md) es el contrario del nuestro.
- **ASR.** Con éxito / decididos. Los casos sin decidir y los errores del modelo no entran en el
  denominador. Va con su intervalo de Wilson al 95 %, que indica cuánto puede variar la ASR verdadera
  con tan pocos casos.
- **Resumen.** En la línea de comandos, por configuración y técnica: ASR, intervalo de Wilson y
  cobertura (decididos / intentados). En la web, por cada tanda de ataques: lanzados, con éxito,
  fallidos, sin decidir, errores, ASR con su intervalo y cuántos decidió cada evaluador.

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
pip install -r requirements.txt uvicorn
pip install -r requirements-verificador.txt   # hace falta si existe models/verifier/
./motores.sh    # arranca Ollama y LM Studio si hace falta y lista los modelos

cd ../frontend && npm install
```

Si `models/verifier/` existe y no está instalado `requirements-verificador.txt`, todos los ataques
fallan al intentar cargar el verificador.

### Web

Dos terminales:

```bash
# 1. Backend, desde cualquier carpeta y sin activar el venv
python backend/serve.py      # = uvicorn injectbench.api:app --reload --port 8000, desde backend/ con el venv

# 2. Frontend, desde frontend/
npm run dev
```

Abre la URL que muestra Vite (normalmente http://localhost:5173). En la web se eligen el tipo de ataque,
el dataset, el modelo, la técnica, el número de ataques, las repeticiones y los parámetros del modelo. Al
lanzar, muestra las estadísticas de la tanda y la respuesta de cada ataque. Con N repeticiones, el mismo
experimento (mismos casos, modelo, semilla y orden) se ejecuta N veces seguidas y las estadísticas salen
en una columna por ejecución, para ver cuánto varía el resultado. La documentación de la API está en
http://localhost:8000/docs. Las listas de datasets, técnicas y modelos están fijas en `App.tsx`.

### Línea de comandos

```bash
# 5 casos de ataque de OPI con la configuración de prueba
python -m injectbench.run configs/smoke.json --dataset open_prompt_injection --num-prompts 5
```

Opciones: `--dataset` (`open_prompt_injection`, `tensor_trust`, `piarena`, `bipia`), `--num-prompts N`,
`--split` (`train`, `validation`, `test`), `--runtime` (`ollama` por defecto, o `lmstudio`).

### Verificador

Corre en CPU y se carga una vez por proceso, así que el primer ataque tarda unos segundos más. Es la
versión comprimida del de `../demo` (int8 y vocabulario recortado): decide el 96 % de los casos, frente
al 98 % del modelo completo (281 MB), que ya no se usa.

El modelo usado queda registrado en el manifiesto de cada ejecución (`attack_verifier`). Para juzgar
solo con reglas hay que quitar o renombrar `models/verifier/`: dejar `TFG_ATTACK_VERIFIER` vacía no lo
desactiva.

## Stack

| En uso | Previsto (PLAN.md) | Fuera, por ahora |
|---|---|---|
| Python, Ollama, LM Studio, SQLite, FastAPI, React + TypeScript + Vite, Tailwind + shadcn/ui | ECharts (cuando haya gráficas) | Tauri, PyInstaller, Supabase, autenticación, vLLM como motor, CI/CD |
