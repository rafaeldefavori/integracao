#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
modo=${1:---consulta}
case "$modo" in --consulta|--verificar|--ativar) ;; *) echo 'Use --verificar, --ativar ou --consulta.'; exit 2;; esac
exec 9>/run/lock/iap-ame-deploy.lock
flock -n 9 || { echo 'Outra instalação AME está em andamento.' >&2; exit 1; }
if [[ $# == 0 && -n $(docker ps -q --filter label=com.docker.compose.project=iap-ame-consulta --filter label=iap.integracao.modo=operacao) ]]; then
    echo 'A central já está operacional. Use --ativar para atualizar ou --consulta para voltar ao piloto.'; exit 2
fi
https_id=$(docker ps -q --filter label=com.docker.compose.project=iap-ame-consulta --filter label=com.docker.compose.service=https)
if [[ -n $(ss -H -ltn 'sport = :7444') && -z "$https_id" ]]; then
    echo 'A porta 7444 está ocupada. Confira o serviço antes de instalar o piloto.' >&2
    exit 1
fi
for cert in /etc/iap-cassetes/tls.crt /etc/iap-cassetes/tls.key; do
    [[ -s "$cert" ]] || { echo "Confira o certificado do Cassetes em $cert." >&2; exit 1; }
done
odbc=/etc/iap-integracao/ame.odbc
if [[ -e "$odbc" ]]; then
    [[ -s "$odbc" && $(stat -c '%u:%a' "$odbc") == 0:600 ]] || { echo "Confira proprietário root e modo 600 em $odbc."; exit 1; }
    PILOTO_AME_ODBC=$(<"$odbc")
else
    container=$(docker ps -q --filter label=com.docker.compose.project=iap-cassetes-producao --filter label=com.docker.compose.service=cassetes)
    [[ -n "$container" && "$container" != *$'\n'* ]] || { echo "Configure a conexão SQL da Central em $odbc."; exit 1; }
    PILOTO_AME_ODBC=$(docker exec "$container" python -c 'from db import connection_string; print(connection_string(), end="")')
fi
export PILOTO_AME_ODBC
dc=(docker compose -p iap-ame-consulta -f compose.piloto-ame.yml)
base=("${dc[@]}")
if [[ $modo != --consulta ]]; then dc+=(-f compose.ame-operacao.yml); fi
"${dc[@]}" build consulta
case "$modo" in
  --verificar) "${dc[@]}" run --rm --no-deps -T consulta python -m integracao.instalar_ame verificar; exit 0 ;;
  --ativar) "${dc[@]}" run --rm --no-deps -T consulta python -m integracao.instalar_ame ativar ;;
  --consulta) "${dc[@]}" run --rm --no-deps -T consulta python -m integracao.piloto_ame ;;
esac

parar_importador() {
    local id
    id=$(docker ps -q --filter label=com.docker.compose.project=iap-ame-consulta --filter label=com.docker.compose.service=importador)
    if [[ -n "$id" ]]; then docker stop "$id"; fi
}
if [[ $modo == --consulta ]]; then parar_importador; fi
tls=()
if [[ -r /etc/iap-cassetes/ca.crt ]]; then tls+=(--cacert /etc/iap-cassetes/ca.crt); fi
url=https://192.168.0.66:7444/integracao/
testar() {
    local titulo='Acesso às integrações' rota='pedidos?origem=1'
    if [[ $modo == --ativar ]]; then titulo='data-perfil="ame-producao"'; rota='api/contexto'; fi
    for _ in {1..20}; do
        if curl --noproxy '*' "${tls[@]}" -fs --max-time 4 "$url" | grep -F "$titulo" >/dev/null &&
           [[ $(curl --noproxy '*' "${tls[@]}" -s --max-time 4 -o /dev/null -w '%{http_code}' "${url}${rota}") == 401 ]]; then return 0; fi
        sleep 1
    done
    return 1
}
if "${dc[@]}" up -d --force-recreate consulta https && testar; then
    if [[ $modo == --ativar ]]; then
        "${dc[@]}" up -d --no-deps importador
        echo "Central AME operacional: $url"
    else
        echo "Piloto pronto: $url"
    fi
    exit 0
fi
if [[ $modo == --ativar ]]; then
    parar_importador
    "${base[@]}" up -d --force-recreate consulta https
    modo=--consulta
    if testar; then echo 'O serviço voltou ao modo de consulta.' >&2; fi
fi
echo 'Confira o HTTPS do piloto e a porta 7444. A verificação de acesso falhou.' >&2
exit 1
