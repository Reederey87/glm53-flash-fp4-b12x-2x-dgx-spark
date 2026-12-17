# Usage: bash check.sh RANK   (production running, immediately before the stop): the backup and both presence lists
# are intact, live production files still equal the backup, the frozen payload and tracked files are unchanged.
source "$(dirname "$0")/common.sh"
rank=$1
[[ $rank =~ ^[01]$ && ! -e $marker && ! -e $stack_dir && ! -e $d/capped ]]
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
backup_ok
sha256sum --quiet -c "$d/snapshot.sha256"
sha256sum --quiet -c "$d/tracked.sha256"
for f in $kit_files; do if [[ -e $f ]]; then echo "$f"; fi; done | cmp - "$d/before/present.txt"
for f in $snap_files; do if [[ -e $f ]]; then echo "$f"; fi; done | cmp - "$d/before/snap-present.txt"
echo "rank $rank backup verified before the stop"
