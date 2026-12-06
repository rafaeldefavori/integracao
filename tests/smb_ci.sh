#!/usr/bin/env bash
# Executado exclusivamente na CI, em uma rede local descartável.
set -euo pipefail
docker run -d --name smb-ci -p 127.0.0.1:445:445 -e PW="$1" debian:bookworm-slim sh -ec '
export DEBIAN_FRONTEND=noninteractive
apt-get -qq update && apt-get -qq install --no-install-recommends -y samba >/dev/null
useradd -M fixture
mkdir -p /srv/documentos /run/samba
chown fixture /srv/documentos
printf "[global]\nserver role = standalone server\nserver min protocol = SMB2\n[DOCUMENTOS]\npath = /srv/documentos\nread only = no\nvalid users = fixture\n" > /etc/samba/smb.conf
printf "%s\n%s\n" "$PW" "$PW" | smbpasswd -s -a fixture >/dev/null
exec smbd --foreground --no-process-group'
