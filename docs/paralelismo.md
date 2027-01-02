# Propuesta: aprovechar un ordenador más potente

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
