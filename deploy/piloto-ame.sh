#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
https_id=$(docker ps -q --filter label=com.docker.compose.project=iap-ame-consulta --filter label=com.docker.compose.service=https)
if [[ -n $(ss -H -ltn 'sport = :7444') && -z "$https_id" ]]; then
    echo 'A porta 7444 está ocupada. Confira o serviço antes de instalar o piloto.' >&2
    exit 1
fi
for cert in /etc/iap-cassetes/tls.crt /etc/iap-cassetes/tls.key; do
    [[ -s "$cert" ]] || { echo "Confira o certificado do Cassetes em $cert." >&2; exit 1; }
done
container=$(docker ps -q --filter label=com.docker.compose.project=iap-cassetes-producao --filter label=com.docker.compose.service=cassetes)
[[ -n "$container" && "$container" != *$'\n'* ]] || { echo 'Serviço Cassetes de produção não identificado.' >&2; exit 1; }
# Somente a conexão SQL é repassada ao serviço de consulta. Preserve o segredo fora do terminal e dos arquivos.
PILOTO_AME_ODBC=$(docker exec "$container" python -c 'from db import connection_string; print(connection_string(), end="")')
export PILOTO_AME_ODBC
dc=(docker compose -p iap-ame-consulta -f compose.piloto-ame.yml)
"${dc[@]}" build consulta
"${dc[@]}" run --rm --no-deps -T consulta python -m integracao.piloto_ame
"${dc[@]}" up -d --force-recreate
tls=()
if [[ -r /etc/iap-cassetes/ca.crt ]]; then tls+=(--cacert /etc/iap-cassetes/ca.crt); fi
url=https://192.168.0.66:7444/integracao/
for _ in {1..15}; do
    if curl --noproxy '*' "${tls[@]}" -fsS --max-time 4 "$url" | grep -Fq 'Consulta de pedidos AME' &&
       [[ $(curl --noproxy '*' "${tls[@]}" -sS --max-time 4 -o /dev/null -w '%{http_code}' "${url}pedidos?origem=1") == 401 ]]; then
        echo "Piloto pronto: $url"
        exit 0
    fi
    sleep 1
done
echo 'Confira o HTTPS do piloto e a porta 7444. A verificação de acesso falhou.' >&2
exit 1
