#!/usr/bin/env bash
# Orbit (Flux): instala as duas plataformas. Rápido de propósito: o Orbit dá 2 minutos para a porta responder.
# O Ollama é baixado pelo start.sh em segundo plano, com o site já no ar.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
python -m pip install --no-cache-dir -r services/abliterated_api/requirements.txt
python -m pip install --no-cache-dir . zstandard
echo "instalação concluída"
