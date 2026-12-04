#!/usr/bin/env bash
# ci.sh - satu pintu masuk untuk seluruh tahap pipeline aplikasi Sentra.
# Contoh: ./ci.sh lint test    ./ci.sh build smoke    ./ci.sh all
set -euo pipefail

IMAGE="${IMAGE:-sentra}"
APP_MODULE="${APP_MODULE:-store.main:app}"
HEALTH_PATH="${HEALTH_PATH:-/api/health}"
SMOKE_PORT="${SMOKE_PORT:-18081}"
SUITE="${SUITE:-store}"
PYTHON="${PYTHON:-python3}"
VENV="${VENV:-.venv}"
BUILT_TAG=""
LAPORAN="${LAPORAN:-laporan-test.xml}"

info() { printf '\n==> %s\n' "$*"; }
die() { printf 'gagal: %s\n' "$*" >&2; exit 1; }

# venv Windows memakai Scripts/, venv Linux memakai bin/.
venv_bin() {
    if [[ -d "$VENV/Scripts" ]]; then printf '%s' "$VENV/Scripts"; else printf '%s' "$VENV/bin"; fi
}

siapkan_env() {
    [[ -d "$VENV" ]] || "$PYTHON" -m venv "$VENV" || return 1
    "$(venv_bin)/pip" install -q -r requirements.txt -r requirements-dev.txt || return 1
}

do_lint() {
    info "Lint: ruff dan shellcheck"
    siapkan_env || return 1
    "$(venv_bin)/ruff" check . || return 1
    if command -v shellcheck >/dev/null 2>&1; then
        shellcheck ci.sh || return 1
    else
        printf 'shellcheck tidak tersedia, tahap ini dilewati\n'
    fi
}

do_test() {
    info "Unit test: pytest pada suite $SUITE"
    rm -f "$LAPORAN" # jangan sampai laporan lama ikut terunggah
    siapkan_env || return 1
    "$(venv_bin)/python" -m pytest -q --junitxml="$LAPORAN" "$SUITE" || return 1
    printf 'laporan test: %s\n' "$LAPORAN"
}

do_build() {
    info "Build image $IMAGE"
    BUILT_TAG="$(git rev-parse --short=7 HEAD 2>/dev/null || printf 'lokal')"
    docker build --build-arg APP_MODULE="$APP_MODULE" -t "$IMAGE:$BUILT_TAG" . || return 1
    printf 'image terbentuk: %s:%s\n' "$IMAGE" "$BUILT_TAG"
}

do_smoke() {
    [[ -n "$BUILT_TAG" ]] || BUILT_TAG="$(git rev-parse --short=7 HEAD 2>/dev/null || printf 'lokal')"
    info "Smoke test $IMAGE:$BUILT_TAG"
    local nama="sentra-smoke-$$" percobaan=0
    # Nilai uji, bukan kredensial: panjangnya memenuhi syarat aplikasi (>= 32 karakter).
    local rahasia
    rahasia="bukan-kredensial-sungguhan-smoke-$BUILT_TAG-$(date +%s)"
    docker rm -f "$nama" >/dev/null 2>&1 || true
    docker run -d --name "$nama" -e "JWT_SECRET=$rahasia" \
        -p "127.0.0.1:$SMOKE_PORT:8000" "$IMAGE:$BUILT_TAG" >/dev/null || return 1
    until curl -fsS "http://127.0.0.1:$SMOKE_PORT$HEALTH_PATH" >/dev/null 2>&1; do
        percobaan=$((percobaan + 1))
        if (( percobaan >= 30 )); then
            docker logs "$nama" || true
            docker rm -f "$nama" >/dev/null 2>&1 || true
            die "health check gagal setelah 30 detik"
        fi
        sleep 1
    done
    curl -fsS "http://127.0.0.1:$SMOKE_PORT$HEALTH_PATH"
    printf '\nsmoke test lulus\n'
    docker rm -f "$nama" >/dev/null 2>&1 || true
}

if (( $# == 0 )); then
    set -- all
fi

for tahap in "$@"; do
    case "$tahap" in
        lint) do_lint ;;
        test) do_test ;;
        build) do_build ;;
        smoke) do_smoke ;;
        all) do_lint; do_test; do_build; do_smoke ;;
        *) die "tahap tidak dikenal: $tahap" ;;
    esac
done