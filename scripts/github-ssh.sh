#!/usr/bin/env bash
set -euo pipefail

scripts_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
: "${CREDENTIALS_DIRECTORY:?Systemd debe proporcionar la credencial}"
exec ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -o IdentityAgent=none \
    -o PreferredAuthentications=publickey -o ConnectTimeout=15 \
    -o StrictHostKeyChecking=yes -o UpdateHostKeys=no \
    -o GlobalKnownHostsFile=/dev/null \
    -o "UserKnownHostsFile=$scripts_dir/../deploy/ssh/github_known_hosts" \
    -i "$CREDENTIALS_DIRECTORY/github-deploy-key" "$@"
