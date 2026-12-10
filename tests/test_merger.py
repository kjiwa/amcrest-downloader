import array
import itertools
import shutil
import tempfile
import threading
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import av

from amcrest_downloader.api import Cancelled
from amcrest_downloader.merger import VideoMerger, _AacStream

FPS = 10
SAMPLE_RATE = 8000
AUDIO_CODECS = {"mp4": "aac", "mkv": "aac", "ts": "aac", "avi": "pcm_alaw", "mov": "pcm_alaw"}


def _write_clip(path: Path, video_seconds=1, audio_seconds=1):
    with av.open(str(path), "w") as out:
        video = _add_video_stream(out, "mpeg4")
        audio = None
        if audio_seconds:
            audio = out.add_stream("pcm_alaw", rate=SAMPLE_RATE, layout="mono")
        _encode_video(out, video, video_seconds * FPS)
        if audio:
            _encode_tone(out, audio, audio_seconds * SAMPLE_RATE)


def _add_video_stream(out, codec, size=(64, 48), options=None):
    stream = out.add_stream(codec, rate=FPS, options=options)
    (stream.width, stream.height), stream.pix_fmt = size, "yuv420p"
    return stream


def _encode_video(out, stream, frames):
    for index in range(frames):
        frame = av.VideoFrame(stream.width, stream.height, "yuv420p")
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        frame.pts, frame.time_base = index, Fraction(1, FPS)
        out.mux(stream.encode(frame))
    out.mux(stream.encode())


def _encode_tone(out, stream, samples, start=0):
    square_wave = array.array("h", [8000] * 8 + [-8000] * 8).tobytes()
    frame = av.AudioFrame(format="s16", layout="mono", samples=samples)
    plane = frame.planes[0]
    plane.update((square_wave * (plane.buffer_size // len(square_wave) + 1))[: plane.buffer_size])
    frame.sample_rate = SAMPLE_RATE
    frame.pts, frame.time_base = start, Fraction(1, SAMPLE_RATE)
    out.mux(stream.encode(frame))
    out.mux(stream.encode())


def _write_video(path: Path, codec="libx264", seconds=1, tag=None, **stream_options):
    with av.open(str(path), "w") as out:
        stream = _add_video_stream(out, codec, **stream_options)
        if tag:
            stream.codec_context.codec_tag = tag
        _encode_video(out, stream, seconds * FPS)


def _frame_count(path: Path) -> int:
    with av.open(str(path)) as src:
        return len(list(src.decode(video=0)))


def _tone_onsets(path: Path) -> list[float]:
    """Times in seconds at which decoded AAC audio goes from silent to loud."""
    onsets = []
    last_loud = -1.0
    with av.open(str(path)) as src:
        for frame in src.decode(audio=0):
            for index, sample in enumerate(memoryview(frame.planes[0]).cast("f")[: frame.samples]):
                if abs(sample) > 0.1:
                    time = frame.time + index / frame.sample_rate
                    if not onsets or time - last_loud > 0.1:
                        onsets.append(time)
                    last_loud = time
    return onsets


class TestVideoMerger(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _clips(self, count=3, **kwargs) -> list[Path]:
        clips = [self.temp_dir / f"clip{i}.avi" for i in range(count)]
        for clip in clips:
            _write_clip(clip, **kwargs)
        return clips

    def _merge(self, clips, output_format) -> Path:
        output_file = self.temp_dir / "out" / f"merged.{output_format}"
        self.assertTrue(VideoMerger(output_format).merge(clips, output_file))
        return output_file

    def test_every_format_merges_into_a_continuous_video(self):
        clips = self._clips()
        for output_format in sorted(VideoMerger.SUPPORTED_FORMATS):
            with self.subTest(output_format):
                output_file = self._merge(clips, output_format)
                with av.open(str(output_file)) as src:
                    self.assertEqual(src.streams.video[0].codec_context.name, "mpeg4")
                    self.assertAlmostEqual(src.duration / av.time_base, 3, delta=0.3)
                    packets = src.demux(src.streams.video[0])
                    dts = [p.dts for p in packets if p.dts is not None]
                self.assertTrue(all(a < b for a, b in itertools.pairwise(dts)), dts)
                with av.open(str(output_file)) as src:
                    self.assertEqual(len(list(src.decode(video=0))), 3 * FPS)

    def test_audio_is_transcoded_only_when_the_format_cannot_hold_it(self):
        clips = self._clips()
        for output_format, codec in AUDIO_CODECS.items():
            with self.subTest(output_format):
                with av.open(str(self._merge(clips, output_format))) as src:
                    self.assertEqual(src.streams.audio[0].codec_context.name, codec)
                    self.assertTrue(list(src.decode(audio=0)))

    def test_transcoded_audio_stays_aligned_when_shorter_than_video(self):
        output_file = self._merge(self._clips(video_seconds=2), "mp4")
        onsets = _tone_onsets(output_file)
        self.assertEqual(len(onsets), 3, onsets)
        for onset, expected in zip(onsets, (0, 2, 4), strict=True):
            self.assertAlmostEqual(onset, expected, delta=0.2)

    def test_transcoded_audio_stays_aligned_after_a_clip_without_audio(self):
        silent = self.temp_dir / "silent.avi"
        _write_clip(silent, audio_seconds=0)
        first, last = self._clips(2)
        onsets = _tone_onsets(self._merge([first, silent, last], "mp4"))
        self.assertEqual(len(onsets), 2, onsets)
        self.assertAlmostEqual(onsets[1], 2, delta=0.2)

    @unittest.skipUnless("libx264" in av.codecs_available, "libx264 is not available")
    def test_avcc_h264_merges_into_avi(self):
        clips = [self.temp_dir / f"clip{i}.mp4" for i in range(2)]
        for clip in clips:
            _write_video(clip)
        self.assertEqual(_frame_count(self._merge(clips, "avi")), 2 * FPS)

    @unittest.skipUnless("libx264" in av.codecs_available, "libx264 is not available")
    def test_raw_h264_without_timestamps_merges_every_frame(self):
        clips = [self.temp_dir / f"clip{i}.264" for i in range(2)]
        for clip in clips:
            _write_video(clip, options={"bf": "0"})
        for output_format in sorted(VideoMerger.SUPPORTED_FORMATS):
            with self.subTest(output_format):
                self.assertEqual(_frame_count(self._merge(clips, output_format)), 2 * FPS)

    @unittest.skipUnless("libx264" in av.codecs_available, "libx264 is not available")
    def test_resolution_change_between_segments_stays_decodable(self):
        small, large = self.temp_dir / "small.mp4", self.temp_dir / "large.mp4"
        _write_video(small, size=(64, 48))
        _write_video(large, size=(128, 96))
        with av.open(str(self._merge([small, large], "mp4"))) as src:
            widths = [frame.width for frame in src.decode(video=0)]
        self.assertEqual(widths, [64] * FPS + [128] * FPS)

    @unittest.skipUnless("libx264" in av.codecs_available, "libx264 is not available")
    def test_mkv_with_b_frames_keeps_every_frame(self):
        clip = self.temp_dir / "clip.mkv"
        _write_video(clip, seconds=2, options={"bf": "3"})
        self.assertEqual(_frame_count(self._merge([clip], "mp4")), 2 * FPS)

    @unittest.skipUnless("libx265" in av.codecs_available, "libx265 is not available")
    def test_hvc1_tag_is_kept_in_mp4_and_mov(self):
        clip = self.temp_dir / "clip.mp4"
        _write_video(clip, "libx265", tag="hvc1", options={"x265-params": "log-level=none"})
        for output_format in ("mp4", "mov"):
            with self.subTest(output_format):
                with av.open(str(self._merge([clip], output_format))) as src:
                    self.assertEqual(src.streams.video[0].codec_context.codec_tag, "hvc1")

    def test_transcoded_audio_keeps_its_delay_within_a_segment(self):
        clip = self.temp_dir / "late.mov"
        with av.open(str(clip), "w") as out:
            video = _add_video_stream(out, "mpeg4")
            audio = out.add_stream("pcm_alaw", rate=SAMPLE_RATE, layout="mono")
            _encode_video(out, video, 2 * FPS)
            _encode_tone(out, audio, SAMPLE_RATE, start=SAMPLE_RATE)
        onsets = _tone_onsets(self._merge([clip], "mp4"))
        self.assertEqual(len(onsets), 1, onsets)
        self.assertAlmostEqual(onsets[0], 1, delta=0.2)

    def test_cancel_stops_the_merge_without_output(self):
        cancel = threading.Event()
        cancel.set()
        output_file = self.temp_dir / "merged.mp4"
        with self.assertRaises(Cancelled):
            VideoMerger("mp4").merge(self._clips(1), output_file, cancel)
        self.assertFalse(output_file.exists())
        self.assertEqual(list(self.temp_dir.glob(".*.partial")), [])

    def test_paths_with_quotes_and_backslashes_merge(self):
        folder = self.temp_dir / "user's \\ clips"
        folder.mkdir()
        clip = folder / "clip'1.avi"
        _write_clip(clip)
        self.assertEqual(_frame_count(self._merge([clip], "mp4")), FPS)

    def test_unreadable_input_fails_without_output_and_keeps_inputs(self):
        good = self._clips(1)[0]
        bad = self.temp_dir / "bad.avi"
        bad.write_text("not a video")
        output_file = self.temp_dir / "merged.mp4"

        self.assertFalse(VideoMerger("mp4").merge([good, bad], output_file))

        self.assertFalse(output_file.exists())
        self.assertTrue(good.exists())
        self.assertTrue(bad.exists())

    def test_failed_merge_leaves_an_existing_output_untouched(self):
        good = self._clips(1)[0]
        bad = self.temp_dir / "bad.avi"
        bad.write_text("not a video")
        output_file = self.temp_dir / "merged.mp4"

        for inputs in ([bad], [good, bad]):
            with self.subTest(len(inputs)):
                output_file.write_text("earlier recording")
                self.assertFalse(VideoMerger("mp4").merge(inputs, output_file))
                self.assertEqual(output_file.read_text(), "earlier recording")
                self.assertEqual(list(self.temp_dir.glob("*.partial")), [])
                self.assertEqual(list(self.temp_dir.glob(".*.partial")), [])

    def test_aac_audio_is_copied_into_every_format(self):
        clips = [self.temp_dir / f"clip{i}.mp4" for i in range(2)]
        for clip in clips:
            with av.open(str(clip), "w") as out:
                video = _add_video_stream(out, "mpeg4")
                audio = out.add_stream("aac", rate=SAMPLE_RATE, layout="mono")
                _encode_video(out, video, FPS)
                _encode_tone(out, audio, SAMPLE_RATE)
        for output_format in sorted(VideoMerger.SUPPORTED_FORMATS):
            with self.subTest(output_format), self.assertNoTranscode():
                with av.open(str(self._merge(clips, output_format))) as src:
                    self.assertEqual(src.streams.audio[0].codec_context.name, "aac")
                    self.assertTrue(list(src.decode(audio=0)))

    def assertNoTranscode(self):
        return patch.object(_AacStream, "write", side_effect=AssertionError)

    def test_unsupported_format(self):
        with self.assertRaises(ValueError):
            VideoMerger("flv")

    def test_empty_input_files_raises_error(self):
        with self.assertRaises(ValueError):
            VideoMerger("mp4").merge([], self.temp_dir / "out.mp4")


if __name__ == "__main__":
    unittest.main()
