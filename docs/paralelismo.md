# Propuesta: aprovechar un ordenador más potente

Diseño del 26/12/2026. **El paso 1 está hecho (2/1/2027)**: *Parallel cases*, en *Run*; cómo se usa, en el
[README](../README.md#going-faster). El paso 2 también, como botón opcional:
*Calibrate* mide con 1, 2, 4… y se queda con el último que mejora al menos un 10 %.

Medido en la GPU de 4 GB (una sola vez, orientativo), en tokens por segundo:

| Motor y modelo | 1 caso | 2 | 4 |
|---|---|---|---|
| LM Studio, granite-4.1-3b | 53 | 85 | 122 |
| Ollama, phi4-mini (`OLLAMA_NUM_PARALLEL=4`) | 45 (64 con el máximo en 1) | 73 | 103 |

Ollama reserva memoria para su máximo aunque no se use: con 8, parte del modelo sale de la GPU y enviar 4 baja a 71.
Entre 1 y 4 casos a la vez cambiaron de 3 a 5 de 16 respuestas, según la prueba, y como mucho un veredicto.

**Antes del estudio:** unos 100 casos con la misma semilla, dos veces con 1 y una con 4. Si con 4 cambian más o menos
los mismos veredictos que entre las dos de 1, usar 4 en todos los modelos; si no, 1.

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
