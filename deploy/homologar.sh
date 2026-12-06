#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
stage=${IAP_STAGING_DIR:-/opt/iap-web/staging}
site=${IAP_NGINX_SITE:-/etc/nginx/conf.d/iap-web-https.conf}
export PUBLIC_ORIGIN=${1:-${PUBLIC_ORIGIN:-}}
[[ $EUID == 0 && -r "$stage/.env" && -f "$site" ]] || { echo "Execute como root no host de homologação com o .env e o vhost do IAP Web."; exit 1; }
[[ "$PUBLIC_ORIGIN" =~ ^https://[a-zA-Z0-9.-]+(:[0-9]+)?$ ]] || { echo "Informe a origem HTTPS do IAP Web, sem caminho ou barra final."; exit 1; }
export INTEGRACAO_PORT=${INTEGRACAO_PORT:-7140}
[[ "$INTEGRACAO_PORT" =~ ^[0-9]{2,5}$ && "$INTEGRACAO_PORT" -le 65535 ]] || exit 1
exec 9>/run/lock/iap-integracao-homologacao.lock
flock -n 9 || { echo "Outra instalação está em andamento."; exit 1; }
api=$(docker compose --project-directory "$stage" --env-file "$stage/.env" -f "$stage/compose.yml" ps -q api)
[[ -n "$api" ]] || { echo "API IAP Web de homologação indisponível."; exit 1; }
if [[ -z "${IAP_NETWORK:-}" ]]; then
  mapfile -t nets < <(docker inspect -f '{{range $n, $_ := .NetworkSettings.Networks}}{{println $n}}{{end}}' "$api" | sed '/^$/d')
  if [[ ${#nets[@]} == 1 ]]; then IAP_NETWORK=${nets[0]}
  else
    for n in "${nets[@]}"; do
      if [[ $(docker network inspect -f '{{index .Labels "com.docker.compose.network"}}' "$n") == internal ]]; then
        [[ -z ${IAP_NETWORK:-} ]] || { echo "Informe IAP_NETWORK."; exit 1; }
        IAP_NETWORK=$n
      fi
    done
  fi
fi
export IAP_NETWORK=${IAP_NETWORK:?informe a rede Docker da API do IAP Web}
dc() { docker compose --env-file "$stage/.env" -p iap-integracao-homologacao -f compose.yml "$@"; }
export SABIN_TOKEN_PATH=${SABIN_TOKEN_PATH:-$stage/segredos-simulador-sabin/token}
if [[ ! -e "$SABIN_TOKEN_PATH" ]]; then
  if [[ ! -d "$(dirname "$SABIN_TOKEN_PATH")" ]]; then
    install -d -m 0700 "$(dirname "$SABIN_TOKEN_PATH")"
  fi
  (umask 077; openssl rand -hex 32 > "$SABIN_TOKEN_PATH")
  # O diretório pertence ao root. O arquivo montado como secret é legível pelo UID do container.
  chmod 0444 "$SABIN_TOKEN_PATH"
fi
[[ -s "$SABIN_TOKEN_PATH" ]] || { echo "Token do simulador Sabin vazio."; exit 1; }
dc config --quiet
nginx -t
dc build
dc run --rm -T --no-deps integracao python -m integracao.schema
dc up -d
sabin_ready=false
for _ in {1..20}; do
  if dc exec -T integracao python -c "from integracao.sabin import simulator_client, call
with simulator_client() as client: call(client, 'GET', '/api/v1/iap/pedidos-pendentes', params={'limite': 1})" >/dev/null 2>&1; then sabin_ready=true; break; fi
  sleep 1
done
[[ $sabin_ready == true ]] || { echo "O simulador Sabin não respondeu à consulta autenticada."; exit 1; }
sabin_url="http://$(dc port sabin-simulador 8080)"
curl --noproxy '*' -fsS --max-time 5 "$sabin_url/openapi.json" >/dev/null || {
  echo "O simulador Sabin não respondeu no endereço publicado: $sabin_url"; exit 1;
}
for _ in {1..25}; do
  if curl -fsS --max-time 3 "http://127.0.0.1:$INTEGRACAO_PORT/" >/dev/null 2>&1; then break; fi
  sleep 1
done
[[ $(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$INTEGRACAO_PORT/api/contexto") == 401 ]]
candidate=$(mktemp)
backup=$(mktemp)
trap 'rm -f "$candidate" "$backup"' EXIT
cp -p "$site" "$backup"
python3 - "$site" "$candidate" "$INTEGRACAO_PORT" <<'PY'
import re,sys
from pathlib import Path
site,candidate,port=sys.argv[1:]
s=Path(site).read_text()
start,end='    # BEGIN iap-integracao','    # END iap-integracao'
block=f"""{start}
    location = /integracao {{ return 301 /integracao/; }}
    location /integracao/ {{
        proxy_pass http://127.0.0.1:{port}/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        client_max_body_size 101m;
        proxy_read_timeout 180s;
    }}
{end}
"""
if s.count(start)==s.count(end)==1:
    a=s.index(start);b=s.index(end,a)+len(end);s=s[:a]+block.rstrip()+s[b:]
else:
    positions=list(re.finditer(r'(?m)^\s*location\s+/\s*\{',s))
    if start in s or end in s or re.search(r'location\s+(?:=\s+)?/integracao',s) or len(positions)!=1 or len(re.findall(r'(?m)^\s*server\s*\{',s))!=1:
        sys.exit("Vhost personalizado. Instale manualmente a rota /integracao/ descrita no README.")
    a=positions[0].start();s=s[:a]+'\n'+block+s[a:]
Path(candidate).write_text(s)
PY
if ! cmp -s "$candidate" "$site"; then
  cat "$candidate" > "$site"
  if ! nginx -t || ! systemctl reload nginx; then
    cp -p "$backup" "$site"; nginx -t && systemctl reload nginx; exit 1
  fi
fi
ca=${IAP_CA_FILE:-/etc/nginx/iap-web-tls/root-ca.crt}
tls=(); if [[ -r "$ca" ]]; then tls=(--cacert "$ca"); fi
verified=false
for _ in {1..10}; do
  if curl -fsS "${tls[@]}" --max-time 5 "$PUBLIC_ORIGIN/integracao/" | grep -Fq 'Entrada de material' &&
    [[ $(curl -sS "${tls[@]}" --max-time 5 -o /dev/null -w '%{http_code}' "$PUBLIC_ORIGIN/integracao/api/contexto") == 401 ]] &&
    curl -fsS "${tls[@]}" --max-time 5 "$PUBLIC_ORIGIN/api/auth/me" | python3 -c 'import json,sys; assert "authenticated" in json.load(sys.stdin)'; then verified=true; break; fi
  sleep 1
done
if [[ $verified != true ]]; then
  cp -p "$backup" "$site"; nginx -t && systemctl reload nginx
  echo "Falha ao validar as rotas HTTPS e o login do IAP."; exit 1
fi
echo "Homologação: $PUBLIC_ORIGIN/integracao/"
echo "Swagger do simulador Albert Sabin: $sabin_url/docs"
