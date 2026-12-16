#!/usr/bin/env bash
# 08_triage.sh -- phenotype-driven candidate search that does NOT depend on ClinVar's aggregate label.
#
#   08_triage.sh <sample_id> <vcf[.gz]> <out_dir>
#
# Required environment (there is deliberately no default gene list), EITHER the referral phenotype:
#   TRIAGE_HPO        space-separated HPO terms of the referral, e.g. "HP:0001250 HP:0007359"
#   TRIAGE_KEYWORDS   space-separated PanelApp panel-name keywords, e.g. "epilep seizure"
# OR, when there is no phenotype, the explicit flag:
#   TRIAGE_NO_PHENOTYPE=1   gene set = TRIAGE_REQUIRE_GENES only; the phenotype-independent tiers
#                     (ClinVar T1a/T1b, TLOF, TDG) carry the search -- set TRIAGE_REFS so TLOF/TDG run
# Optional:
#   TRIAGE_REFS       reference bundle (refs/exome_triage/current): adds tier TLOF (gnomAD constraint)
#                     and tier TDG (G2P + ClinGen disease genes), and is the default ClinVar VCF
#   TRIAGE_EXCLUDE    panel-name substrings to drop (wrongly matched panels)
#   TRIAGE_NIRVANA    Nirvana .json.gz of the same VCF (offline annotation) instead of Ensembl VEP REST
#   TRIAGE_CLINVAR    local/remote ClinVar VCF (default: current NCBI release)
#   TRIAGE_DOSSIERS   number of per-variant evidence dossiers to write (default 15; 0 = none)
#   TRIAGE_REQUIRE_GENES  space-separated gene symbols and/or gene-list files that are added to the
#                     phenotype gene set whatever PanelApp/HPO return (defaults to ATTENTION_GENES
#                     from 00_config.sh; see docs/COHORT_NOTES.md -- Uzbek samples: the LSD genes)
#
# Tiers (independent, combined by union -- a ClinVar label may ADD a variant, never remove one):
#   T1a ClinVar P/LP | T1b ClinVar "Conflicting" with a P/LP submission |
#   T2 rare protein-altering in a phenotype gene, ClinVar ignored | T2r the same at 0.1-1 % frequency |
#   TLOF rare LoF in a LoF-constrained gene | TDG rare protein-altering in a curated disease gene, fitting
#   its inheritance (homozygous / two hits in recessive genes; very rare damaging het in dominant genes)
# Output: <out_dir>/{genes.tsv,tiers.tsv,candidates.tsv,outside_phenotype.tsv,dossier/,manifest.json}.
# manifest.json records panel versions, ClinVar fileDate (from the file header), thresholds and dates.
set -euo pipefail

if [[ $# -ne 3 ]]; then
  echo "Usage: $0 <sample_id> <vcf[.gz]> <out_dir>" >&2
  exit 1
fi
sample_id="$1"
vcf="$2"
out_dir="$3"

source "$(dirname "$0")/00_config.sh"

edt="$(dirname "$0")/triage/edt.py"
phenotype_args=()
if [[ "${TRIAGE_NO_PHENOTYPE:-0}" == "1" ]]; then
  if [[ -n "${TRIAGE_HPO:-}${TRIAGE_KEYWORDS:-}" ]]; then
    echo "TRIAGE_NO_PHENOTYPE=1 and TRIAGE_HPO/TRIAGE_KEYWORDS are both set: choose one" >&2
    exit 1
  fi
  phenotype_args=(--agnostic)
  TRIAGE_HPO="none (TRIAGE_NO_PHENOTYPE=1)"
  TRIAGE_KEYWORDS="none"
else
  : "${TRIAGE_HPO:?set TRIAGE_HPO to the HPO terms of the referral, or TRIAGE_NO_PHENOTYPE=1 - there is no default gene list on purpose}"
  : "${TRIAGE_KEYWORDS:?set TRIAGE_KEYWORDS to PanelApp panel-name keywords, or TRIAGE_NO_PHENOTYPE=1}"
  read -r -a hpo <<< "$TRIAGE_HPO"
  read -r -a keywords <<< "$TRIAGE_KEYWORDS"
  phenotype_args=(--keywords "${keywords[@]}" --hpo "${hpo[@]}")
fi
rank_args=(--top 30)
if [[ -n "${TRIAGE_REFS:-}" ]]; then
  rank_args+=(--constraint "$TRIAGE_REFS/gnomad/gnomad_v4.1_constraint.tsv"
              --disease-genes "$TRIAGE_REFS/gene_disease/G2P_DD_panel.csv"
                              "$TRIAGE_REFS/gene_disease/clingen_gene_validity.csv")
  : "${TRIAGE_CLINVAR:=$TRIAGE_REFS/clinvar/clinvar.vcf.gz}"
elif [[ "${TRIAGE_NO_PHENOTYPE:-0}" == "1" ]]; then
  echo "WARNING: TRIAGE_NO_PHENOTYPE=1 without TRIAGE_REFS: only the ClinVar tiers can find anything" >&2
fi
exclude_args=()
if [[ -n "${TRIAGE_EXCLUDE:-}" ]]; then
  read -r -a exclude <<< "$TRIAGE_EXCLUDE"
  exclude_args=(--exclude "${exclude[@]}")
fi
clinvar_args=()
if [[ -n "${TRIAGE_CLINVAR:-}" ]]; then
  clinvar_args=(--clinvar-vcf "$TRIAGE_CLINVAR")
fi
require_args=()
require_list="${TRIAGE_REQUIRE_GENES:-${ATTENTION_GENES:-}}"
if [[ -n "$require_list" ]]; then
  read -r -a required <<< "$require_list"
  require_args=(--require "${required[@]}")
fi
annotate_args=(--workers 4)
if [[ -n "${TRIAGE_NIRVANA:-}" ]]; then
  annotate_args+=(--nirvana "$TRIAGE_NIRVANA")
fi

mkdir -p "$out_dir"
# which code produced this result: commit, branch, uncommitted changes (written into manifest.json)
repo_dir="$(cd "$(dirname "$0")/.." && pwd)"
REPO_COMMIT="$(git -C "$repo_dir" rev-parse HEAD 2>/dev/null || echo unknown)"
REPO_DIRTY="$(git -C "$repo_dir" status --porcelain 2>/dev/null | awk 'END{print NR}')"
python3 -X utf8 -c 'import json,os,sys; p=os.path.join(sys.argv[1],"manifest.json"); m=json.load(open(p,encoding="utf-8")) if os.path.exists(p) else {}; m["repo"]={"commit":sys.argv[2],"uncommitted_files":int(sys.argv[3]),"stage":"08_triage.sh"}; json.dump(m,open(p,"w",encoding="utf-8"),indent=2)' "$out_dir" "$REPO_COMMIT" "$REPO_DIRTY"
log "[$sample_id] repo commit $REPO_COMMIT (uncommitted files: $REPO_DIRTY)"
log "[$sample_id] positive controls (must pass before any result is trusted)"
python3 -X utf8 "$edt" control

log "[$sample_id] gene set from PanelApp UK/AU + HPO (${TRIAGE_KEYWORDS}; ${TRIAGE_HPO})${require_list:+ + required: $require_list}"
python3 -X utf8 "$edt" genes --out "$out_dir" "${phenotype_args[@]}" "${exclude_args[@]}" "${require_args[@]}"
python3 -X utf8 "$edt" regions --out "$out_dir"

log "[$sample_id] scan calls (nothing dropped; low quality is flagged)"
python3 -X utf8 "$edt" scan --out "$out_dir" --vcf "$vcf"
python3 -X utf8 "$edt" clinvar --out "$out_dir" "${clinvar_args[@]}"

log "[$sample_id] annotate"
python3 -X utf8 "$edt" annotate --out "$out_dir" "${annotate_args[@]}"

log "[$sample_id] rank (union of tiers)"
python3 -X utf8 "$edt" rank --out "$out_dir" "${rank_args[@]}"

n_dossiers="${TRIAGE_DOSSIERS:-15}"
if [[ "$n_dossiers" -gt 0 ]]; then
  log "[$sample_id] evidence dossiers for the top $n_dossiers (every ClinVar submission listed)"
  python3 -X utf8 "$edt" dossier --out "$out_dir" --top "$n_dossiers"
fi
log "[$sample_id] done -> $out_dir (read candidates.tsv, dossier/, outside_phenotype.tsv, manifest.json)"
