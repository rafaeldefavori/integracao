#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
container=$(docker ps -q --filter label=com.docker.compose.project=iap-integracao-homologacao \
    --filter label=com.docker.compose.service=integracao --filter label=com.docker.compose.oneoff=False)
if [[ -z "$container" || "$container" == *$'\n'* ]]; then
    echo 'O teste precisa de um único contêiner web integracao em execução na homologação.' >&2
    exit 1
fi
docker exec -i "$container" python - < integracao/mysql_unimed.py
