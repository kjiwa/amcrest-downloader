#!/bin/sh
set -eu

REPO_ROOT=$(cd "$(dirname "$0")/.." && pwd)
readonly REPO_ROOT
readonly FRAMES_DIR="$REPO_ROOT/assets/demo_frames.png"
readonly OUTPUT_GIF="$REPO_ROOT/assets/demo.gif"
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

# The tape runs the CLI under the python3 on PATH, and vhs succeeds even when it fails.
_require_cli() {
  if ! "$REPO_ROOT/demo/bin/amcrest-downloader" --version >/dev/null; then
    printf 'the CLI does not run; use: uv run sh scripts/record_demo.sh\n' >&2
    exit 1
  fi
}

_cleanup() {
  if [ -n "$MOCK_PORT" ]; then
    mock_stop "$MOCK_PORT" || printf 'could not stop the mock camera\n' >&2
  fi
  if [ -n "$WORK_DIR" ]; then
    rm -rf "$WORK_DIR"
  fi
  rm -rf "$FRAMES_DIR"
}

_record_frames() {
  rm -rf "$FRAMES_DIR"
  AMCREST_PORT="$1" AMCREST_PASSWORD=secret vhs demo.tape
}

# Re-encodes from the frames for a smaller file than the GIF vhs writes.
_render_gif() {
  ffmpeg -y -loglevel error \
    -framerate 50 \
    -start_number 1 \
    -i "$FRAMES_DIR/frame-text-%05d.png" \
    -framerate 50 \
    -start_number 1 \
    -i "$FRAMES_DIR/frame-cursor-%05d.png" \
    -filter_complex "[0][1]overlay[merged];[merged]fps=10,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle" \
    "$OUTPUT_GIF"
}

main() {
  _require_tools python3 curl vhs ffmpeg
  _require_cli
  cd "$REPO_ROOT"
  trap _cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  WORK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/amcrest-demo.XXXXXX")
  MOCK_PORT=$(mock_start 0 "$WORK_DIR/mock.port")
  mkdir -p "${OUTPUT_GIF%/*}"
  _record_frames "$MOCK_PORT"
  _render_gif
  ls -lh "$OUTPUT_GIF"
}

main "$@"
