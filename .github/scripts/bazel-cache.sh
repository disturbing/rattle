#!/bin/bash
# bazel-cache.sh read|write: points rattle/ at the shared store of Bazel's results, in rattle/user.bazelrc.
#
# Bazel names each action, and each run of a test, by a hash of its command and all of its inputs. With `read`, a
# result that the store has under that name is taken, and nothing is written. Only full.yml on main uses `write`.
#
# BATTLESHIP_BAZEL_CACHE         the store's address, as http://HOST:PORT
# BATTLESHIP_BAZEL_CACHE_WRITER  user:password, for `write` alone
#
# There is no other way to run: without the store this fails, since a run that does everything again takes hours.

set -euo pipefail
cd "$(dirname "$0")/../../rattle"

die() { echo "::error::$*" >&2; exit 1; }

mode=${1:-}
[ "$mode" = read ] || [ "$mode" = write ] || die "usage: bazel-cache.sh read|write"
url=${BATTLESHIP_BAZEL_CACHE:-}
writer=${BATTLESHIP_BAZEL_CACHE_WRITER:-}
[ "$url" ] || die "the repository variable BATTLESHIP_BAZEL_CACHE is empty. Set it to the address of the shared Bazel cache"
[[ $url =~ ^https?://[A-Za-z0-9.-]+(:[0-9]+)?$ ]] ||
  die "BATTLESHIP_BAZEL_CACHE has to be like http://HOST:PORT, with no user, path or slash after it"
if [ "$mode" = read ]; then
  [ ! "$writer" ] || die "this job only reads the cache, so it must not have BATTLESHIP_BAZEL_CACHE_WRITER"
else
  [ "$writer" ] || die "the secret BATTLESHIP_BAZEL_CACHE_WRITER of the environment main-cache is empty"
  # It goes into an address.
  [[ $writer =~ ^[A-Za-z0-9_-]+:[A-Za-z0-9_-]+$ ]] ||
    die "BATTLESHIP_BAZEL_CACHE_WRITER has to be user:password, of only letters, digits, - and _"
fi

curl --fail --silent --show-error --max-time 10 --output /dev/null "$url/status" || die "the shared Bazel cache doesn't answer"

# put [CURL OPTION..]: writes a small file, and prints the status.
text='A probe of who may write.'
name=$(printf %s "$text" | sha256sum | cut -d ' ' -f 1)
put() {
  curl --silent --show-error --max-time 10 --output /dev/null --write-out '%{http_code}' \
    --request PUT --data-binary "$text" "$@" "$url/cas/$name"
}
# Anyone who can write can forge the result of a proof.
status=$(put) || die "the shared Bazel cache doesn't answer"
[ "$status" = 401 ] || [ "$status" = 403 ] || die "the cache let a stranger write to it (status $status), so its results can't be trusted"

if [ "$mode" = write ]; then
  # Not as an argument, which other processes could see.
  status=$(put --config - <<< "user = \"$writer\"") || die "the shared Bazel cache doesn't answer"
  [ "$status" = 200 ] || [ "$status" = 201 ] || [ "$status" = 204 ] || die "the cache refused its writer (status $status)"
  address=${url/:\/\//://$writer@}
  upload=true
else
  address=$url
  upload=false
fi

# Bazel doesn't hash the machine's own compiler and C library, so a result counts only between machines that have the same.
host=$({ uname -m; gcc --version; ld --version; ldd --version; bash --version; } | sha256sum | cut -d ' ' -f 1)

# keep-failures.py reads files, and not addresses of the store.
rm -f user.bazelrc
(
  umask 077
  cat > user.bazelrc << END
build --remote_cache=$address
build --remote_upload_local_results=$upload
build --remote_default_exec_properties=host=$host
build --remote_download_outputs=minimal
build --remote_timeout=60
build --jobs=64
build --nobuild_event_json_file_path_conversion
END
)
echo "Bazel takes results from the shared cache$([ "$mode" = read ] || echo ', and adds its own'). Machine: ${host:0:16}"
