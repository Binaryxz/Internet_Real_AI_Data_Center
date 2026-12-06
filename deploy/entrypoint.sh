#!/bin/sh
# Acerta o dono do volume de dados (o Flux monta como root) e roda o serviço sem privilégio.
set -e
DATA="${BAIOS_DATA_DIR:-${ABLIT_DATA_DIR:-/appdata}}"
mkdir -p "$DATA"
chown -R app:app "$DATA"
exec setpriv --reuid=app --regid=app --init-groups "$@"
