#!/bin/sh
# Exercise all standalone compatibility contracts, including after a partial run.
set -u
export PATH="$PWD/.venv/bin:$PATH"
out="$(mktemp -d "${TMPDIR:-/tmp}/understory-checks.XXXXXXXX")" || exit 2
echo "Public fixture exports in $out"
failed=0
run_check() {
    "$@" || { echo "$* failed with exit code $?"; failed=1; }
}
run_check python -m understory analyze fixtures/mixed-50.csv --as-of 2026-12-04T14:30:00+07:00 --cases-output "$out/cases.json"
run_check python check_cases.py "$out/cases.json"
run_check python -m understory analyze fixtures/understory-demo.csv --output "$out/base.json"
run_check python -m understory analyze fixtures/understory-edited.csv --output "$out/edit.json"
run_check python check_report.py "$out/base.json" "$out/edit.json"
run_check python -m understory analyze fixtures/rental.csv --primary-output "$out/rental.json"
run_check python check_discovery.py "$out/rental.json"
exit "$failed"
