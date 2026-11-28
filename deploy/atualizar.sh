#!/usr/bin/env bash
# Publica no servidor o que está na branch production. É o único comando que a
# chave de deploy do GitHub Actions consegue rodar.
set -euo pipefail

cd /opt/busaoai/app
git fetch --quiet origin production
git reset --hard --quiet origin/production
/opt/busaoai/venv/bin/pip install --quiet --disable-pip-version-check -r requirements.txt
echo "GIT_COMMIT=$(git rev-parse --short=12 HEAD)" > /opt/busaoai/commit.env
systemctl restart busaoai

for _ in $(seq 1 40); do
    if curl -fsS -m 3 http://127.0.0.1:8100/v1/saude > /dev/null 2>&1; then
        echo "no ar: $(git log -1 --format='%h %s')"
        exit 0
    fi
    sleep 1
done
echo "o serviço não respondeu depois do deploy" >&2
journalctl -u busaoai -n 40 --no-pager >&2
exit 1
