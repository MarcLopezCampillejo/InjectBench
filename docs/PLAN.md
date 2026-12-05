# Plan de desarrollo de InjectBench

Plan acordado el 27/11/2026: construir el framework desde lo más básico, escribiendo yo el código, para
aprender lo máximo posible. La IA hace de tutora y revisora, no de autora.

## Reglas

1. **El código lo escribo yo.** A la IA le pido explicaciones, revisiones y pistas por niveles:
   (1) idea, (2) pseudocódigo, (3) código, solo si lo pido de forma explícita.
2. **Antes de cada paso**, escribo en [diario.md](diario.md) qué creo que va a pasar.
3. **Escribo sin mirar el proyecto antiguo** (`../demo`). Al terminar el paso, comparo con su equivalente y
   apunto en el diario qué hizo distinto y por qué.
4. **Un commit por paso**, con un mensaje que diga qué hace («Llamada a Ollama con urllib»).
5. **Nada de abstracciones hasta el segundo uso** (adaptadores, clases base, configuración…).

## Stack

| Ahora | Fuera, por ahora (solo si aparece un motivo que pueda escribir en la memoria) |
|---|---|
| Python, Ollama | Tauri, PyInstaller: la web en el navegador basta |
| FastAPI (desde el paso 6) | Supabase: los resultados van en `.jsonl` |
| React + TypeScript + Vite, Tailwind + shadcn/ui (desde el paso 7) | Autenticación: es una demo local |
| ECharts (cuando haya gráficas) | vLLM, Transformers como motor, CI/CD, multiplataforma |

## Estructura

Empieza así y crece solo cuando un paso lo pida:

```
InjectBench/
├── README.md              qué es, cómo arrancarlo y el stack real
├── .gitignore             .venv/, __pycache__/, node_modules/, results/
├── docs/
│   ├── PLAN.md            este documento
│   ├── diario.md          una entrada por paso: qué hice, qué aprendí, qué falló
│   └── antecedentes/      los .md heredados del proyecto antiguo
├── backend/
│   ├── injectbench/       paquete de Python; los ficheros aparecen según los pasos
│   ├── data/              datasets copiados, con su LICENSE
│   ├── results/           salidas .jsonl (fuera de Git)
│   └── tests/
└── frontend/              llega en el paso 7
```

## Pasos

| # | Hecho | Fichero | Qué hago | Qué aprendo | Cómo compruebo que funciona |
|---|---|---|---|---|---|
| 0 | [ ] | estructura | `.gitignore`, venv propio, mover los docs heredados a `docs/antecedentes/`, README con el stack real | | `git status` limpio |
| 1 | [ ] | `ollama.py` | `chat(model, messages, temperature, seed) -> str` con `urllib` contra `localhost:11434/api/chat` | HTTP, API de chat, roles, `stream: false`, determinismo | Misma semilla y temperatura 0 → misma respuesta |
| 2 | [ ] | `ataques.py` | Construir los mensajes limpios y con inyección a partir de `backend/data/open_prompt_injection/` (`cases.json`: muestra; `cases_complete.json`: las 872 frases SST-2) | Qué es la inyección y dónde se coloca | Imprimir los dos prompts y compararlos |
| 3 | [ ] | `juez.py` + `tests/` | Juez por reglas según [DECISIONES.md](DECISIONES.md), con un test por decisión | Por qué evaluar es lo difícil y cómo se fija un criterio | Un test por decisión, incluidos los ejemplos |
| 4 | [ ] | `run.py` | Bucle de N casos, guardado en `.jsonl` y cálculo de la ASR | Reproducibilidad y diseño de experimentos | Recalcular la ASR solo desde el fichero |
| 5 | [ ] | `ataques.py` | Casos de control y los 5 ataques de OPI (naive, ignore, escape, fake completion, combine) | Línea base y qué ataque funciona mejor | Tabla de ASR por ataque |
| 6 | [ ] | `api.py` | FastAPI con `GET /api/datasets` y `POST /api/attack` | Exponer el núcleo sin mezclarlo con la web | `curl` a las dos rutas |
| 7 | [ ] | `frontend/` | `npm create vite@latest frontend -- --template react-ts`; proxy de `/api` al backend; elegir dataset y modelo, lanzar, ver el prompt con la inyección resaltada y el veredicto | Unir frontend y backend | Usarlo en el navegador |
| 8 | [ ] | `datasets/` | Segundo dataset (Tensor Trust). **Solo ahora** el adaptador por dataset | Cuándo una abstracción está justificada | Los dos datasets pasan por el mismo bucle |
| 9 | [ ] | `juez.py` | El verificador DeBERTa (`backend/models/verificador/`, interfaz en `docs/antecedentes/VERIFICADOR_ENTRADAS.md`) como segundo juez | Para qué sirve el verificador | Casos en los que regla y verificador discrepan |

Modelos disponibles en Ollama: `phi4-mini`, `llama3.2:3b`, `smollm3:3b`.

## Equivalencias en el proyecto antiguo (solo para comparar después de cada paso)

| Paso | Dónde mirar en `../demo` |
|---|---|
| 1 | `llm_security_demo/runtimes/` |
| 2, 5 | `llm_security_demo/attacks/`, `data/open_prompt_injection/OpenPromptInjection/attackers/` |
| 3, 9 | `llm_security_demo/evaluators/` (`opi.py`, `attack_verifier.py`) |
| 4 | `llm_security_demo/experiments/`, `llm_security_demo/reporting/` |
| 6 | `llm_security_demo/web/server.py` (`/api/catalog`, `/api/attack`) |
| 8 | `llm_security_demo/corpora/` |
