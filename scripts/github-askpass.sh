#!/usr/bin/env bash
set -eu

case "${1:-}" in
    "Username for 'https://github.com':"*) printf '%s\n' x-access-token ;;
    "Password for 'https://x-access-token@github.com':"*)
        cat -- "${CREDENTIALS_DIRECTORY:-/etc/licitaciones-tc}/github-token"
        ;;
    *) exit 1 ;;
esac
