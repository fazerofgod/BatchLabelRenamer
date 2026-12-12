#!/usr/bin/env bash
set -euo pipefail

# Efface l'écran au lancement

rm -rf app/ui/pycache app/pycache app/core/pycache


# BatchLabelRenamer launcher: Quick (défaut) avec countdown 2s vers Long

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="${SCRIPT_DIR}"
VENV_DIR="${PROJECT_ROOT}/.venv"

info() { echo "[BatchLabelRenamer] $*"; }
err()  { echo "[BatchLabelRenamer][ERR] $*" >&2; }

# .env optionnel
if [[ -f "${PROJECT_ROOT}/.env" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${PROJECT_ROOT}/.env"
  set +a
fi

# Dossiers requis (locaux au projet)
mkdir -p "${PROJECT_ROOT}/data/logs" \
         "${PROJECT_ROOT}/data/cache/images" \
         "${PROJECT_ROOT}/data/temp/labels" \
         "${PROJECT_ROOT}/data/temp/releases"

# Emplacement de la clé OpenAI (relatif au projet)
ABS_SECRET_DIR="${PROJECT_ROOT}/data/secret"
SECRETS_FILE="${ABS_SECRET_DIR}/openai_key.txt"

# Charge la clé API OpenAI depuis l'emplacement absolu si non définie par l'environnement/.env
if [[ -z "${OPENAI_API_KEY:-}" ]]; then
  if [[ -f "${SECRETS_FILE}" ]]; then
    # supprime les retours chariot éventuels
    OPENAI_API_KEY="$(tr -d '\r\n' < "${SECRETS_FILE}")"
    export OPENAI_API_KEY
    info "OPENAI_API_KEY chargée depuis ${SECRETS_FILE} (masquée)"
  else
    info "Aucune clé OpenAI trouvée à l'emplacement défini: ${SECRETS_FILE}"
  fi
fi

# Flags
MODE="${1:-}"   # --quick | --long | --debug
DEBUG=0
if [[ "${MODE}" == "--debug" ]]; then
  DEBUG=1
  MODE=""
fi

# Tk >= 8.6 requis : Tk 8.5 (Python CommandLineTools) affiche une fenêtre blanche sur macOS récent
has_tk() {
  "$1" -c 'import tkinter,sys; sys.exit(0 if tkinter.TkVersion >= 8.6 else 1)' >/dev/null 2>&1
}

pick_python() {
  local c
  for c in "${BLR_PYTHON:-}" /opt/homebrew/bin/python3.15 /opt/homebrew/bin/python3.14 \
           /opt/homebrew/bin/python3.13 /usr/local/bin/python3 python3; do
    [[ -n "${c}" ]] || continue
    if command -v "${c}" >/dev/null 2>&1 && has_tk "${c}"; then
      command -v "${c}"; return 0
    fi
  done
  err "Aucun Python avec Tk >= 8.6 trouvé. Installe : brew install python-tk@3.15"
  return 1
}

ensure_venv() {
  if [[ -d "${VENV_DIR}" ]] && ! has_tk "${VENV_DIR}/bin/python"; then
    local old="${VENV_DIR}-tk85-$(date +%Y%m%d-%H%M%S)"
    info "venv sans Tk >= 8.6 : renommé en ${old}"
    mv "${VENV_DIR}" "${old}"
  fi
  if [[ ! -d "${VENV_DIR}" ]]; then
    local py
    py="$(pick_python)" || exit 1
    info "Création du venv avec ${py}..."
    "${py}" -m venv "${VENV_DIR}"
  fi
  # shellcheck disable=SC1090
  source "${VENV_DIR}/bin/activate"
  if [[ "${DEBUG}" == "1" ]]; then set -x; fi
}

install_reqs() {
  info "Installation des dépendances..."
  python -m pip install --upgrade pip wheel >/dev/null
  pip install -r "${PROJECT_ROOT}/requirements.txt"
}

check_libs() {
  # Retourne 0 si toutes les libs sont présentes, 1 sinon
  python - >/dev/null 2>&1 <<'PY'
import importlib, sys
mods = ["requests","rapidfuzz","mutagen","PIL","bs4","lxml"]
missing = [m for m in mods if importlib.util.find_spec(m) is None]
sys.exit(1 if missing else 0)
PY
}

quick_start() {
  ensure_venv
  if ! check_libs; then
    install_reqs
  fi

  export PYTHONUNBUFFERED=1
  export PYTHONDONTWRITEBYTECODE=1
  export PYTHONPATH="${PROJECT_ROOT}"

  PYVER=$(python -c 'import sys;print(".".join(map(str, sys.version_info[:3])))')
  echo "[BatchLabelRenamer][Diag] Python: ${PYVER}"
  echo "[BatchLabelRenamer][Diag] PROJECT_ROOT: ${PROJECT_ROOT}"
  echo "[BatchLabelRenamer][Diag] PYTHONPATH: ${PROJECT_ROOT}"
  if [[ -n "${OPENAI_API_KEY:-}" ]]; then
    echo "[BatchLabelRenamer][Diag] OPENAI_API_KEY: configuré (masqué)"
  else
    echo "[BatchLabelRenamer][Diag] OPENAI_API_KEY: non défini (Resolve by AI sera inactif)."
    echo "[BatchLabelRenamer][Diag] Chemin unique testé: ${SECRETS_FILE}"
  fi

  python -m app.main
}

long_start() {
  ensure_venv
  install_reqs

  info "Nettoyage caches Python (__pycache__, .pyc/.pyo)..."
  find "${PROJECT_ROOT}" -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true
  find "${PROJECT_ROOT}" -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete 2>/dev/null || true

  export PYTHONUNBUFFERED=1
  export PYTHONDONTWRITEBYTECODE=1
  export PYTHONPATH="${PROJECT_ROOT}"

  PYVER=$(python -c 'import sys;print(".".join(map(str, sys.version_info[:3])))')
  echo "[BatchLabelRenamer][Diag] Python: ${PYVER}"
  echo "[BatchLabelRenamer][Diag] PROJECT_ROOT: ${PROJECT_ROOT}"
  echo "[BatchLabelRenamer][Diag] PYTHONPATH: ${PROJECT_ROOT}"
  if [[ -n "${OPENAI_API_KEY:-}" ]]; then
    echo "[BatchLabelRenamer][Diag] OPENAI_API_KEY: configuré (masqué)"
  else
    echo "[BatchLabelRenamer][Diag] OPENAI_API_KEY: non défini (Resolve by AI sera inactif)."
    echo "[BatchLabelRenamer][Diag] Chemin unique testé: ${SECRETS_FILE}"
  fi

  python -m app.main
}

# Mode via flags
if [[ "${MODE}" == "--quick" ]]; then
  quick_start; exit 0
elif [[ "${MODE}" == "--long" ]]; then
  long_start; exit 0
fi

# Quick par défaut + countdown vers Long (2s)
echo
echo "[BatchLabelRenamer] Lancer en mode complet (Long) ? (y/N)"
COUNT=2
READ=""
while (( COUNT > 0 )); do
  printf "\rRéponse dans %ds [y/N] > " "${COUNT}"
  if read -r -t 1 READ; then
    break
  fi
  COUNT=$((COUNT - 1))
done
echo

READ="${READ:-N}"
case "${READ}" in
  y|Y) info "Mode Long sélectionné."; long_start ;;
  *)   info "Mode Quick (par défaut)."; quick_start ;;
esac
