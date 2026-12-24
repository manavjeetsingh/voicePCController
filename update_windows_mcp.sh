#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUBMODULE_PATH="windows-mcp"
TARGET_DIR="${SCRIPT_DIR}/${SUBMODULE_PATH}"

if ! command -v git >/dev/null 2>&1; then
  echo "Error: git is not installed or not in PATH." >&2
  exit 1
fi

git -C "${SCRIPT_DIR}" submodule sync -- "${SUBMODULE_PATH}"

if [[ ! -e "${TARGET_DIR}/.git" ]]; then
  echo "Initializing and fetching latest updates for submodule '${SUBMODULE_PATH}'..."
  git -C "${SCRIPT_DIR}" submodule update --init --remote -- "${SUBMODULE_PATH}"
  echo "Done. ${SUBMODULE_PATH} is at $(git -C "${TARGET_DIR}" rev-parse --short HEAD)."
  exit 0
fi

if [[ -n "$(git -C "${TARGET_DIR}" status --porcelain)" ]]; then
  echo "Error: '${TARGET_DIR}' has uncommitted local changes. Commit, stash, or discard them before pulling updates." >&2
  exit 1
fi

OLD_REV="$(git -C "${TARGET_DIR}" rev-parse HEAD)"

echo "Fetching latest updates for submodule '${SUBMODULE_PATH}'..."
git -C "${SCRIPT_DIR}" submodule update --init --remote -- "${SUBMODULE_PATH}"

NEW_REV="$(git -C "${TARGET_DIR}" rev-parse HEAD)"

if [[ "${OLD_REV}" == "${NEW_REV}" ]]; then
  echo "${SUBMODULE_PATH} is already up to date at $(git -C "${TARGET_DIR}" rev-parse --short HEAD)."
else
  echo "Updated ${SUBMODULE_PATH}: $(git -C "${TARGET_DIR}" rev-parse --short "${OLD_REV}") -> $(git -C "${TARGET_DIR}" rev-parse --short "${NEW_REV}")"
  git -C "${TARGET_DIR}" log --oneline "${OLD_REV}..${NEW_REV}"
  echo "Tip: Commit the updated submodule pointer in the parent repo with: git add ${SUBMODULE_PATH} && git commit -m \"Update ${SUBMODULE_PATH} submodule\""
fi
