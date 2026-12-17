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

repository=git@github.com:amarconavarro/licitaciones-tc-canarias-data.git
unset LICITACIONES_REPLAY
if [[ $# == 4 && $2 == --replay ]]; then
    export LICITACIONES_REPLAY
    LICITACIONES_REPLAY=$(realpath -e -- "$3")
    repository=$(realpath -m -- "$4")
    test -d "$LICITACIONES_REPLAY"
    if [[ -e $repository ]]; then
        test "$(git -C "$repository" rev-parse --is-bare-repository)" = true
    fi
elif [[ $# == 1 ]]; then
    if [[ -z ${CREDENTIALS_DIRECTORY:-} || ! -s $CREDENTIALS_DIRECTORY/github-deploy-key ]]; then
        printf 'Falta la credencial de publicación de GitHub.\n' >&2
        exit 78
    fi
    unset GIT_SSH_COMMAND
    export GIT_SSH="$scripts_dir/github-ssh.sh" GIT_SSH_VARIANT=ssh
else
    exit 64
fi

: "${STATE_DIRECTORY:?Indica un directorio de estado escribible}"
export GIT_TERMINAL_PROMPT=0 LC_ALL=C.UTF-8
exec 9>"$STATE_DIRECTORY/publicacion.lock"
if ! flock -w 1800 9; then
    printf 'Otra ejecución mantiene el bloqueo.\n' >&2
    exit 75
fi

checkout="$STATE_DIRECTORY/repo"
job=$(mktemp -d "$STATE_DIRECTORY/ejecucion.XXXXXXXX")
public_candidate=
cleanup() {
    rm -rf -- "$job"
    if [[ -n $public_candidate ]]; then
        rm -f -- "$public_candidate"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
export TMPDIR="$job"
files=(data/jae.json data/jae-sync.json)
conflict=false

if [[ ! -d $checkout/.git ]]; then
    timeout 90s git clone --quiet --no-tags --branch main -- "$repository" "$job/bootstrap"
    mv -T -- "$job/bootstrap" "$checkout"
fi
cd "$checkout"
test "$(git remote get-url origin)" = "$repository"
git config user.name 'Licitaciones TC Canarias (VPS)'
git config user.email 'licitaciones-tc-vps@users.noreply.github.com'
if [[ -d .git/rebase-merge || -d .git/rebase-apply ]]; then
    git rebase --abort
fi
git restore --source=HEAD --staged --worktree -- "${files[@]}"

if timeout 45s git fetch --quiet --no-tags origin main; then
    if git merge-base --is-ancestor HEAD origin/main; then
        git merge --ff-only --quiet origin/main
    elif ! git merge-base --is-ancestor origin/main HEAD; then
        common=$(git merge-base HEAD origin/main)
        if git diff --quiet "$common" origin/main -- "${files[@]}"; then
            if ! git rebase --quiet origin/main; then
                git rebase --abort
                conflict=true
            fi
        else
            conflict=true
        fi
    fi
else
    printf 'GitHub no disponible. Se continúa con el estado local.\n' >&2
fi

# El procesador puede fallar después de escribir un fichero. Solo se adopta el
# par completo si devuelve un resultado previsto.
mkdir -- "$job/data"
for file in "${files[@]}"; do
    git show "HEAD:$file" > "$job/$file"
done
status=0
(cd "$job" && python3 "$scripts_dir/actualizar_jae.py") || status=$?
if [[ $status != 0 && $status != 2 ]]; then
    printf 'El procesador terminó antes de completar la validación.\n' >&2
    exit "$status"
fi
for file in "${files[@]}"; do
    cp -- "$job/$file" "$file"
done
git add -- "${files[@]}"
if ! git diff --cached --quiet; then
    git commit --quiet -m 'Actualizar licitaciones TC desde el VPS'
fi

# El progreso se retira solo después de confirmar el par en el Git local.
for index in 0 1; do
    if [[ -f "$job/completa-$index" ]]; then
        rm -rf -- "$STATE_DIRECTORY/progreso/$index"
    fi
done

if [[ -n ${LICITACIONES_PUBLIC_DIR:-} ]]; then
    for file in "${files[@]}"; do
        published="$LICITACIONES_PUBLIC_DIR/${file##*/}"
        if ! cmp -s -- "$file" "$published"; then
            public_candidate=$(mktemp "$LICITACIONES_PUBLIC_DIR/.jae.XXXXXXXX")
            install -m 0644 -- "$file" "$public_candidate"
            mv -Tf -- "$public_candidate" "$published"
            public_candidate=
        fi
    done
    printf 'Entrega local preparada.\n'
fi

if [[ $conflict == true ]]; then
    printf 'main cambió los datos en paralelo. Se conservan las novedades locales y se requiere reconciliar ambos historiales.\n' >&2
    exit 75
fi
if ! timeout 45s git push origin HEAD:refs/heads/main; then
    printf 'Publicación en GitHub pendiente; se reintentará en el siguiente turno.\n' >&2
    exit 75
fi
printf 'GitHub sincronizado en %s; resultado de las fuentes: %d.\n' "$(git rev-parse --short HEAD)" "$status"
exit "$status"
