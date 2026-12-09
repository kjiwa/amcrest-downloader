# shellcheck shell=sh
# Runs the mock camera. Source it and call from the repository root.

MOCK_PID=""
MOCK_PORT=""

# usage: mock_start <port_file>
# Sets MOCK_PORT. Call it directly: in a subshell the caller loses the process id.
mock_start() {
  _mock_start_file="$1"
  : >"$_mock_start_file"
  python3 demo/mock_camera.py 0 </dev/null >"$_mock_start_file" &
  MOCK_PID="$!"
  _mock_start_tries=0
  while [ ! -s "$_mock_start_file" ]; do
    if ! kill -0 "$MOCK_PID" 2>/dev/null; then
      printf 'mock camera exited before it was ready\n' >&2
      return 1
    fi
    if [ "$_mock_start_tries" -ge 100 ]; then
      printf 'mock camera was not ready within 10 seconds\n' >&2
      return 1
    fi
    _mock_start_tries=$((_mock_start_tries + 1))
    sleep 0.1
  done
  # shellcheck disable=SC2034 # read by the sourcing script
  MOCK_PORT=$(cat "$_mock_start_file")
}

# Safe to call when the mock never started.
mock_stop() {
  if [ -n "$MOCK_PID" ]; then
    kill "$MOCK_PID" 2>/dev/null || true
    wait "$MOCK_PID" 2>/dev/null || true
    MOCK_PID=""
  fi
}
