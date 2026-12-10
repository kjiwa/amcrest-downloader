# Amcrest Camera Recording Downloader

Download and merge video recordings from Amcrest and Dahua IP cameras.

![Demo](assets/demo.gif)

## Features

- Search for recordings by date and time range, with or without a UTC offset
- Concurrent downloads with automatic retry
- Merging into one file without re-encoding video, with FFmpeg built in
- List mode (`--list-only`) to preview matches without downloading
- A [desktop app](#app) to search, download, and merge without a terminal

## Installation

### Desktop app

Download an installer from the
[latest release](https://github.com/kjiwa/amcrest-downloader/releases/latest). It needs
neither Python nor FFmpeg.

| System | File | First launch |
| --- | --- | --- |
| macOS 14 or later, Apple silicon | `.dmg` | Open the app, then in System Settings, Privacy & Security, select Open Anyway |
| Windows, 64-bit Intel or AMD | `.msi` | In the SmartScreen dialog, select More info, then Run anyway |

The first launch takes that extra step because the installers are not signed.

On Linux and Intel Macs, install the `gui` extra with Python 3.12 or later:

```bash
pipx install 'amcrest-downloader[gui]'
amcrest-downloader-gui
```

### Command line

```bash
pipx install amcrest-downloader
# or
uv tool install amcrest-downloader
```

Requires Python 3.12 or later.

## App

![Desktop app](assets/gui.png)

Enter the camera details and a time range, select Find recordings, then Download and
merge. Times are the camera's local time. Select Save… to keep a camera under a name,
then choose it from the Saved list. The password is not saved, and neither is the
time range; the other fields and the window size are remembered.

## Usage

```bash
amcrest-downloader --host CAMERA_HOST --username USERNAME --start START_TIME --end END_TIME
```

Alternatively, invoke as a module:

```bash
python -m amcrest_downloader --host CAMERA_HOST --username USERNAME --start START_TIME --end END_TIME
```

### Options

A flag overrides its environment variable.

| Flag | Environment variable | Default | Meaning |
| --- | --- | --- | --- |
| `--host` | `AMCREST_HOST` | required | Camera IP address or hostname, e.g. `192.168.1.100` or `[::1]` |
| `--port` | `AMCREST_PORT` | 80, or 443 with `--ssl` | Camera port |
| `-u`, `--username`, `--user` | `AMCREST_USERNAME` | required | Camera username |
| `-p`, `--password` | `AMCREST_PASSWORD` | prompt | Camera password |
| `--ssl` | | off | Connect using HTTPS |
| `--no-verify-ssl` | | off | Skip TLS certificate verification |
| `--start` | | required | Start time, ISO 8601, e.g. `2026-01-16T08:00:00` |
| `--end` | | required | End time, ISO 8601 |
| `--channel` | `AMCREST_CHANNEL` | `0` | 0-based channel: the only sensor of a standalone camera, or the first channel of an NVR |
| `--output-format` | | `mp4` | `avi`, `mkv`, `mov`, `mp4`, or `ts` |
| `--output-dir` | | current directory | Output directory |
| `--output-file` | | `merged_YYYYMMDD_HHMMSS.<format>` | [Output file name](#output-file) |
| `--keep-files` | | off | Keep the downloaded segments |
| `--max-concurrent` | | `4` | Maximum concurrent downloads |
| `--list-only` | | off | List matching recordings without downloading |
| `--log-level` | | `warning` | `debug`, `info`, `warning`, `error`, or `critical` |
| `--log-file` | | stderr | Write logs to a file |
| `--version` | | | Print the version and exit |
| `-h`, `--help` | | | Print help and exit |

### Output file

A relative `--output-file` is resolved against `--output-dir`. Its extension selects the format:

- No extension: `--output-format` is appended, so `clip` becomes `clip.mp4`.
- `.avi`, `.mkv`, `.mov`, `.mp4`, or `.ts`: the extension overrides `--output-format`.
- Any other extension is an error.

`--list-only` ignores `--output-file`.

### Timezones

Give `--start` and `--end` both with a UTC offset or both without.

- Values without an offset are used as the camera's local time.
- Values with an offset (or `Z`) are converted to camera local time using the camera's current UTC offset, read from its clock and rounded to 15 minutes. If DST changed between the recording and now, the window shifts by an hour.

### Examples

Basic usage:
```bash
amcrest-downloader \
  --host 192.168.1.100 \
  --username admin \
  --start "2026-01-16T08:00:00" \
  --end "2026-01-16T18:00:00"
```

With timezone and HTTPS:
```bash
amcrest-downloader \
  --host camera.home.arpa \
  --username admin \
  --ssl \
  --start "2026-01-16T08:00:00-08:00" \
  --end "2026-01-16T18:00:00-08:00"
```

Custom output and settings:
```bash
amcrest-downloader \
  --host 192.168.1.100 \
  --username admin \
  --start "2026-01-16T20:00:00" \
  --end "2026-01-16T22:00:00" \
  --output-format mkv \
  --output-file my_recording.mkv \
  --max-concurrent 8 \
  --keep-files
```

List recordings only:
```bash
amcrest-downloader \
  --host 192.168.1.100 \
  --username admin \
  --start "2026-01-16T08:00:00" \
  --end "2026-01-16T10:00:00" \
  --list-only
```

## Exit status

| Code | Meaning |
| --- | --- |
| 0 | Done, or no recordings found |
| 1 | Error, or only some segments downloaded (the merged file is still written) |
| 2 | Invalid usage |
| 130 | Interrupted |

## Notes

- Segments are downloaded to `.amcrest_download` in `--output-dir`, which is removed when the run ends. It is kept with `--keep-files`, or if the merge does not finish. A later run leaves a kept directory alone and uses `.amcrest_download_2`, and so on.
- Segments are merged in chronological order. Gaps in recording coverage appear as time jumps.
- Only video files (`.mp4`, `.dav`, `.mkv`, `.avi`, `.asf`, `.264`) are downloaded; snapshots are skipped.
- Amcrest cameras often record G.711 audio (`pcm_alaw`/`pcm_mulaw`), which `mkv`, `mp4`, and `ts` output cannot take as is. The merge re-encodes that audio to AAC and still copies the video.
- API endpoints used:
  - `/cgi-bin/global.cgi`: read the camera clock
  - `/cgi-bin/mediaFileFind.cgi`: search for recordings
  - `/cgi-bin/RPC_Loadfile/`: download video files

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). The installers also bundle the GPL video encoders x264 and x265, so each
installer is distributed under GPLv3; see the
[third-party notices](packaging/amcrest_downloader_gui/THIRD_PARTY_NOTICES.txt).
