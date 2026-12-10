import logging
from fractions import Fraction
from pathlib import Path

import av
from av.bitstream import BitStreamFilterContext

MUXERS = {"mkv": "matroska", "ts": "mpegts"}
ANNEXB_FILTERS = {"h264": "h264_mp4toannexb", "hevc": "hevc_mp4toannexb"}
NO_CODEC_TAG = "\0\0\0\0"
# PyAV reports no supported codecs for MPEG-TS.
MPEGTS_AUDIO_CODECS = {"aac", "ac3", "mp2", "mp3", "mp3float"}


def _selected_streams(src: av.container.InputContainer) -> list:
    return [*src.streams.video[:1], *src.streams.audio[:1]]


def _can_hold_audio(out: av.container.OutputContainer, codec: str) -> bool:
    if out.format.name == "mpegts":
        return codec in MPEGTS_AUDIO_CODECS
    return codec in out.supported_codecs


def _packet_end(packet: av.Packet) -> Fraction:
    start = packet.dts if packet.pts is None else packet.pts
    return (start + (packet.duration or 0)) * packet.time_base


def _silence_like(frame: av.AudioFrame, samples: int) -> av.AudioFrame:
    # PyAV's resampler rejects a frame that differs in format, layout or rate from earlier ones.
    silence = av.AudioFrame(format=frame.format.name, layout=frame.layout, samples=samples)
    silence.sample_rate = frame.sample_rate
    for plane in silence.planes:
        plane.update(bytes(plane.buffer_size))
    return silence


class _OutputStream:
    """One output stream, fed by the matching stream of each input in turn."""

    def __init__(self, out: av.container.OutputContainer, template):
        self._out = out
        self._last_dts = None
        self._filter = None
        self._encoded_seconds = Fraction(0)
        self._input_offset = None
        codec = template.codec_context.name
        self._transcodes = template.type == "audio" and not _can_hold_audio(out, codec)
        if self._transcodes:
            self._stream = self._add_aac_stream(template)
        else:
            self._stream = self._add_copy_stream(template)

    def _add_aac_stream(self, template):
        context = template.codec_context
        logging.getLogger(__name__).info(
            f"Transcoding {context.name} audio to AAC for {self._out.format.name}"
        )
        # The AAC encoder rejects an unspecified layout such as '1 channels'.
        layout = "mono" if context.channels == 1 else "stereo"
        return self._out.add_stream("aac", rate=context.sample_rate, layout=layout)

    def _add_copy_stream(self, template):
        stream = self._out.add_stream_from_template(template)
        codec = template.codec_context.name
        if self._out.format.name == "avi" and codec in ANNEXB_FILTERS:
            self._filter = BitStreamFilterContext(ANNEXB_FILTERS[codec], template, stream)
        # AVI rejects foreign codec tags. Cleared last: the filter rewrites the codec parameters.
        if template.container.format.name != self._out.format.name:
            stream.codec_context.codec_tag = NO_CODEC_TAG
        return stream

    def start_input(self, offset: Fraction) -> None:
        self._input_offset = offset

    def write(self, packet: av.Packet, shift: Fraction) -> None:
        if self._transcodes:
            self._transcode(packet)
        else:
            self._copy(packet, shift)

    def flush(self) -> None:
        if self._transcodes:
            self._out.mux(self._stream.encode())

    def _transcode(self, packet: av.Packet) -> None:
        for frame in packet.decode():
            self._fill_gap(frame)
            self._encode(frame)

    def _fill_gap(self, frame: av.AudioFrame) -> None:
        """Pads with silence up to the input's offset before its first frame."""
        if self._input_offset is None:
            return
        missing = round((self._input_offset - self._encoded_seconds) * frame.sample_rate)
        self._input_offset = None
        if missing > 0:
            self._encode(_silence_like(frame, missing))

    def _encode(self, frame: av.AudioFrame) -> None:
        self._encoded_seconds += Fraction(frame.samples, frame.sample_rate)
        # PyAV's audio FIFO rejects discontinuous pts, so the encoder retimes every frame.
        frame.pts = None
        self._out.mux(self._stream.encode(frame))

    def _copy(self, packet: av.Packet, shift: Fraction) -> None:
        time_base = packet.time_base
        for filtered in self._filter.filter(packet) if self._filter else [packet]:
            self._retime(filtered, time_base, shift)
            self._out.mux(filtered)

    def _retime(self, packet: av.Packet, time_base: Fraction, shift: Fraction) -> None:
        # Read per packet: some muxers, AVI among them, change it when writing the header.
        target = self._stream.time_base
        pts = packet.dts if packet.pts is None else packet.pts
        dts = round((packet.dts * time_base + shift) / target)
        # Unlike the ffmpeg CLI, the libav muxer rejects non-monotonic DTS instead of fixing it.
        if self._last_dts is not None:
            dts = max(dts, self._last_dts + 1)
        self._last_dts = dts
        pts = max(round((pts * time_base + shift) / target), dts)
        duration = round((packet.duration or 0) * time_base / target)
        packet.stream = self._stream
        packet.time_base = target
        packet.dts, packet.pts, packet.duration = dts, pts, duration


class VideoMerger:
    SUPPORTED_FORMATS = {"mp4", "mkv", "avi", "mov", "ts"}

    def __init__(self, output_format: str = "mp4"):
        if output_format.lower() not in self.SUPPORTED_FORMATS:
            raise ValueError(f"Unsupported format: {output_format}")
        self._output_format = output_format.lower()
        self._logger = logging.getLogger(__name__)

    def merge(self, input_files: list[Path], output_file: Path) -> bool:
        if not input_files:
            raise ValueError("No input files to merge")

        self._logger.info(f"Starting merge of {len(input_files)} files to {output_file}")
        output_file.parent.mkdir(parents=True, exist_ok=True)
        # Merged beside the target, so a failure never touches an existing output.
        partial = output_file.with_name(f".{output_file.name}.partial")
        try:
            self._remux(input_files, partial)
            partial.replace(output_file)
        except (av.FFmpegError, ValueError) as e:
            self._logger.error(f"Merge failed for {output_file}: {e}")
            return False
        finally:
            self._remove_partial_output(partial)

        self._logger.info(f"Merge completed successfully: {output_file}")
        return True

    def _remove_partial_output(self, partial: Path) -> None:
        try:
            partial.unlink(missing_ok=True)
        except OSError as e:
            self._logger.warning(f"Could not delete partial output {partial}: {e}")

    def _remux(self, input_files: list[Path], output_file: Path) -> None:
        muxer = MUXERS.get(self._output_format, self._output_format)
        options = {"avoid_negative_ts": "make_zero"}
        with av.open(str(output_file), "w", format=muxer, container_options=options) as out:
            outputs = {}
            offset = Fraction(0)
            for input_file in input_files:
                with av.open(str(input_file)) as src:
                    if not outputs:
                        outputs = self._create_outputs(out, src)
                    offset = self._append(src, outputs, offset)
            for output in outputs.values():
                output.flush()

    def _create_outputs(self, out, src) -> dict[str, _OutputStream]:
        outputs = {stream.type: _OutputStream(out, stream) for stream in _selected_streams(src)}
        out.start_encoding()
        return outputs

    def _append(self, src, outputs: dict[str, _OutputStream], offset: Fraction) -> Fraction:
        """Writes one input at offset and returns the offset of the next."""
        streams = [stream for stream in _selected_streams(src) if stream.type in outputs]
        shift = offset - Fraction(src.start_time or 0, av.time_base)
        end = offset
        for output in outputs.values():
            output.start_input(offset)
        for packet in src.demux(streams):
            if packet.dts is None:
                continue
            end = max(end, shift + _packet_end(packet))
            outputs[packet.stream.type].write(packet, shift)
        if src.duration:
            return offset + Fraction(src.duration, av.time_base)
        return end
