#!/bin/sh
set -eu

REPO_ROOT=$(cd "$(dirname "$0")/.." && pwd)
readonly REPO_ROOT
readonly OUTPUT_NAME="e2e.mp4"
WORK_DIR=""
MOCK_PORT=""

# shellcheck source=demo/mock.sh
. "$REPO_ROOT/demo/mock.sh"

_require_tools() {
  for _rt_tool in "$@"; do
    if ! command -v "$_rt_tool" >/dev/null 2>&1; then
      printf '%s is required but not installed\n' "$_rt_tool" >&2
      exit 1
    fi
  done
}

_cleanup() {
  if [ -n "$MOCK_PORT" ]; then
    mock_stop "$MOCK_PORT" || printf 'could not stop the mock camera\n' >&2
  fi
  if [ -n "$WORK_DIR" ]; then
    rm -rf "$WORK_DIR"
  fi
}

_download_clip() {
  AMCREST_PASSWORD=secret amcrest-downloader \
    --host 127.0.0.1 --port "$1" -u admin \
    --start 2026-09-09T08:00:00 --end 2026-09-09T08:30:00 \
    --output-dir "$2" --output-file "$OUTPUT_NAME"
}

_verify_clip() {
  if [ ! -s "$1" ]; then
    printf '%s was not created\n' "$1" >&2
    return 1
  fi
  ffprobe -v error "$1"
}

main() {
  _require_tools amcrest-downloader python3 curl ffmpeg ffprobe
  cd "$REPO_ROOT"
  trap _cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  WORK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/amcrest-e2e.XXXXXX")
  MOCK_PORT=$(mock_start 0 "$WORK_DIR/mock.port")
  _download_clip "$MOCK_PORT" "$WORK_DIR"
  _verify_clip "$WORK_DIR/$OUTPUT_NAME"
  printf 'e2e ok\n'
}

main "$@"
