import asyncio

import numpy as np
import pytest

from suzaris.voice.listener import NO, STOP, YES, Listener, plain
from suzaris.voice.tts import SentenceSplitter, speakable
from suzaris.voice.wake import match_wake


@pytest.mark.parametrize("heard,rest", [
    ("Hey Suzaris, open Google Chrome.", "open Google Chrome"), ("Hey, Susaris!", ""),
    ("Hey Sousais, find my latest PDF.", "find my latest PDF"), ("Hey, Souss Aris, what time is it?", "what time is it"),
    ("Suzaris, stop.", "stop"), ("OK Suzaris what's up", "what's up"), ("Hey Sue Zaris open notepad", "open notepad"),
])
def test_wake_phrase(heard, rest):
    assert match_wake(heard) == (True, rest)


@pytest.mark.parametrize("heard", ["Hey Susan, are you free?", "Hey Siri, set a timer", "The bizarre issue is open",
                                   "I told Suzaris about it", "Hey, sisters", "", "Hey there everyone",
                                   "Hey Susie, is it raining"])
def test_ordinary_talk_does_not_wake(heard):
    assert match_wake(heard)[0] is False


def test_yes_and_no_must_be_the_whole_answer():
    assert YES.match(plain("Yes, please.")) and YES.match(plain("Go ahead!"))
    assert not YES.match(plain("Yes but not that one"))
    assert NO.match(plain("No.")) and NO.match(plain("Don't do it")) and STOP.match(plain("Stop talking."))


def test_sentences_stream_out_whole():
    splitter = SentenceSplitter()
    out = splitter.feed("Dr. Rai called. It costs 3.5") + splitter.feed(" dollars. Next") + splitter.flush()
    assert out == ["Dr. Rai called.", "It costs 3.5 dollars.", "Next"]


def test_speech_text_is_cleaned():
    assert speakable("**Hi** see [docs](https://a.com/x) at https://www.b.com/y 🎉") == "Hi see docs at b.com"
    assert "code on screen" in speakable("Try:\n```py\nprint(1)\n```")


class Host:
    def __init__(self):
        self.speaking = self.confirming = False
        self.events, self.commands, self.answers, self.stops = [], [], [], 0
        self.spoken = ""

    async def voice_event(self, kind, **data):
        self.events.append(kind)

    async def voice_command(self, text):
        self.commands.append(text)

    async def voice_confirm(self, approved):
        self.answers.append(approved)

    async def voice_stop(self):
        self.stops += 1

    def spoken_recently(self):
        return self.spoken


class Loud:
    """Treats loud audio as speech, so the listener's logic can be tested alone."""

    def probability(self, window):
        return 1.0 if np.abs(window[-1536:]).max() > 0.1 else 0.0


class Says:
    def __init__(self, text):
        self.text = text

    def transcribe(self, samples, language="en", quick=False):
        return self.text


async def hear(host, text, *, open_window=False, barge_in=True, wake=True):
    listener = Listener(host, Says(text), Loud())
    listener.barge_in, listener.wake_enabled = barge_in, wake
    if open_window:
        listener.open_window(8)
    loud, quiet = np.full(16000, 8000, "<i2").tobytes(), np.zeros(16000, "<i2").tobytes()
    await listener.feed(quiet[:6000] + loud + quiet)
    while listener._finals:
        await asyncio.gather(*listener._finals)
    return host


async def test_command_after_wake_phrase():
    assert (await hear(Host(), "Hey Suzaris, open Chrome.")).commands == ["open Chrome"]


async def test_background_talk_is_ignored():
    host = await hear(Host(), "Let's order dinner.")
    assert not host.commands and not host.events


async def test_wake_phrase_can_be_turned_off():
    assert not (await hear(Host(), "Hey Suzaris, open Chrome.", wake=False)).commands


async def test_open_window_needs_no_wake_phrase():
    assert (await hear(Host(), "And tomorrow?", open_window=True)).commands == ["And tomorrow?"]


async def test_interrupting_with_a_new_request():
    host = Host()
    host.speaking, host.spoken = True, "The weather today is sunny."
    await hear(host, "Actually, open Notepad")
    assert host.events[0] == "duck" and host.stops == 1 and host.commands == ["Actually, open Notepad"]


async def test_its_own_echo_does_not_interrupt():
    host = Host()
    host.speaking, host.spoken = True, "The weather today is sunny."
    await hear(host, "weather today is sunny")
    assert host.events == ["duck", "resume"] and not host.stops and not host.commands


async def test_stop_only_stops():
    host = Host()
    host.speaking = True
    await hear(host, "Stop.")
    assert host.stops == 1 and not host.commands


async def test_spoken_approval():
    host = Host()
    host.confirming = True
    assert (await hear(host, "Yes, go ahead")).answers == [True]


async def test_unclear_or_overlapping_yes_never_approves():
    host = Host()
    host.confirming = True
    assert not (await hear(host, "Yes but wait a second")).answers
    host.speaking = True
    assert not (await hear(host, "Yes")).answers
