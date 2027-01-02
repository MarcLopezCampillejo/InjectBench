#!/usr/bin/env bash
# Arranca Ollama (11434) y el servidor de LM Studio (1234) si no están ya en marcha,
# y lista los modelos descargados en cada uno.
# Uso: ./motores.sh               los arranca
#      ./motores.sh --parallel 4  Ollama responderá hasta 4 casos a la vez (lo reinicia: sin experimentos en marcha)
set -u

OLLAMA_URL="${OLLAMA_BASE_URL:-http://127.0.0.1:11434}"
LMS="$(command -v lms || echo "$HOME/.lmstudio/bin/lms")"

# Espera hasta 15 s a que responda una URL.
esperar() {
    for _ in $(seq 15); do
        curl -sf "$1" > /dev/null && return 0
        sleep 1
    done
    return 1
}

if [ "${1:-}" = --parallel ]; then
    [[ "${2:-}" =~ ^[1-9][0-9]*$ ]] || { echo "uso: $0 --parallel N (1 o más)"; exit 1; }
    if systemctl cat ollama > /dev/null 2>&1; then  # servicio del sistema: queda guardado
        # zz: se lee el último, así que gana a otros ajustes del servicio.
        sudo mkdir -p /etc/systemd/system/ollama.service.d &&
            printf '[Service]\nEnvironment="OLLAMA_NUM_PARALLEL=%s"\n' "$2" | sudo tee /etc/systemd/system/ollama.service.d/zz-injectbench.conf &&
            sudo systemctl daemon-reload && sudo systemctl restart ollama || exit 1
        # Sin esperar, abajo parecería apagado y se arrancaría otro Ollama, que le quitaría el puerto.
        esperar "$OLLAMA_URL/api/version" || { echo "no responde: mira journalctl -u ollama"; exit 1; }
    else
        export OLLAMA_NUM_PARALLEL="$2"  # lo hereda el ollama serve de abajo
        pkill -x ollama && sleep 1
        echo "vale hasta que Ollama se cierre; para dejarlo fijo: export OLLAMA_NUM_PARALLEL=$2 en tu ~/.profile"
    fi
fi

echo "== Ollama"
if curl -sf "$OLLAMA_URL/api/version" > /dev/null; then
    echo "ya estaba en marcha"
elif command -v ollama > /dev/null; then
    # Mismos ajustes que en la documentación: más capas en la GPU de 4 GB.
    OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0 nohup ollama serve > /tmp/ollama.log 2>&1 &
    esperar "$OLLAMA_URL/api/version" && echo "arrancado (log en /tmp/ollama.log)" || echo "no responde: mira /tmp/ollama.log"
else
    echo "ollama no está instalado"
fi
command -v ollama > /dev/null && ollama list

echo
echo "== LM Studio"
if [ -x "$LMS" ]; then
    # Puerto fijo: la API busca LM Studio en el 1234 (LMSTUDIO_BASE_URL).
    "$LMS" server start --port "${LMSTUDIO_PORT:-1234}"
    "$LMS" ls
else
    echo "no encuentro el CLI lms: abre LM Studio una vez y ejecuta ~/.lmstudio/bin/lms bootstrap"
fi
