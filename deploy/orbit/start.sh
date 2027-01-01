#!/usr/bin/env bash
# Orbit (Flux): numa porta só, o Binary AI OS (/) e o módulo Abliterated (/abliterated).
# Modelos: o motor (deploy/orbit/motor.py) fica em 127.0.0.1:11434 e serve os modelos próprios pelo colibri;
# o Ollama roda atrás dele (127.0.0.1:11435) como reserva e como baixador. Tudo fica no volume persistente.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DATA="${BX_DATA:-/appdata}"
mkdir -p "$DATA" 2>/dev/null && touch "$DATA/.w" 2>/dev/null || DATA="$ROOT/.data"
mkdir -p "$DATA/ollama" "$DATA/os" "$DATA/api"
echo "dados em $DATA"

# Uma nova versão do código reinicia este script: encerra o motor, os modelos e o Ollama da versão anterior.
# O motor morre primeiro e na hora (-9): com TERM ele espera os pedidos abertos e o vigia dele religa os modelos que
# acabamos de desligar; sobravam cópias órfãs de 20 GB sufocando a memória. Nada se perde: o estado dele está no disco.
encerra_modelos() {
  pkill -9 -f "deploy/orbit/motor.py" 2>/dev/null
  pkill -f "ollama serve" 2>/dev/null
  for _ in 1 2 3 4 5; do
    pkill -9 -f "coli serve" 2>/dev/null; pkill -9 -x qwen36 2>/dev/null; pkill -9 -f "app/llama-server --model" 2>/dev/null
    sleep 0.3
    pgrep -f "coli serve" >/dev/null || pgrep -x qwen36 >/dev/null || pgrep -f "app/llama-server --model" >/dev/null || return 0
  done
  echo "aviso: ainda há modelo da versão anterior rodando"
}
encerra_modelos
# sem logs: tira dos logs antigos as linhas por pedido (colibri e Ollama) que ficaram de antes
for f in "$DATA"/colibri-*.log "$DATA/ollama.log"; do
  [ -f "$f" ] && grep -av -E '^\[api\] [^ ]+ - "|\] turn [0-9]+:|^\[GIN\]' "$f" > "$f.tmp"; [ -f "$f.tmp" ] && mv -f "$f.tmp" "$f"
done
sleep 1

cd "$ROOT"

# Bytecode fresco: o app roda de um checkout no volume e o `git pull` deixa os __pycache__
# antigos lá. Em alguns boots o Python servia .pyc velho de um módulo (ex.: api.py sem a trava
# nova) enquanto outro módulo vinha novo — endpoint ficava inconsistente. Apagar e não gravar
# bytecode garante que o código em disco é o que roda.
find "$ROOT" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
export PYTHONDONTWRITEBYTECODE=1

# Máquina dedicada a um modelo (BX_PAPEL=motor + BX_MODELOS=<id>): só o motor e a porta dele, sem site nem contas.
if [ "${BX_PAPEL:-tudo}" = motor ]; then
  python -m uvicorn --factory no_modelo:create_app --app-dir "$ROOT/deploy/orbit" --host 0.0.0.0 --port "${PORT:-8080}" --no-access-log &
  PIDS=($!)
  trap 'kill "${PIDS[@]}" 2>/dev/null; encerra_modelos' EXIT INT TERM
  BX_DATA_DIR="$DATA" BX_SEM_OLLAMA=1 python "$ROOT/deploy/orbit/motor.py" 2>&1 | tee -a "$DATA/models.log" &
  wait "${PIDS[0]}"
  echo "a porta do modelo parou; encerrando para subir de novo"
  exit 1
fi

# Volume novo (a Flux mudou o app de nó) ou cópia de segurança recebida: resolve antes de o site abrir os bancos.
python "$ROOT/deploy/orbit/backup.py" preparar "$DATA" || echo "não consegui preparar a cópia de segurança; seguindo"

# Chaves estáticas do console (só hash sha256; a chave em claro nunca entra no git).
# As chaves de operador criadas em runtime ficam no console_keys.json do volume e se perdem
# quando o app é reagendado para outro nó (volume novo). Garantir aqui a chave do dono faz ela
# sobreviver a qualquer reinício e vale sem precisar re-registrar o app na Flux (que só pega o
# environmentParameters do flux-plataforma.json no registro). operador=admin; dono-polimata=operator.
OS_STATIC_KEYS="operador:admin:sha256:10d06c784e260ed23ac97d69de9899a512c76d75b7be0bd7a338769d60d55a3b,dono-polimata:operator:sha256:1d1e3e17d8bfd0799463f77a57f289ea2a95780785a28743436581cab85b38af"
for pair in ${OS_STATIC_KEYS//,/ }; do
  case ",${BAIOS_API_KEYS:-}," in
    *",$pair,"*) : ;;
    *) BAIOS_API_KEYS="${BAIOS_API_KEYS:+$BAIOS_API_KEYS,}$pair" ;;
  esac
done
export BAIOS_API_KEYS

# Chave fixa do dono na API do Abliterated (só o hash): volta sozinha, com US$ 100 de crédito, se o volume vier vazio.
export ABLIT_STATIC_KEYS="${ABLIT_STATIC_KEYS:-dono-api:100:sha256:c30b142a13b7a904ea8a34263e263c11c631e457e287c7e5ac5ea2a135a53b9b}"

BAIOS_DATA_DIR="$DATA/os" BAIOS_WORKSPACE_VENV=1 BAIOS_SANDBOX_MEM_MB="${BAIOS_SANDBOX_MEM_MB:-16384}" BAIOS_OLLAMA_URL=http://127.0.0.1:11434 BAIOS_FORJA="${BAIOS_FORJA:-cpu}" BX_MODELS_LOG="$DATA/models.log" BX_OLLAMA_LOG="$DATA/ollama.log" \
ABLIT_DATA_DIR="$DATA/api" ABLIT_FORJA_REGISTRY="$DATA/os/forja/registry.json" ABLIT_UPSTREAM_URL=http://127.0.0.1:11434/v1 \
  python -m uvicorn --factory combined:create_app --app-dir "$ROOT/deploy/orbit" \
    --host 0.0.0.0 --port "${PORT:-8080}" --no-access-log &
PIDS=($!)
trap 'kill "${PIDS[@]}" 2>/dev/null; encerra_modelos' EXIT INT TERM
export OLLAMA_HOST=127.0.0.1:11435 OLLAMA_MODELS="$DATA/ollama" OLLAMA_KEEP_ALIVE=-1 \
       OLLAMA_MAX_LOADED_MODELS="${OLLAMA_MAX_LOADED_MODELS:-1}" OLLAMA_NUM_PARALLEL="${OLLAMA_NUM_PARALLEL:-2}"
OLLAMA_DIR="$DATA/ollama-bin"
(
  python "$ROOT/deploy/orbit/get_ollama.py" "$OLLAMA_DIR" || echo "falhou o download do Ollama; o motor baixa direto do Hugging Face"
  # sem logs: a linha por pedido do Ollama ([GIN] … POST …) não vai para o disco
  [ -x "$OLLAMA_DIR/bin/ollama" ] && { "$OLLAMA_DIR/bin/ollama" serve 2>&1 | grep --line-buffered -v '^\[GIN\]' > "$DATA/ollama.log"; } &
  for _ in $(seq 1 60); do python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:11435/api/version',timeout=2)" 2>/dev/null && break; sleep 1; done
  # Modelos extras só pelo Ollama (os próprios estão em models.json e são do motor). BX_SKIP_PULL=1 desliga.
  if [ "${BX_SKIP_PULL:-0}" != "1" ]; then
    for m in $( (grep -v '^\s*#' "$ROOT/deploy/orbit/models.txt" 2>/dev/null; tr ' ' '\n' <<<"${BX_OLLAMA_EXTRA:-}") | sed '/^\s*$/d' | awk '!s[$0]++'); do
      echo "$(date -u +%FT%TZ) Ollama: baixando $m"
      "$OLLAMA_DIR/bin/ollama" pull "$m" 2>&1 | tr '\r' '\n' | grep -v -E '^\s*$|pulling [0-9a-f]{12}:' || true
    done
  fi
  wait
) > "$DATA/ollama-pull.log" 2>&1 &
BX_DATA_DIR="$DATA" BX_OLLAMA_UPSTREAM=http://127.0.0.1:11435 python "$ROOT/deploy/orbit/motor.py" >> "$DATA/models.log" 2>&1 &
wait "${PIDS[0]}"
echo "o servidor web parou; encerrando para o Orbit reiniciar"
exit 1
