#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: bash scripts/dev.sh {start|stop|status}" >&2
  exit 2
fi

action="$1"
case "$action" in
  start|stop|status) ;;
  *)
    echo "Unknown action: $action" >&2
    echo "Usage: bash scripts/dev.sh {start|stop|status}" >&2
    exit 2
    ;;
esac

if ! command -v powershell.exe >/dev/null 2>&1 || ! command -v cygpath >/dev/null 2>&1; then
  echo "Run this script from Git Bash for Windows." >&2
  exit 1
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
powershell_script="$(cygpath -w "$script_dir/dev-services.ps1")"
exec powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "$powershell_script" "$action"
