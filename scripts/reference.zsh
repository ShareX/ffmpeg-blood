# Source before changing directories. Keep paths containing spaces intact.
ref_paths=$(python3 "${0:A:h}/bench_reference.py") || exit 1
ref_paths=("${(@f)ref_paths}")
FF=$ref_paths[1]
PROBE=$ref_paths[2]
X265=$ref_paths[3]
unset ref_paths
