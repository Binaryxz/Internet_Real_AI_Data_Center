# Binary AI OS completo numa imagem só: console e Polímata, API Abliterated e motor dos modelos, na porta 8080.
# Tudo que muda (contas, chaves, saldos, modelos baixados, motor compilado) fica em /appdata: monte um volume ali.
#   docker build -f deploy/docker/Dockerfile -t binaryplat .
ARG BASE=python:3.12-slim
FROM ${BASE}
# git, gcc e make: o motor dos modelos é compilado para o processador da máquina no primeiro início (fica no volume)
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl gcc git libc6-dev libgomp1 make procps tini util-linux \
  && rm -rf /var/lib/apt/lists/* && useradd -m app
LABEL org.opencontainers.image.source=https://github.com/Binaryxz/Internet_Real_AI_Data_Center
WORKDIR /srv
COPY services/abliterated_api/requirements.txt services/abliterated_api/requirements.txt
RUN pip install --no-cache-dir -r services/abliterated_api/requirements.txt
COPY pyproject.toml README.md ./
COPY binary_ai_os binary_ai_os
RUN pip install --no-cache-dir . zstandard
COPY blueprints blueprints
RUN for f in blueprints/*/template/requirements.txt; do pip install --no-cache-dir -r "$f" || exit 1; done \
  && pip install --no-cache-dir -r services/abliterated_api/requirements.txt && pip check
COPY . .
ENV PYTHONPATH=/srv BX_DATA=/appdata PORT=8080 PYTHONUNBUFFERED=1 BX_ESPERA_COPIA=0
VOLUME /appdata
EXPOSE 8080
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=10s --start-period=90s --retries=5 \
  CMD curl -fsS http://127.0.0.1:${PORT}/health >/dev/null && { [ "$BX_PAPEL" = motor ] || curl -fsS http://127.0.0.1:${PORT}/os/health >/dev/null; }
ENTRYPOINT ["tini", "-g", "--", "/srv/deploy/docker/entrypoint.sh"]
