#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export AMBIENTE_PRODUCAO=$(realpath -e "${1:?Informe o caminho absoluto do .env de produção}")
[[ -r "$AMBIENTE_PRODUCAO" ]] || exit 1
dc=(docker compose -f compose.producao.yml)
"${dc[@]}" build
"${dc[@]}" run --rm --no-deps integracao python -m integracao.instalar_producao "${@:2}"
"${dc[@]}" up -d
for _ in {1..40}; do
  if curl -fsS http://127.0.0.1:7142/api/acesso/me | grep -q '"authenticated":false'; then echo 'Portal pronto no loopback 7142. Use o vhost HTTPS dedicado.'; exit 0; fi
  sleep 1
done
echo 'O portal não respondeu. Confira docker compose logs.' >&2
exit 1
