from __future__ import annotations

import array
import email
import importlib.util
import io
import math
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from utils import PROJECT_ROOT

SCRIPT_PATH = Path(PROJECT_ROOT) / "roles/svc-ai-speech/tests/e2e/cli/probe.py"
RATE = 22050
TONE_HZ = 440


def _load():
    spec = importlib.util.spec_from_file_location("speech_probe", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROBE = _load()


def tone(seconds: float, amplitude: int, channels: int) -> bytes:
    """
    Args:
        seconds: length of the recording.
        amplitude: peak of the tone, 32767 at most; 0 is silence.
        channels: channels that carry the tone.

    Returns:
        The tone as a 16-bit WAV.
    """
    samples = array.array(
        "h",
        (
            round(amplitude * math.sin(2 * math.pi * TONE_HZ * frame / RATE))
            for frame in range(round(seconds * RATE))
            for _channel in range(channels)
        ),
    )
    target = io.BytesIO()
    with wave.open(target, "wb") as recording:
        recording.setnchannels(channels)
        recording.setsampwidth(samples.itemsize)
        recording.setframerate(RATE)
        recording.writeframes(samples.tobytes())
    return target.getvalue()


class TestJudgeWav(unittest.TestCase):
    def _violation(self, body: bytes) -> str:
        measured, violation = PROBE.judge_wav(body)

        self.assertEqual(measured, "")
        return violation

    def test_an_audible_recording_of_speech_length_passes(self) -> None:
        self.assertEqual(
            PROBE.judge_wav(tone(4, 10000, 1)),
            ("4.0 s at 22050 Hz, loudness 7071", ""),
        )

    def test_a_silent_recording_is_refused(self) -> None:
        for amplitude in (0, 20):
            with self.subTest(amplitude=amplitude):
                self.assertIn("is silent", self._violation(tone(4, amplitude, 1)))

    def test_a_recording_too_short_or_too_long_for_the_sentence_is_refused(
        self,
    ) -> None:
        for seconds in (0, 0.5, 20):
            with self.subTest(seconds=seconds):
                self.assertIn(
                    f"lasts {seconds:.1f} s", self._violation(tone(seconds, 10000, 1))
                )

    def test_a_layout_piper_does_not_write_is_refused(self) -> None:
        self.assertIn("(2, 2)", self._violation(tone(4, 10000, 2)))

    def test_bytes_that_are_no_wav_are_refused(self) -> None:
        for body in (b"", b"<html>502</html>", tone(4, 10000, 1)[:20]):
            with self.subTest(body=body):
                self.assertIn("is no readable WAV", self._violation(body))


class TestMissingWords(unittest.TestCase):
    def test_the_spoken_sentence_misses_nothing(self) -> None:
        self.assertEqual(PROBE.missing_words(PROBE.SENTENCE), [])

    def test_case_punctuation_and_filler_words_do_not_count(self) -> None:
        self.assertEqual(
            PROBE.missing_words(
                " YELLOW bananas, green apples - laying at a kitchen-table!\n"
            ),
            [],
        )

    def test_a_word_inside_another_one_is_not_heard(self) -> None:
        self.assertEqual(
            PROBE.missing_words("Yellowish bananas, evergreen apples, kitchen tablet"),
            ["yellow", "green", "table"],
        )

    def test_an_empty_transcript_misses_every_distinctive_word(self) -> None:
        self.assertEqual(PROBE.missing_words(""), list(PROBE.DISTINCTIVE_WORDS))


class TestUpload(unittest.TestCase):
    def test_the_recording_arrives_unchanged_in_the_field_file(self) -> None:
        recording = tone(2, 10000, 1)
        header = f"Content-Type: multipart/form-data; boundary={PROBE.BOUNDARY}\r\n\r\n"

        form = email.message_from_bytes(header.encode() + PROBE.upload(recording))

        self.assertEqual(
            [
                (
                    part.get_param("name", header="content-disposition"),
                    part.get_filename(),
                    part.get_content_type(),
                    part.get_payload(decode=True),
                )
                for part in form.get_payload()
            ],
            [("file", "speech.wav", "audio/wav", recording)],
        )


class TestTimeLimit(unittest.TestCase):
    def test_the_role_timeout_holds_until_the_deadline_is_closer(self) -> None:
        for deadline, seconds in ((2000, 300), (1100, 100), (900, 1)):
            with (
                self.subTest(deadline=deadline),
                patch.object(PROBE.time, "time", return_value=1000),
            ):
                self.assertEqual(PROBE.time_limit("300", deadline), seconds)


if __name__ == "__main__":
    unittest.main()
