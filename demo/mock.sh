# shellcheck shell=sh
# Starts and stops the mock camera. Source it and call from the repository root.

# usage: mock_start <port> <port_file>
# Prints the bound port. Port 0 binds any free port.
mock_start() {
  _mock_start_file="$2"
  : >"$_mock_start_file"
  python3 demo/mock_camera.py "$1" </dev/null >"$_mock_start_file" &
  _mock_start_pid="$!"
  _mock_start_tries=0
  while [ ! -s "$_mock_start_file" ]; do
    if ! kill -0 "$_mock_start_pid" 2>/dev/null; then
      printf 'mock camera exited before it was ready\n' >&2
      return 1
    fi
    if [ "$_mock_start_tries" -ge 100 ]; then
      kill "$_mock_start_pid" 2>/dev/null || true
      printf 'mock camera was not ready within 10 seconds\n' >&2
      return 1
    fi
    _mock_start_tries=$((_mock_start_tries + 1))
    sleep 0.1
  done
  cat "$_mock_start_file"
}

# usage: mock_stop <port>
mock_stop() {
  curl -s --max-time 5 "http://127.0.0.1:$1/shutdown" >/dev/null
}
