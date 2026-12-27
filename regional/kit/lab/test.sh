#!/usr/bin/env bash
set -euo pipefail
test "$#" -eq 4 || { echo 'usage: sudo bash lab/test.sh CACHE NEW_OUTPUT flat|delay SUITE' >&2; exit 2; }
test "$(id -u)" -eq 0 || { echo 'This disposable namespace test requires Linux namespace privileges.' >&2; exit 2; }
here=$(cd -- "$(dirname -- "$0")" && pwd)
exec unshare --mount --propagation private --net --pid --fork --kill-child --mount-proc -- python3 -B "$here/isolated.py" "$@"
