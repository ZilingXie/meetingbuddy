#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_NAME="MeetingBuddy"
BUILD_VENV="${ROOT_DIR}/.build-venv"
ENTRY_SCRIPT="${ROOT_DIR}/scripts/launch_gui.py"
DIST_DIR="${ROOT_DIR}/dist"
RELEASE_DIR="${ROOT_DIR}/release"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
  echo "Python not found: ${PYTHON_BIN}"
  exit 1
fi

echo "[1/6] Checking Tk support in ${PYTHON_BIN} ..."
if ! "${PYTHON_BIN}" -c "import tkinter" >/dev/null 2>&1; then
  echo "Tkinter is missing for ${PYTHON_BIN}."
  echo "Install Tk support first (for Homebrew Python 3.14):"
  echo "  brew install python-tk@3.14"
  exit 1
fi

echo "[2/6] Creating build environment: ${BUILD_VENV}"
"${PYTHON_BIN}" -m venv "${BUILD_VENV}"
# shellcheck disable=SC1091
source "${BUILD_VENV}/bin/activate"

echo "[3/6] Installing build dependencies ..."
python -m pip install --upgrade pip
python -m pip install -e "${ROOT_DIR}" pyinstaller

echo "[4/6] Building macOS .app bundle ..."
rm -rf "${DIST_DIR}" "${ROOT_DIR}/build" "${ROOT_DIR}/${APP_NAME}.spec"
pyinstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "${APP_NAME}" \
  "${ENTRY_SCRIPT}"

echo "[5/6] Preparing release artifacts ..."
mkdir -p "${RELEASE_DIR}"
rm -rf "${RELEASE_DIR}/${APP_NAME}.app" "${RELEASE_DIR}/${APP_NAME}.zip"
cp -R "${DIST_DIR}/${APP_NAME}.app" "${RELEASE_DIR}/${APP_NAME}.app"
ditto -c -k --sequesterRsrc --keepParent \
  "${RELEASE_DIR}/${APP_NAME}.app" \
  "${RELEASE_DIR}/${APP_NAME}.zip"

echo "[6/6] Done."
echo "App bundle: ${RELEASE_DIR}/${APP_NAME}.app"
echo "Zip file:   ${RELEASE_DIR}/${APP_NAME}.zip"
