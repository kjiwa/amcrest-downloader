# Security

amcrest-downloader reads camera credentials from command-line flags, environment
variables, or an interactive prompt. A `--password` argument is visible in the process
list, so prefer `AMCREST_PASSWORD` or the prompt. It connects only to the camera you
configure, writes only its output files and the optional log file, and sends no
telemetry. The desktop app also stores its settings, including saved cameras, but never
the password.

## Reporting a vulnerability

Please use
[GitHub's private vulnerability reporting](https://github.com/kjiwa/amcrest-downloader/security/advisories/new)
for this repository rather than opening a public issue.
