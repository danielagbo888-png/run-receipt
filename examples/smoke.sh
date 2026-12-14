#!/usr/bin/env bash
set -euo pipefail
tool="$(cd "$(dirname "$0")/.." && pwd)/run_receipt.py"
d="$(mktemp -d)"
trap 'rm -rf "$d"' EXIT
mkdir "$d/worker" "$d/receiver"
printf 'solver exited 0\n' > "$d/worker/result.txt"
python3 "$tool" record --root "$d/worker" --out "$d/worker/receipt.json" \
  --run smoke-run --state done --note "Synthetic example" result.txt
cp "$d/worker/"{result.txt,receipt.json} "$d/receiver/"
python3 "$tool" status "$d/receiver/receipt.json"
python3 "$tool" verify "$d/receiver/receipt.json" --root "$d/receiver"
printf 'solver exited 1\n' > "$d/receiver/result.txt"
if python3 "$tool" verify "$d/receiver/receipt.json" --root "$d/receiver"; then
  echo 'ERROR: same-size corruption passed' >&2
  exit 1
fi
echo 'Smoke passed: intact bundle verifies; same-size edit refused.'
