"""Assert that whisper writes down the sentence piper speaks.

Env:
    CLI_DEADLINE           epoch second the test-e2e-cli harness kills the test
    PIPER_HEALTH_PATH      health route of piper's server
    PIPER_INFERENCE_PATH   route that turns text into a WAV
    PIPER_PORT             http port piper's server listens on in this container
    PIPER_TIMEOUT          seconds one synthesis may take
    SPEECH_HEALTH_PATH     health route of the whisper server
    SPEECH_INFERENCE_PATH  route that turns a WAV into text
    SPEECH_TIMEOUT         seconds one transcription may take
    SPEECH_URL             origin of the whisper server on the role's network
"""

from __future__ import annotations

import array
import http.client
import io
import json
import math
import os
import re
import sys
import time
import urllib.parse
import wave
from typing import NamedTuple

SENTENCE = "There are yellow bananas and green apples on the kitchen table."
DISTINCTIVE_WORDS = ("yellow", "bananas", "green", "apples", "kitchen", "table")
RECORDINGS = 5
MONO_16_BIT = (1, 2)
MIN_SECONDS = 1.5
MAX_SECONDS = 15
MIN_LOUDNESS = 300
BOUNDARY = "speech-roundtrip"
HEALTH_SECONDS = 5
VERDICT_RESERVE_SECONDS = 15
EXCERPT_BYTES = 500


class Answer(NamedTuple):
    status: int
    content_type: str
    body: bytes

    def __str__(self) -> str:
        excerpt = " ".join(self.body[:EXCERPT_BYTES].decode(errors="replace").split())
        return f"HTTP {self.status} {self.content_type}: {excerpt}"


def judge_wav(body: bytes) -> tuple[str, str]:
    """What the recording measures and why it is no speech; one of the two is empty.

    Args:
        body: the bytes piper answered.
    """
    try:
        with wave.open(io.BytesIO(body)) as recording:
            layout = (recording.getnchannels(), recording.getsampwidth())
            rate = recording.getframerate()
            frames = recording.readframes(recording.getnframes())
    except (wave.Error, EOFError) as error:
        return "", f"is no readable WAV: {error}"
    if layout != MONO_16_BIT:
        return "", f"has (channels, sample bytes) {layout}, not {MONO_16_BIT}"
    samples = array.array("h", frames)
    seconds = len(samples) / rate
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        return "", f"lasts {seconds:.1f} s, not {MIN_SECONDS} to {MAX_SECONDS} s"
    loudness = math.sqrt(sum(sample * sample for sample in samples) / len(samples))
    if loudness < MIN_LOUDNESS:
        return "", f"is silent, loudness {loudness:.0f} below {MIN_LOUDNESS}"
    return f"{seconds:.1f} s at {rate} Hz, loudness {loudness:.0f}", ""


def missing_words(transcript: str) -> list[str]:
    """The distinctive words of the sentence the transcript lacks.

    Args:
        transcript: the text whisper wrote.
    """
    heard = re.findall(r"[a-z]+", transcript.lower())
    return [word for word in DISTINCTIVE_WORDS if word not in heard]


def upload(wav: bytes) -> bytes:
    """The multipart body that carries the recording in the field ``file``.

    Args:
        wav: the recording.
    """
    head = (
        f"--{BOUNDARY}\r\n"
        'Content-Disposition: form-data; name="file"; filename="speech.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n"
    )
    return head.encode() + wav + f"\r\n--{BOUNDARY}--\r\n".encode()


def ask(
    address: str, path: str, timeout: float, body: bytes = b"", content_type: str = ""
) -> Answer:
    """The server's answer, status 0 with the reason as body when none came.

    Args:
        address: ``host:port`` of the server.
        path: route to ask.
        timeout: seconds to wait for the connection and for the answer.
        body: payload to POST; without one the route is read with GET.
        content_type: media type of the payload.
    """
    connection = http.client.HTTPConnection(address, timeout=timeout)
    try:
        if body:
            connection.request("POST", path, body, {"Content-Type": content_type})
        else:
            connection.request("GET", path)
        response = connection.getresponse()
        return Answer(
            response.status, response.headers.get_content_type(), response.read()
        )
    except OSError as error:
        return Answer(0, "no answer", str(error).encode())
    finally:
        connection.close()


def await_health(name: str, address: str, path: str, deadline: float) -> None:
    """Return once the server is healthy and fail the test at the deadline.

    Args:
        name: server name for the verdict.
        address: ``host:port`` of the server.
        path: its health route.
        deadline: epoch second to give up at.
    """
    while (answer := ask(address, path, HEALTH_SECONDS)).status != 200:
        if time.time() > deadline:
            sys.exit(f"[FAIL] {name} never became healthy: {answer}")
        time.sleep(HEALTH_SECONDS)
    print(f"[OK]   {name} is healthy")


def time_limit(role_timeout: str, deadline: float) -> float:
    """Seconds a request may take, at least one.

    Args:
        role_timeout: seconds the role grants its server per request.
        deadline: epoch second the probe has to give its verdict at.
    """
    return max(1.0, min(float(role_timeout), deadline - time.time()))


def main() -> None:
    deadline = float(os.environ["CLI_DEADLINE"]) - VERDICT_RESERVE_SECONDS
    piper = f"127.0.0.1:{os.environ['PIPER_PORT']}"
    whisper = urllib.parse.urlsplit(os.environ["SPEECH_URL"]).netloc

    def say(text: str) -> Answer:
        return ask(
            piper,
            os.environ["PIPER_INFERENCE_PATH"],
            time_limit(os.environ["PIPER_TIMEOUT"], deadline),
            json.dumps({"input": text}).encode(),
            "application/json",
        )

    await_health("piper", piper, os.environ["PIPER_HEALTH_PATH"], deadline)
    await_health("whisper", whisper, os.environ["SPEECH_HEALTH_PATH"], deadline)

    refusal = say("")
    if refusal.status != 400:
        sys.exit(f"[FAIL] piper did not refuse an empty input: {refusal}")
    print("[OK]   piper refuses an empty input")

    for _recording in range(RECORDINGS):
        speech = say(SENTENCE)
        if (speech.status, speech.content_type) != (200, "audio/wav"):
            sys.exit(f"[FAIL] piper answered no audio/wav: {speech}")
        measured, violation = judge_wav(speech.body)
        if violation:
            sys.exit(f"[FAIL] piper's recording {violation}")
        print(f"[OK]   piper spoke: {SENTENCE} ({measured})")

        written = ask(
            whisper,
            os.environ["SPEECH_INFERENCE_PATH"],
            time_limit(os.environ["SPEECH_TIMEOUT"], deadline),
            upload(speech.body),
            f"multipart/form-data; boundary={BOUNDARY}",
        )
        if written.status != 200:
            sys.exit(f"[FAIL] whisper answered no transcript: {written}")
        transcript = " ".join(json.loads(written.body).get("text", "").split())
        missing = missing_words(transcript)
        if not missing:
            print(f"[OK]   whisper heard: {transcript}")
            return
        print(f"[INFO] whisper did not hear {', '.join(missing)}: {written}")
    sys.exit(f"[FAIL] whisper understood none of {RECORDINGS} recordings")


if __name__ == "__main__":
    main()
