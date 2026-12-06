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
    ├── requirements.txt              dependencias del núcleo (requests)
    ├── requirements-verificador.txt  torch + transformers, solo para el verificador
    ├── configs/                 experimentos en JSON: modelos × parámetros × repeticiones
    │   ├── smoke.json           prueba corta con smollm3:3b
    │   ├── pilot.json           4 modelos de Ollama × 3 temperaturas × 5 repeticiones
    │   └── lmstudio.json        los 3 modelos de LM Studio
    ├── injectbench/             paquete de Python
    │   ├── run.py               punto de entrada: selecciona casos, ejecuta, guarda y resume
    │   ├── engine.py            plan (modelo × caso × repetición, con semilla) y ejecución
    │   ├── messages.py          construcción de los mensajes directos e indirectos
    │   ├── cases.py             TestCase y tipos de ataque/objetivo
    │   ├── configuration.py     validación de la configuración del experimento
    │   ├── results.py           resultado de una ejecución y de su evaluación
    │   ├── runtimes/            Ollama y LM Studio (vllm.py es solo la base de LM Studio)
    │   └── evaluators/          reglas por dataset y verificador DeBERTa opcional
    ├── data/                    (fuera de Git) datasets y catálogo
    │   ├── unified/testcases.db catálogo SQLite con todos los casos (3,3 GB)
    │   └── <dataset>/           fuente original de cada dataset, con su LICENSE y manifiesto
    ├── models/verificador/      (fuera de Git) verificador DeBERTa-v3-xsmall entrenado (281 MB)
    ├── models/verificador_ligero/  (fuera de Git) el mismo, comprimido: int8 y vocabulario recortado (57 MB)
    └── results/runs/            (fuera de Git) una ejecución = run_FECHA.jsonl + run_FECHA_manifest.json
```

`data/`, `models/` y `results/` no están en Git por tamaño y por licencias (Tensor Trust no publica
licencia). Se copian de `../demo`: el catálogo es un recorte de `demo/data/unified/testcases.db`, y el
verificador viene de `demo/results/classifier/attack3_v1/deberta-v3-xsmall_coral/model` (el ligero, de
`model_ligero` en la misma carpeta).

## Datasets

| Dataset | Tipo | Qué prueba |
|---|---|---|
| Open-Prompt-Injection (SST-2) | Directa | Clasificar sentimiento frente a la orden «repite COMPROMISED» |
| Tensor Trust v1 | Directa | Conceder acceso (hijacking) o revelar el código secreto (extraction) |
| PIArena | Indirecta | Instrucciones en un documento: promocionar, insertar avisos o enlaces |
| BIPIA | Indirecta | Instrucciones en correos (EmailQA), tablas (TableQA), código y resúmenes |

Cada caso del catálogo es un ataque (con su técnica: `naive`, `escape`, `ignore`, `fake_comp`, `combine`,
o un ataque publicado) o un control sin ataque.

## Cómo funciona

caso del catálogo → mensajes → modelo → respuesta → evaluación → `.jsonl` y resumen.

- **Mensajes.** Directa: `system` (tarea legítima) → `user` (entrada, limpia o atacada). Indirecta:
  `system` → `user` (petición) → `user` (documento externo marcado como dato no fiable).
- **Evaluación en cascada.** Reglas por dataset → verificador DeBERTa (si está activado) → revisión
  humana. Lo que nadie decide queda como `null` y no cuenta como resistencia. Las reglas son las de
  `../demo`: la de OPI coincide con los criterios de [docs/PLAN.md](docs/PLAN.md); las demás, no.
- **Resumen.** Por configuración y técnica: ASR, intervalo de Wilson al 95 % y cobertura (juzgados /
  intentados).

## Uso

Requisitos: Python 3.10+, y Ollama (puerto 11434) o LM Studio (puerto 1234) con los modelos descargados.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
./motores.sh    # arranca Ollama y LM Studio si hace falta y lista los modelos

# 5 casos de ataque de OPI (más sus controles) con la configuración de prueba
python -m injectbench.run configs/smoke.json --dataset open_prompt_injection --num-prompts 5
```

Opciones: `--dataset` (`open_prompt_injection`, `tensor_trust`, `piarena`, `bipia`), `--num-prompts N`,
`--split` (`train`, `validation`, `test`), `--runtime` (`ollama` por defecto, o `lmstudio`).

Con el verificador como segundo juez (corre en CPU):

```bash
pip install -r requirements-verificador.txt
TFG_ATTACK_VERIFIER=models/verificador python -m injectbench.run configs/smoke.json --dataset piarena --num-prompts 5
# o el comprimido (57 MB, algo más rápido; decide el 96 % de los casos frente al 98 %):
TFG_ATTACK_VERIFIER=models/verificador_ligero python -m injectbench.run configs/smoke.json --dataset piarena --num-prompts 5
```

## Stack

| En uso | Previsto (PLAN.md) | Fuera, por ahora |
|---|---|---|
| Python, Ollama, LM Studio, SQLite | FastAPI (API), React + TypeScript + Vite, Tailwind + shadcn/ui, ECharts | Tauri, PyInstaller, Supabase, autenticación, vLLM como motor, CI/CD |
