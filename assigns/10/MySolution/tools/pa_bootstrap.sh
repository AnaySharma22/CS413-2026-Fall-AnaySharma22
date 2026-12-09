#!/usr/bin/env bash
# Run once in a PythonAnywhere Bash console after you create the account.
# Usage:
#   bash <(curl -s ...)   # or paste after: cd ~
#   bash ~/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution/tools/pa_bootstrap.sh
#
# If the repo is not cloned yet, this script clones it.

set -eo pipefail
# Note: do not enable nounset (-u). virtualenvwrapper references unset ZSH_VERSION.

USER_NAME="${USER:?}"
REPO_URL="${REPO_URL:-https://github.com/AnaySharma22/CS413-2026-Fall-AnaySharma22.git}"
REPO_DIR="${HOME}/CS413-2026-Fall-AnaySharma22"
SOLUTION="${REPO_DIR}/assigns/10/MySolution"
VENV_NAME="${VENV_NAME:-studio}"
DATA_DIR="${HOME}/studio-data"

echo "==> user ${USER_NAME}"
echo "==> repo ${REPO_DIR}"

if [[ ! -d "${REPO_DIR}/.git" ]]; then
  echo "==> cloning repository"
  git clone "${REPO_URL}" "${REPO_DIR}"
else
  echo "==> pulling latest"
  git -C "${REPO_DIR}" pull --ff-only
fi

mkdir -p "${DATA_DIR}/backups"

# Prefer a current Python 3 on the image.
PYBIN=""
for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "${candidate}" >/dev/null 2>&1; then
    PYBIN="$(command -v "${candidate}")"
    break
  fi
done
if [[ -z "${PYBIN}" ]]; then
  echo "No python3 found" >&2
  exit 1
fi
echo "==> python ${PYBIN}"

VENV_DIR="${HOME}/.virtualenvs/${VENV_NAME}"
VENV_PY="${VENV_DIR}/bin/python"
VENV_PIP="${VENV_DIR}/bin/pip"

# Prefer plain virtualenv so we do not depend on virtualenvwrapper + nounset.
if [[ ! -x "${VENV_PY}" ]]; then
  echo "==> creating virtualenv ${VENV_NAME}"
  mkdir -p "${HOME}/.virtualenvs"
  if command -v virtualenv >/dev/null 2>&1; then
    virtualenv --python="${PYBIN}" "${VENV_DIR}"
  else
    "${PYBIN}" -m venv "${VENV_DIR}"
  fi
else
  echo "==> reusing virtualenv ${VENV_NAME}"
fi

"${VENV_PIP}" install --upgrade pip
"${VENV_PIP}" install -r "${SOLUTION}/requirements.txt"

export STUDIO_PA_USER="${USER_NAME}"
export STUDIO_DATA_DIR="${DATA_DIR}"
export STUDIO_SECURE_COOKIES=1
export STUDIO_TRUST_PROXY=1
export STUDIO_EMBED_LAMBDA=1
export STUDIO_APP_ORIGIN="https://${USER_NAME}.pythonanywhere.com"

echo "==> smoke-importing WSGI application"
cd "${SOLUTION}"
STUDIO_PA_USER="${USER_NAME}" STUDIO_DATA_DIR="${DATA_DIR}" \
  STUDIO_SECURE_COOKIES=1 STUDIO_TRUST_PROXY=1 STUDIO_EMBED_LAMBDA=1 \
  STUDIO_APP_ORIGIN="https://${USER_NAME}.pythonanywhere.com" \
  "${VENV_PY}" -c "import wsgi; print('ok', wsgi.application)"

echo
echo "Bootstrap finished. Finish in the Web tab:"
echo "  1. Add a new web app → Manual configuration → same Python as ${PYBIN}"
echo "  2. Source code:        ${SOLUTION}"
echo "  3. Working directory:  ${SOLUTION}"
echo "  4. Virtualenv:         ${HOME}/.virtualenvs/${VENV_NAME}"
echo "  5. WSGI file: replace contents with a single import of ${SOLUTION}/wsgi.py"
echo "     (see assigns/10/MySolution/deploy/pythonanywhere.md)"
echo "  6. Reload the web app"
echo "  7. Open https://${USER_NAME}.pythonanywhere.com/"
echo "  8. Backups (Tasks are paid on free accounts): run manually when needed:"
echo "       ${VENV_PY} ${SOLUTION}/tools/pa_daily_backup.py"
