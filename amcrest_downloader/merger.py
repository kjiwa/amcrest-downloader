import logging
import tempfile
import threading
from fractions import Fraction
from pathlib import Path

import av

from amcrest_downloader.api import Cancelled

MUXERS = {"mkv": "matroska", "ts": "mpegts"}
# PyAV reports no supported codecs for MPEG-TS.
MPEGTS_AUDIO_CODECS = {"aac", "ac3", "mp2", "mp3", "mp3float"}
# Apple players need these tags kept. Others are left to the muxer, which rejects foreign ones.
KEPT_CODEC_TAGS = {"avc1", "avc3", "hev1", "hvc1"}
NO_CODEC_TAG = "\0\0\0\0"
AUDIO_GAP_TOLERANCE = 0.05

_logger = logging.getLogger(__name__)


def _write_concat_list(input_files: list[Path], list_file: Path) -> None:
    lines = []
    for input_file in input_files:
        quoted = str(input_file.resolve()).replace("'", "'\\''")
        lines.append(f"file '{quoted}'\n")
    list_file.write_text("".join(lines), encoding="utf-8")


def _can_hold_audio(out: av.container.OutputContainer, codec: str) -> bool:
    if out.format.name == "mpegts":
        return codec in MPEGTS_AUDIO_CODECS
    return codec in out.supported_codecs


class _CopyStream:
    """An output stream that receives the input's packets without re-encoding."""

    def __init__(self, out: av.container.OutputContainer, template):
        self._out = out
        self._stream = out.add_stream_from_template(template)
        tag = template.codec_context.codec_tag
        keeps_tag = out.format.name in ("mp4", "mov") and tag in KEPT_CODEC_TAGS
        self._stream.codec_context.codec_tag = tag if keeps_tag else NO_CODEC_TAG
        self._last_dts = None
        self._next_dts = 0

    def write(self, packet: av.Packet) -> None:
        self._retime(packet)
        self._out.mux(packet)

    def flush(self) -> None:
        pass

    def _retime(self, packet: av.Packet) -> None:
        """Converts to the output time base, filling in missing or non-increasing timestamps."""
        # Read per packet: some muxers, AVI among them, change it when writing the header.
        target = self._stream.time_base
        scale = packet.time_base / target
        duration = round((packet.duration or 0) * scale)
        dts = self._next_dts if packet.dts is None else round(packet.dts * scale)
        if self._last_dts is not None:
            dts = max(dts, self._last_dts + 1)
        pts = dts if packet.pts is None else max(round(packet.pts * scale), dts)
        self._last_dts, self._next_dts = dts, dts + duration
        packet.stream = self._stream
        packet.time_base = target
        packet.dts, packet.pts, packet.duration = dts, pts, duration


class _AacStream:
    """An output stream that re-encodes the input's audio to AAC."""

    def __init__(self, out: av.container.OutputContainer, template):
        context = template.codec_context
        _logger.info(f"Transcoding {context.name} audio to AAC for {out.format.name}")
        self._out = out
        self._rate = context.sample_rate
        # The AAC encoder rejects an unspecified layout such as '1 channels'.
        self._layout = "mono" if context.channels == 1 else "stereo"
        self._stream = out.add_stream("aac", rate=self._rate, layout=self._layout)
        self._seconds = Fraction(0)
        self._resampler = None
        self._source = None

    def write(self, packet: av.Packet) -> None:
        for frame in packet.decode():
            self._fill_gap(frame.time)
            for resampled in self._resample(frame):
                self._encode(resampled)

    def flush(self) -> None:
        self._out.mux(self._stream.encode())

    def _fill_gap(self, time: float | None) -> None:
        """Encodes silence up to time, since the encoder ignores timestamps."""
        if time is None or time - self._seconds <= AUDIO_GAP_TOLERANCE:
            return
        samples = round((time - self._seconds) * self._rate)
        silence = av.AudioFrame(format="fltp", layout=self._layout, samples=samples)
        silence.sample_rate = self._rate
        for plane in silence.planes:
            plane.update(bytes(plane.buffer_size))
        self._encode(silence)

    def _resample(self, frame: av.AudioFrame) -> list[av.AudioFrame]:
        # A resampler is fixed to its first frame's parameters, which can change between segments.
        source = (frame.format.name, frame.layout.name, frame.sample_rate)
        if source != self._source:
            self._source = source
            self._resampler = av.AudioResampler(format="fltp", layout=self._layout, rate=self._rate)
        return self._resampler.resample(frame)

    def _encode(self, frame: av.AudioFrame) -> None:
        self._seconds += Fraction(frame.samples, self._rate)
        # PyAV's audio FIFO rejects discontinuous pts.
        frame.pts = None
        self._out.mux(self._stream.encode(frame))


def _output_stream(out: av.container.OutputContainer, template) -> _CopyStream | _AacStream:
    if template.type == "audio" and not _can_hold_audio(out, template.codec_context.name):
        return _AacStream(out, template)
    return _CopyStream(out, template)


class VideoMerger:
    SUPPORTED_FORMATS = {"mp4", "mkv", "avi", "mov", "ts"}

    def __init__(self, output_format: str = "mp4"):
        if output_format.lower() not in self.SUPPORTED_FORMATS:
            raise ValueError(f"Unsupported format: {output_format}")
        self._output_format = output_format.lower()

    def merge(
        self,
        input_files: list[Path],
        output_file: Path,
        cancel: threading.Event | None = None,
    ) -> bool:
        if not input_files:
            raise ValueError("No input files to merge")

        _logger.info(f"Starting merge of {len(input_files)} files to {output_file}")
        output_file.parent.mkdir(parents=True, exist_ok=True)
        # Merged beside the target, so a failure never touches an existing output.
        partial = output_file.with_name(f".{output_file.name}.partial")
        try:
            self._concatenate(input_files, partial, cancel)
            partial.replace(output_file)
        except (av.FFmpegError, ValueError) as e:
            _logger.error(f"Merge failed for {output_file}: {e}")
            return False
        finally:
            self._remove_partial_output(partial)

        _logger.info(f"Merge completed successfully: {output_file}")
        return True

    def _remove_partial_output(self, partial: Path) -> None:
        try:
            partial.unlink(missing_ok=True)
        except OSError as e:
            _logger.warning(f"Could not delete partial output {partial}: {e}")

    def _concatenate(
        self, input_files: list[Path], output_file: Path, cancel: threading.Event | None
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            list_file = Path(temp_dir) / "concat.txt"
            _write_concat_list(input_files, list_file)
            options = {"safe": "0", "fflags": "+genpts"}
            with av.open(str(list_file), format="concat", options=options) as src:
                self._remux(src, output_file, cancel)

    def _remux(
        self,
        src: av.container.InputContainer,
        output_file: Path,
        cancel: threading.Event | None,
    ) -> None:
        muxer = MUXERS.get(self._output_format, self._output_format)
        options = {"avoid_negative_ts": "make_zero"}
        with av.open(str(output_file), "w", format=muxer, container_options=options) as out:
            streams = [*src.streams.video[:1], *src.streams.audio[:1]]
            outputs = {stream.index: _output_stream(out, stream) for stream in streams}
            out.start_encoding()
            for packet in src.demux(streams):
                if cancel is not None and cancel.is_set():
                    raise Cancelled("Merge cancelled")
                # Demuxing ends with an empty packet per stream.
                if packet.size:
                    outputs[packet.stream.index].write(packet)
            for output in outputs.values():
                output.flush()
