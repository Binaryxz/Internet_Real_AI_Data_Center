#!/usr/bin/env bash
# Prova da imagem: os dados sobrevivem a reinício, queda e troca do contêiner, e um modelo em outro contêiner responde.
# O modelo é de mentira (o teste não baixa nada). Uso: bash deploy/docker/testa.sh <imagem>
set -euo pipefail
IMG=$1; N="bxt-$$"; T=$(mktemp -d); P="${PORTA_TESTE:-18080}"; B="http://127.0.0.1:$P"; ADM=chave-admin-teste; TOK=token-de-teste
sha() { printf %s "$1" | sha256sum | cut -d' ' -f1; }
c() { curl -sS --noproxy '*' -m 20 "$@"; }
limpa() { r=$?; [ $r = 0 ] || { docker logs "$N-site" 2>&1 | tail -20; docker logs "$N-modelo" 2>&1 | tail -20; } || true
  docker rm -f "$N-site" "$N-modelo" >/dev/null 2>&1; docker volume rm "$N-dados" "$N-modelo" >/dev/null 2>&1; docker network rm "$N" >/dev/null 2>&1; rm -rf "$T"; exit $r; }
trap limpa EXIT
espera() { for _ in $(seq 60); do c -f "$@" >/dev/null 2>&1 && return 0; sleep 1; done; echo "não respondeu: $*"; return 1; }
igual() { [ "$2" = "$3" ] && echo "ok: $1" || { echo "FALHOU: $1 (esperava $3, veio $2)"; exit 1; }; }

printf GGUF-de-mentira > "$T/m.gguf"
cat > "$T/models.json" <<J
{"colibri": {"repo": "nope", "commit": "nope"}, "models": [{"id": "m1", "aliases": ["hf.co/huihui-ai/Huihui-Qwen3.6-35B-A3B-abliterated-MTP-GGUF:Q4_K"],
 "repo": "x/y", "revision": "r", "file": "m.gguf", "sha256": "$(sha256sum "$T/m.gguf" | cut -d' ' -f1)", "size": $(stat -c %s "$T/m.gguf"), "ram_gb": 1}]}
J
cat > "$T/coli" <<'J'
#!/usr/bin/env python3
import json, sys, pathlib, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
a = sys.argv[1:]
if a[0] == "import":
    o = pathlib.Path(a[a.index("--out") + 1]); o.mkdir(parents=True, exist_ok=True); (o / "config.json").write_text("{}"); sys.exit()
class H(BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def manda(self, b, t="application/json"):
        self.send_response(200); self.send_header("content-type", t); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.manda(b'{"data": []}')
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["content-length"]))); u = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
        if b.get("stream"):
            e = [{"choices": [{"index": 0, "delta": {"content": x}, "finish_reason": None}]} for x in ("oi ", "remoto")] + [{"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": u}]
            return self.manda("".join(f"data: {json.dumps(x)}\n\n" for x in e).encode() + b"data: [DONE]\n\n", "text/event-stream")
        self.manda(json.dumps({"choices": [{"index": 0, "message": {"role": "assistant", "content": "oi remoto"}, "finish_reason": "stop"}], "usage": u}).encode())
ThreadingHTTPServer(("127.0.0.1", int(a[a.index("--port") + 1])), H).serve_forever()
J
chmod 755 "$T" "$T/coli"; chmod 644 "$T/models.json" "$T/m.gguf"
docker network create "$N" >/dev/null
docker run --rm -v "$N-modelo:/appdata" -v "$T:/t:ro" --entrypoint bash "$IMG" -c 'mkdir -p /appdata/colibri/src/c /appdata/gguf && cp /t/coli /appdata/colibri/src/c/coli && touch /appdata/colibri/src/c/qwen36 && cp /t/m.gguf /appdata/gguf/'
docker run -d --name "$N-modelo" --network "$N" --network-alias modelo -v "$N-modelo:/appdata" -v "$T/models.json:/srv/deploy/orbit/models.json:ro" \
  -e BX_PAPEL=motor -e BX_MODELOS=m1 -e BX_MOTOR_TOKEN_SHA256="$(sha $TOK)" "$IMG" >/dev/null
site() { docker run -d --name "$N-site" --network "$N" -p "127.0.0.1:$P:8080" -v "$N-dados:/appdata" -v "$T/models.json:/srv/deploy/orbit/models.json:ro" \
  -e ABLIT_ADMIN_KEY_SHA256="$(sha $ADM)" -e BX_SEM_OLLAMA=1 "$IMG" >/dev/null; espera "$B/health"; espera "$B/os/health"; }
site
K=$(c -X POST "$B/admin/keys" -H "x-admin-key: $ADM" -H 'content-type: application/json' -d '{"name":"persistente","credits_usd":7}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["key"])')
ok() { igual "$1" "$(c -o /dev/null -w '%{http_code}' "$B/v1/balance" -H "x-api-key: $K")" 200; }
ok "chave nova funciona"
c -X PUT "$B/admin/motores" -H "x-admin-key: $ADM" -H 'content-type: application/json' -d "{\"motores\":{\"m1\":{\"url\":\"http://modelo:8080\",\"token\":\"$TOK\"}}}" >/dev/null
chat() { c "$B/v1/chat/completions" -H "x-api-key: $K" -H 'content-type: application/json' -d "{\"model\":\"qwen3.6-binary-35b-a3b\",\"max_tokens\":9,\"stream\":$1,\"messages\":[{\"role\":\"user\",\"content\":\"oi\"}]}"; }
responde() { for _ in $(seq 30); do chat false | grep -q "oi remoto" && break; sleep 1; done; igual "$1" "$(chat false | grep -c 'oi remoto')" 1; igual "$1 (stream)" "$(chat true | grep -c 'remoto\|DONE')" 2; }
responde "modelo em outro contêiner responde"
docker restart -t 20 "$N-site" >/dev/null; espera "$B/health"; ok "chave sobrevive a reinício"
docker exec "$N-site" pkill -9 -f uvicorn; sleep 2; espera "$B/health"; ok "site volta sozinho depois de uma queda"
t=$(date +%s); docker stop -t 20 "$N-site" >/dev/null; igual "para limpo" "$(docker inspect -f '{{.State.ExitCode}}' "$N-site")" 0; echo "parou em $(($(date +%s)-t)) s"
docker rm "$N-site" >/dev/null; site; ok "chave sobrevive à troca do contêiner"; responde "modelo continua ligado depois da troca"
igual "site roda sem root" "$(docker exec "$N-site" ps -eo user,args | grep '[u]vicorn' | awk '{print $1}')" app
