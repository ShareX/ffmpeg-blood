#!/usr/bin/env bash
# Tests the library packages named as arguments, one after the other, and fails if any of them fails or runs no test.
# Used by .github/workflows/sharex.yml. Set BLOOD_STORE to choose the store.
set -uo pipefail
cd "$(dirname "$0")/.."
store="${BLOOD_STORE:-.blood/store-sharex}"
log="$(mktemp)"
trap 'rm -f "$log"' EXIT
failed=()
for p in "$@"; do
  # The tests of mp4 are written for a build with all checks.
  mode=--release
  [[ "$p" == mp4 ]] && mode=--dev
  want="$(git grep -h '^test ' -- "libs/$p/*.blood" | wc -l | tr -d ' ')"
  start=$SECONDS
  echo "::group::$p"
  code=0
  blood --db "$store" test "libs/$p" "$mode" --all-reaching 2>&1 | tee "$log" || code=$?
  echo "::endgroup::"
  picked="$(grep -oE 'picked=[0-9]+' "$log" | tail -n 1 | cut -d= -f2)"
  skipped="$(grep -c '^skipped ' "$log")"
  echo "$p: exit=$code picked=${picked:-none} skipped=$skipped in_source=$want seconds=$((SECONDS - start))"
  if (( code != 0 || ${picked:-0} == 0 || ${picked:-0} + skipped < want )); then
    failed+=("$p")
    echo "::error::$p failed (exit $code, ran ${picked:-no} of $want tests)"
  fi
done
echo "failed packages: ${failed[*]:-none}"
(( ${#failed[@]} == 0 ))
