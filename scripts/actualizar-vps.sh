#!/usr/bin/env bash
set -euo pipefail
umask 077

scripts_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
case "${1:-}" in
    0623) export ATOM_SLOT='23 6 * * *' ;;
    0800) export ATOM_SLOT='0 8 * * *' ;;
    manual) export ATOM_SLOT='' ;;
    *) printf 'Uso: %s {0623|0800|manual} [--replay ATOM_Y_ZIP REPOSITORIO_BARE]\n' "$0" >&2; exit 64 ;;
esac

repository=https://github.com/amarconavarro/licitaciones-tc-canarias-data.git
unset LICITACIONES_REPLAY
if [[ $# == 4 && $2 == --replay ]]; then
    export LICITACIONES_REPLAY
    LICITACIONES_REPLAY=$(realpath -e -- "$3")
    repository=$(realpath -e -- "$4")
    test -d "$LICITACIONES_REPLAY"
    test "$(git -C "$repository" rev-parse --is-bare-repository)" = true
elif [[ $# == 1 ]]; then
    if [[ ! -s ${CREDENTIALS_DIRECTORY:-/etc/licitaciones-tc}/github-token ]]; then
        printf 'Falta la credencial de publicación de GitHub.\n' >&2
        exit 78
    fi
else
    exit 64
fi

: "${STATE_DIRECTORY:?Indica un directorio de estado escribible}"
export GIT_TERMINAL_PROMPT=0 LC_ALL=C.UTF-8
exec 9>"$STATE_DIRECTORY/publicacion.lock"
if ! flock -w 3300 9; then
    printf 'Otra ejecución mantiene el bloqueo.\n' >&2
    exit 75
fi

job=$(mktemp -d "$STATE_DIRECTORY/ejecucion.XXXXXXXX")
trap 'rm -rf -- "$job"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
export TMPDIR="$job"
git clone --quiet --depth 1 --no-tags --branch main -- "$repository" "$job/repo"
cd "$job/repo"

status=0
python3 "$scripts_dir/actualizar_jae.py" || status=$?
if [[ $status != 0 && $status != 2 ]]; then
    printf 'El procesador terminó antes de completar la validación.\n' >&2
    exit "$status"
fi

git add -- data/jae.json data/jae-sync.json
if git diff --cached --quiet; then
    printf 'Sin cambios de datos ni de puntos de lectura.\n'
    exit "$status"
fi
git -c user.name='Licitaciones TC Canarias (VPS)' \
    -c user.email='licitaciones-tc-vps@users.noreply.github.com' \
    commit --quiet -m 'Actualizar licitaciones TC desde el VPS'

# Un push normal rechaza cualquier avance concurrente de main.
if [[ -n ${LICITACIONES_REPLAY:-} ]]; then
    git push origin HEAD:refs/heads/main
else
    GIT_ASKPASS="$scripts_dir/github-askpass.sh" \
        git -c credential.helper= push origin HEAD:refs/heads/main
fi
printf 'Publicado commit %s; resultado de las fuentes: %d.\n' "$(git rev-parse --short HEAD)" "$status"
exit "$status"
