#!/usr/bin/env bash
# Orbit (Flux): instala as duas plataformas e o Ollama de CPU, sem root.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
python -m pip install --no-cache-dir -r services/abliterated_api/requirements.txt
python -m pip install --no-cache-dir . zstandard
python deploy/orbit/get_ollama.py "$ROOT/.ollama"
echo "instalação concluída"
