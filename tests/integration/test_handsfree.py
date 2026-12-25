"""Simulate spoken input without recording, playback or access to the owner's files."""

import asyncio

import httpx
import pytest

from vyronix.main import create_app
from vyronix.voice.service import VoiceSession


@pytest.fixture
def speech(container):
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    crypt = pytest.importorskip("win32crypt")
    app = create_app(container)
    voice = app.state.voice
    ref = np.eye(192, dtype="float32")[0]
    voice.path.write_bytes(crypt.CryptProtectData(ref.tobytes(), "test", None, None, None, 1))

    class Engine:
        speaker = whisper = True
        clips = []
        replies = []

        def capture(self, stop, wake="", ready=None):
            ready()
            return self.clips.pop(0)

        def transcribe(self, audio, wake=False):
            return audio[0]

        def embed(self, audio):
            score = audio[1]
            vector = np.zeros(192)
            vector[0] = score
            vector[audio[2] if len(audio) > 2 else 1] = np.sqrt(1 - score**2)
            return vector

        def speak(self, text, stop):
            self.replies.append(text)

    voice.engine = Engine()
    return app


@pytest.mark.integration
@pytest.mark.parametrize(
    "answer,expected",
    [
        ("I left my blue book near the window this morning.", True),
        ("I left my blue phone near the window this morning.", False),
    ],
)
async def test_uncertain_speech_needs_consistent_second_sample_and_phrase(
    speech, monkeypatch, answer, expected
):
    monkeypatch.setattr("vyronix.voice.service.challenge_words", lambda: ("blue", "book", "window"))
    voice = speech.state.voice
    profile = voice.path.read_bytes()
    voice.engine.clips.extend([("Original command", 0.718), (answer, 0.74, 2)])
    voice.start("test")
    await asyncio.wait_for(voice.task, 5)
    assert voice.transcript == ("Original command" if expected else "")
    assert not voice.status()["pending_mode"]
    assert ("Combined" if expected else "Prompt words missed") in voice.details
    assert voice.path.read_bytes() == profile


@pytest.mark.integration
async def test_spoken_requests_answer_the_actual_question(speech, container):
    voice = speech.state.voice
    voice.engine.clips.extend(
        [
            ("hey vyronex can you open notebook", 0.93),
            ("Hey Vyronix, what apps are open?", 0.93),
            ("Hey computer, what is my battery percentage?", 0.93),
            ("Hey, Vyronex. What time is it?", 0.93),
            ("Hey Vyronix, please close Note Pad.", 0.93),
            ("Aniket can you open notebook.", 0.93),
            ("Hey Vyronex, stop listening.", 0.93),
        ]
    )
    voice.start("handsfree")
    await asyncio.wait_for(voice.task, 5)
    replies = voice.engine.replies
    assert replies[0] == "Notepad is open in the desktop sandbox."
    assert "notepad" in replies[1]
    assert "battery" in replies[2].lower() and "CPU" not in replies[2]
    assert replies[3].startswith("It's ")
    assert "closed" in replies[4]
    assert replies[5] == replies[0]
    assert container.registry.get("sandbox.status").handler()["running_apps"] == ["notepad"]
    assert not voice.engine.clips


@pytest.mark.integration
async def test_direct_command_still_verifies_and_rejects_chained_actions(speech, container):
    voice = speech.state.voice
    for command, score in [
        ("Can you open notebook?", 0.2),
        ("Open notebook and start paint", 0.95),
        ("Can you please open notebook?", 0.95),
    ]:
        voice.engine.clips.append((command, score))
        voice.start("command")
        await asyncio.wait_for(voice.task, 5)
    assert "Voice not verified" in voice.engine.replies[0]
    assert "Unknown command" in voice.engine.replies[1]
    assert voice.response == "Notepad is open in the desktop sandbox."
    assert container.registry.get("sandbox.status").handler()["running_apps"] == ["notepad"]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("score", "expected"),
    [(0.499, "REJECTED"), (0.549, "UNCERTAIN"), (0.55, "MATCH"), (0.77, "MATCH")],
)
async def test_local_voice_cutoff(speech, container, score, expected):
    from vyronix.voice.service import read_profile

    voice = speech.state.voice
    container.settings.min_speaker_confidence = 0.55
    container.settings.uncertain_speaker_confidence = 0.50
    if expected == "UNCERTAIN":
        voice.engine.clips.append(("no match", 0.1))
    decision, _ = await voice.verify(read_profile(voice.path), ("check cpu", score))
    assert decision == expected


@pytest.mark.integration
async def test_handsfree_checks_every_command(speech, container):
    voice = speech.state.voice
    voice.engine.clips.extend(
        [
            ("open paint", 1),
            ("Hey Vyronix, open Calculator.", 0.3),
            ("Hey Vyronix, open Paint", 0.7),
            ("wrong speaker", 0.2),
            ("Hey Vyronix, open Notepad!", 0.9),
            ("Hey Vyronix.", 1),
            ("Check CPU.", 0.9),
            ("Hey Vyronix, organize Downloads.", 1),
            ("Hey Vyronix, stop listening.", 1),
        ]
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=speech), base_url="http://localhost"
    ) as client:
        path = "/api/v1/voice/handsfree"
        assert (await client.post(path)).status_code == 401
        client.headers["X-Vyronix-Token"] = container.local_api_token
        assert (await client.post(path)).raise_for_status().json()["busy"]
        await asyncio.wait_for(voice.task, 5)
    assert not voice.engine.clips
    assert voice.engine.replies.count("Voice not verified. No action taken.") == 2
    assert any("CPU usage is" in s for s in voice.engine.replies)
    assert any("approve" in s for s in voice.engine.replies)
    assert voice.message == "Hands-free session ended."
    status = container.registry.get("sandbox.status").handler()
    assert status["running_apps"] == ["notepad"]
    assert not status["can_undo"]
    assert not await container.approval_manager.list_pending()
    assert not voice.pending_mode


@pytest.mark.integration
async def test_labelled_trials_isolated_by_profile(speech, container):
    voice = speech.state.voice
    for mode, score in [
        ("owner_trial", 0.7),
        ("owner_trial", 1),
        ("other_trial", 1),
        ("other_trial", 0),
    ]:
        voice.engine.clips.append(("Hey Vyronix, open Paint", score))
        if score == 0.7:
            voice.engine.clips.append(("wrong speaker", 0.2))
        voice.start(mode)
        await asyncio.wait_for(voice.task, 5)
        assert not voice.transcript and not voice.pending_mode
    assert not container.registry.get("sandbox.status").handler()["running_apps"]
    fresh = VoiceSession(container)
    await fresh.refresh_trials()
    assert fresh.trials == "False rejects 1/2 (50.00%)   |   False accepts 1/2 (50.00%)"
    fresh.path.write_bytes(b"different test profile")
    await fresh.refresh_trials()
    assert "1/2" not in fresh.trials


@pytest.mark.integration
async def test_face_enrollment_voice_switch_and_two_factor_commands(speech, container, monkeypatch):
    np = pytest.importorskip("numpy")
    voice = speech.state.voice
    container.pin_manager.set_pin("0123")
    captures = []
    face = np.eye(128, dtype=np.float32)[0]

    def capture(stop, count):
        captures.append(count)
        return [face] * count

    monkeypatch.setattr(voice.face, "capture", capture)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=speech),
        headers={"X-Vyronix-Token": container.local_api_token},
        base_url="http://localhost",
    ) as client:

        async def run(mode, pin=None, status=200):
            r = await client.post("/api/v1/voice/" + mode, json={"pin": pin} if pin else None)
            assert r.status_code == status
            if status == 200:
                await asyncio.wait_for(voice.task, 5)

        await run("face_enroll", status=400)
        await run("face_enroll", "abcd", 400)
        await run("face_enroll", "9999", 403)
        assert not captures
        await run("face_enroll", "0123")
        assert captures == [5] and not voice.combined
        assert face.tobytes() not in voice.face.path.read_bytes()
        speech.state.voice.engine.clips.append(("Hey Vyronex switch on both mode", 1))
        await run("command")
        assert voice.pending_mode == "combined" and not voice.combined
        await run("confirm_mode", "0000", 403)
        assert captures == [5] and not voice.combined
        await run("confirm_mode", "0123")
        assert voice.combined and VoiceSession(container).combined
        assert captures == [5, 3]
        await run("confirm_mode", "0123", 409)
        voice.engine.clips.append(("open paint", 0.3))
        await run("command")
        assert captures == [5, 3]
        voice.engine.clips.append(("open paint", 1))
        await run("command")
        assert "Paint is open" in voice.response
        face = np.eye(128, dtype=np.float32)[1]
        voice.engine.clips.append(("close paint", 1))
        await run("command")
        assert "did not match" in voice.message
        assert container.registry.get("sandbox.status").handler()["running_apps"] == ["paint"]
        await run("voice", "0123")
        assert voice.combined
        face = np.eye(128, dtype=np.float32)[0]
        voice.engine.clips.append(("switch to voice only mode", 1))
        await run("command")
        assert voice.pending_mode == "voice"
        voice.expire(voice.task)
        await run("confirm_mode", "0123", 409)
        assert voice.combined
        voice.engine.clips.append(("switch to voice only mode", 1))
        await run("command")
        await run("confirm_mode", "0123")
        assert not VoiceSession(container).combined
        count = len(captures)
        voice.engine.clips.append(("close paint", 1))
        await run("command")
        assert len(captures) == count and "Paint is closed" in voice.response
