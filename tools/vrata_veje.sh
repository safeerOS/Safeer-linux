#!/usr/bin/env bash
# Vrata veje: noben commit z druge veje ne sme ostati zunaj izdaje brez razloga.
# Za vsak commit '+' (git cherry) razvrsti: PRENESEN (vsebina ze v HEAD), MANJKA (se cisto uporabi), SPOR.
# MANJKA in SPOR ustavita izdajo, razen ce je commit v tools/vrata_opusceni.txt (vrstica: <sha8> <razlog>).
# Uporaba: tools/vrata_veje.sh [dni=30]
set -u
DNI="${1:-30}"
OPUSCENI="$(dirname "$0")/vrata_opusceni.txt"
ZAC="$(mktemp -d)" || exit 2
trap 'rm -rf "$ZAC"' EXIT
IDX="$ZAC/indeks"
IZPIS="$ZAC/izpis"
# Vrata javijo OK samo po uspesnem pregledu; vsaka napaka gita jih ustavi z izhodom 2.
git fetch -q origin || { echo "VRATA VEJE: NAPAKA (fetch ni uspel)"; exit 2; }
VEJE="$(git for-each-ref --format='%(refname:short)' refs/remotes/origin)" || { echo "VRATA VEJE: NAPAKA (seznam vej)"; exit 2; }
for veja in $(printf '%s\n' "$VEJE" | grep -v -e '/HEAD$' -e '/main$'); do
  [ -n "$(git log -1 --since="$DNI days ago" --format=%h "$veja")" ] || continue
  CHERRY="$(git cherry HEAD "$veja")" || { echo "NAPAKA cherry $veja"; continue; }
  for c in $(printf '%s\n' "$CHERRY" | grep '^+' | cut -c3-); do
    GIT_INDEX_FILE="$IDX" git read-tree HEAD || { echo "NAPAKA read-tree $veja"; continue; }
    if [ -n "$(git log HEAD -1 --format=%h --grep="cherry picked from commit $c")" ]; then st=PRENESEN
    elif git diff-tree -p --root "$c" | GIT_INDEX_FILE="$IDX" git apply --cached --check -R 2>/dev/null; then st=PRENESEN
    elif git diff-tree -p --root "$c" | GIT_INDEX_FILE="$IDX" git apply --cached --check 2>/dev/null; then st=MANJKA
    else st=SPOR; fi
    if [ "$st" != PRENESEN ] && grep -q "^${c:0:8}" "$OPUSCENI" 2>/dev/null; then st=OPUSCEN; fi
    printf '%s %s %s %s\n' "$st" "${c:0:8}" "$veja" "$(git log -1 --format=%s "$c" | cut -c1-90)"
  done
done | sort | tee "$IZPIS"
if grep -q '^NAPAKA ' "$IZPIS"; then echo "VRATA VEJE: NAPAKA (pregled ni uspel)"; exit 2; fi
if grep -qE '^(MANJKA|SPOR) ' "$IZPIS"; then echo "VRATA VEJE: USTAVI (MANJKA/SPOR brez razloga)"; exit 1; fi
echo "VRATA VEJE: OK"
