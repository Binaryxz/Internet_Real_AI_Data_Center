#!/usr/bin/env bash
# Orbit (Flux): sobe Ollama (só localhost), Binary AI OS (8800) e Binary Abliterated API (8080).
# Os modelos são baixados em segundo plano na primeira subida e ficam no volume persistente.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DATA="${BX_DATA:-/appdata}"
mkdir -p "$DATA" 2>/dev/null && touch "$DATA/.w" 2>/dev/null || DATA="$ROOT/.data"
mkdir -p "$DATA/ollama" "$DATA/os" "$DATA/api"
echo "dados em $DATA"

export OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS="$DATA/ollama" OLLAMA_KEEP_ALIVE=-1 \
       OLLAMA_MAX_LOADED_MODELS="${OLLAMA_MAX_LOADED_MODELS:-2}" OLLAMA_NUM_PARALLEL="${OLLAMA_NUM_PARALLEL:-2}"
"$ROOT/.ollama/bin/ollama" serve > "$DATA/ollama.log" 2>&1 &
PIDS=($!)
trap 'kill "${PIDS[@]}" 2>/dev/null' EXIT INT TERM
for _ in $(seq 1 60); do python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:11434/api/version',timeout=2)" 2>/dev/null && break; sleep 1; done

if [ "${BX_PULL:-1}" = "1" ]; then
  ( for m in ${BX_MODELS:-hf.co/huihui-ai/Huihui-Qwen3.6-35B-A3B-abliterated-MTP-GGUF:Q4_K hf.co/mradermacher/Qwen3.5-9B-Kimi-k3-Distilled-GGUF:Q4_K_M}; do
      echo "baixando $m"; "$ROOT/.ollama/bin/ollama" pull "$m" || echo "falhou: $m"
    done ) > "$DATA/pull.log" 2>&1 &
fi

( cd "$ROOT" && BAIOS_DATA_DIR="$DATA/os" BAIOS_OLLAMA_URL=http://127.0.0.1:11434 PYTHONPATH="$ROOT" \
    exec python -m uvicorn --factory binary_ai_os.api:create_app --host 0.0.0.0 --port "${OS_PORT:-8800}" --no-access-log ) &
PIDS+=($!)

cd "$ROOT/services/abliterated_api"
ABLIT_DATA_DIR="$DATA/api" ABLIT_UPSTREAM_URL=http://127.0.0.1:11434/v1 \
  python -m uvicorn --factory app.main:create_app --host 0.0.0.0 --port "${PORT:-8080}" --no-access-log &
PIDS+=($!)
wait -n "${PIDS[@]}"
echo "um dos processos parou; encerrando para o Orbit reiniciar"
exit 1
