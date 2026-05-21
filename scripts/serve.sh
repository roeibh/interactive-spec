#!/usr/bin/env bash
# Run the interactive-spec dev server.
#
# Usage:
#   ./serve.sh [directory] [port]
#
# Defaults: directory = current directory, port = 8765
#
# What this gives you:
#   • Spec HTMLs served at http://localhost:<port>/<filename>.html
#   • Auto-reload: editing the HTML on disk reloads any open browser tab
#   • Direct feedback: the HTML's "Send to Claude Code" button POSTs feedback
#     to a temp file at ~/.claude/interactive-spec-feedback/. Then in Claude Code
#     just say "submitted" and the skill picks it up.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVE_PY="${SCRIPT_DIR}/serve.py"

if [[ ! -f "${SERVE_PY}" ]]; then
  echo "error: ${SERVE_PY} not found" >&2
  exit 1
fi

DIR="${1:-.}"
PORT="${2:-8765}"

exec python3 "${SERVE_PY}" "${DIR}" "${PORT}"
