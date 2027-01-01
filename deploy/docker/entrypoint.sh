#!/bin/bash
# Acerta o dono do volume, larga o root e mantém o site no ar: se ele cair (ou restaurar uma cópia), sobe de novo.
set -u
DATA="${BX_DATA:-/appdata}"
if [ "$(id -u)" = 0 ]; then
  mkdir -p "$DATA"
  # só na primeira vez (ou se o volume veio de outro lugar): são dezenas de GB de modelos
  [ "$(stat -c %U "$DATA")" = app ] && [ -z "$(find "$DATA" -maxdepth 2 ! -user app -print -quit)" ] || chown -R app:app "$DATA"
  exec setpriv --reuid=app --regid=app --init-groups env HOME=/home/app "$0" "$@"
fi
# O start.sh guardaria os dados dentro do contêiner e eles sumiriam na próxima atualização: melhor nem subir.
touch "$DATA/.w" 2>/dev/null || { echo "ERRO: não consigo escrever em $DATA. Monte um volume ali."; exit 1; }
mountpoint -q "$DATA" || echo "AVISO: $DATA não é um volume; os dados somem se o contêiner for apagado."
fim=0
trap 'fim=1; kill "$filho" 2>/dev/null' TERM INT
while [ "$fim" = 0 ]; do
  bash /srv/deploy/orbit/start.sh & filho=$!
  wait "$filho"; [ "$fim" = 1 ] && break
  echo "o site parou; subindo de novo em 3 s"; sleep 3
done
wait "$filho" 2>/dev/null
exit 0
