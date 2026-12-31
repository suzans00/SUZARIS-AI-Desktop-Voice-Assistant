"""End-to-end speech with the real models: a synthetic voice talks to the real listener.

Run with: pytest -m voice
"""

import asyncio
import io
import wave

import numpy as np
import pytest
from test_voice import Host

from suzaris.voice.listener import Listener
from suzaris.voice.models import download_voice
from suzaris.voice.stt import Transcriber, VoiceDetector
from suzaris.voice.tts import LocalEngine

pytestmark = pytest.mark.voice


@pytest.fixture(scope="module")
def models():
    transcriber = Transcriber()
    transcriber.load("base.en")
    voices = ["en_GB-alan-medium", "en_US-amy-medium"]
    for voice in voices:
        download_voice(voice)
    return transcriber, VoiceDetector(), LocalEngine(), voices


async def microphone(engine, voice, text):
    """Speech at 16 kHz with silence around it and a little room noise."""
    audio = await engine.synthesize(text, voice, 1.0)
    with wave.open(io.BytesIO(audio.data)) as wav:
        rate, pcm = wav.getframerate(), np.frombuffer(wav.readframes(wav.getnframes()), "<i2").astype(float)
    count = int(len(pcm) * 16000 / rate)
    speech = np.interp(np.linspace(0, len(pcm) - 1, count), np.arange(len(pcm)), pcm) * 0.6
    padded = np.concatenate([np.zeros(12000), speech, np.zeros(20000)])
    return (padded + np.random.default_rng(1).normal(0, 60, len(padded))).astype("<i2").tobytes()


async def say(models, text, voice, host=None, window=False):
    transcriber, detector, engine, voices = models
    host = host or Host()
    listener = Listener(host, transcriber, detector)
    if window:
        listener.open_window(30)
    await listener.feed(await microphone(engine, voices[voice], text))
    while listener._finals:
        await asyncio.gather(*listener._finals)
    return host


@pytest.mark.parametrize("voice", [0, 1])
@pytest.mark.parametrize("text,word", [
    ("Hey Suzaris, open Google Chrome.", "chrome"), ("Hey Suzaris, find my latest PDF.", "pdf"),
    ("Hey Suzaris, what is the current time?", "time"), ("Hey Suzaris, create a new folder on my desktop.", "folder"),
])
async def test_wake_phrase_and_command(models, text, word, voice):
    host = await say(models, text, voice)
    assert len(host.commands) == 1 and word in host.commands[0].lower() and "suzaris" not in host.commands[0].lower()


@pytest.mark.parametrize("voice", [0, 1])
async def test_ordinary_talk_is_ignored(models, voice):
    for text in ("Hey Susan, are you free for lunch today?", "I think the meeting went really well."):
        assert not (await say(models, text, voice)).commands


async def test_wake_phrase_alone_opens_the_microphone(models):
    host = await say(models, "Hey Suzaris.", 0)
    assert "listening" in host.events and not host.commands


async def test_spoken_yes(models):
    host = Host()
    host.confirming = True
    assert (await say(models, "Yes, go ahead.", 1, host)).answers == [True]
