#!/usr/bin/env bash
# run_case.sh -- the one entry point for a diagnostic triage of one sample (stage 08).
#
#   run_case.sh <sample_id> <vcf[.gz]> <out_dir>
#
# It exists so that a run cannot silently use an old copy of this repository, forget a cohort rule,
# or run "blind" by accident:
#   1. the checkout must be the current origin/main with no local changes (fetched first);
#      ALLOW_STALE_REPO=1 overrides, and the override is recorded in manifest.json
#   2. COHORT must be given: "uzbek" applies the rule in docs/COHORT_NOTES.md (ATTENTION_GENES =
#      panels/lysosomal_storage/lysosomal_storage_genes.txt); "none" states that no cohort rule applies
#   3. the referral phenotype (TRIAGE_HPO + TRIAGE_KEYWORDS) or the explicit TRIAGE_NO_PHENOTYPE=1
#      must be given (checked again by 08_triage.sh)
#   4. the commit hash, cohort and phenotype mode are written into <out_dir>/manifest.json
#
# Usual environment: TRIAGE_REFS (reference bundle: TLOF and TDG tiers, local ClinVar),
# TRIAGE_NIRVANA (Nirvana JSON of the same VCF). See docs/TRIAGE.md.
set -euo pipefail

if [[ $# -ne 3 ]]; then
  echo "Usage: COHORT=uzbek|none [TRIAGE_HPO=.. TRIAGE_KEYWORDS=.. | TRIAGE_NO_PHENOTYPE=1] $0 <sample_id> <vcf[.gz]> <out_dir>" >&2
  exit 1
fi
repo="$(cd "$(dirname "$0")/.." && pwd)"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 7))' || {
  echo "python3 >= 3.7 needed ($(command -v python3) is $(python3 -V 2>&1)); put a newer python3 first in PATH" >&2
  exit 1
}

# 1. current code
stale=""
if git -C "$repo" fetch -q origin main 2>/dev/null; then
  head="$(git -C "$repo" rev-parse HEAD)"
  main="$(git -C "$repo" rev-parse origin/main)"
  [[ "$head" == "$main" ]] || stale="HEAD $head is not origin/main $main (git -C $repo pull --ff-only)"
else
  stale="could not fetch origin/main to check that this checkout is current"
fi
dirty="$(git -C "$repo" status --porcelain | awk 'END{print NR}')"
[[ "$dirty" == "0" ]] || stale="${stale:+$stale; }$dirty uncommitted file(s) in $repo"
if [[ -n "$stale" ]]; then
  if [[ "${ALLOW_STALE_REPO:-0}" == "1" ]]; then
    echo "WARNING (ALLOW_STALE_REPO=1, recorded): $stale" >&2
  else
    echo "refusing to run: $stale" >&2
    exit 1
  fi
fi

# 2. cohort rule
case "${COHORT:-}" in
  uzbek) export ATTENTION_GENES="${ATTENTION_GENES:-$repo/panels/lysosomal_storage/lysosomal_storage_genes.txt}" ;;
  none)  ;;
  *) echo "set COHORT=uzbek or COHORT=none (cohort rules: $repo/docs/COHORT_NOTES.md)" >&2; exit 1 ;;
esac

# 3. phenotype or the explicit no-phenotype flag
if [[ "${TRIAGE_NO_PHENOTYPE:-0}" != "1" && ( -z "${TRIAGE_HPO:-}" || -z "${TRIAGE_KEYWORDS:-}" ) ]]; then
  echo "give the referral phenotype (TRIAGE_HPO and TRIAGE_KEYWORDS) or TRIAGE_NO_PHENOTYPE=1" >&2
  exit 1
fi

mkdir -p "$3"
python3 -X utf8 -c 'import json,os,sys; p=os.path.join(sys.argv[1],"manifest.json"); m=json.load(open(p,encoding="utf-8")) if os.path.exists(p) else {}; m["run_case"]={"cohort":sys.argv[2],"attention_genes":sys.argv[3],"no_phenotype":sys.argv[4]=="1","stale_repo_override":sys.argv[5]}; json.dump(m,open(p,"w",encoding="utf-8"),indent=2)' \
  "$3" "$COHORT" "${ATTENTION_GENES:-}" "${TRIAGE_NO_PHENOTYPE:-0}" "$stale"
exec bash "$repo/pipeline/08_triage.sh" "$1" "$2" "$3"
