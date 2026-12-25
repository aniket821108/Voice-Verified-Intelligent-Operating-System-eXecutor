"""Exercise the voice control plane without any actual recording or playback."""

import asyncio
from threading import Event

import httpx
import pytest

from vyronix.main import create_app


@pytest.mark.integration
async def test_voice_controls_require_authorization_and_stop(container, monkeypatch):
    app = create_app(container)
    voice = app.state.voice
    container.pin_manager.set_pin("1234")
    started = Event()

    def blocked_load():
        started.set()
        voice.stop.wait(3)

    monkeypatch.setattr(voice, "load", blocked_load)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost"
    ) as client:
        path = "/api/v1/voice/"
        assert (await client.get(path + "status")).status_code == 401
        assert (await client.post(path + "enroll")).status_code == 401
        client.headers["X-Vyronix-Token"] = container.local_api_token
        assert (await client.post("/api/v1/auth/pin", json={"pin": "0000"})).status_code == 403
        assert (await client.post(path + "jarvis")).status_code == 409
        assert (await client.post(path + "confirm_mode", json={"pin": "1234"})).status_code == 409
        assert (await client.post(path + "enroll", json={"pin": "9999"})).status_code == 403
        assert not started.is_set()
        assert (await client.post(path + "enroll", json={"pin": "1234"})).json()["busy"]
        assert await asyncio.to_thread(started.wait, 2)
        assert (await client.post(path + "enroll", json={"pin": "1234"})).status_code == 409
        (
            await client.post("/api/v1/security/emergency-stop", json={"reason": "test"})
        ).raise_for_status()
        await asyncio.wait_for(voice.task, 2)
        assert not voice.path.exists()
        assert container.state_manager.state.value == "CANCELLED"
        assert (await client.post(path + "enroll", json={"pin": "1234"})).status_code == 409


@pytest.mark.integration
async def test_enrollment_match_reject_and_no_pin_override(container):
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    pytest.importorskip("win32crypt")
    app = create_app(container)
    voice = app.state.voice
    container.pin_manager.set_pin("1234")

    class FakeEngine:
        speaker = whisper = synthesizer = detector = True
        count = 0
        score = 1.0
        commands = 0

        def capture(self, stop, wake="", ready=None):
            ready()
            return wake or "private command"

        def embed(self, audio):
            self.count += 1
            v = np.zeros(192, dtype=np.float32)
            v[0] = self.score
            v[self.count] = 0.01 if self.count <= 5 else np.sqrt(1 - self.score**2)
            return v

        def transcribe(self, audio, wake=False):
            if wake:
                return "Hey Vyronix!"
            self.commands += 1
            return audio

        def speak(self, text, stop):
            pass

    engine = FakeEngine()
    voice.engine = engine
    states = []
    container.state_manager.add_callback(lambda e: states.append(e.state.value))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        headers={"X-Vyronix-Token": container.local_api_token},
        base_url="http://localhost",
    ) as client:

        async def run(mode):
            result = await client.post("/api/v1/voice/" + mode, json={"pin": "1234"})
            assert result.raise_for_status().json()["busy"]
            await asyncio.wait_for(voice.task, 5)
            return voice.status()

        assert (await run("enroll"))["enrolled"]
        assert voice.path.stat().st_size > 192 * 4
        assert (await run("vyronix"))["transcript"] == "private command"
        assert "LISTENING" in states and "AUTHENTICATED" in states
        engine.score = 0.3
        assert "did not match" in (await run("jarvis"))["message"]
        engine.score = 0.7
        assert "uncertain" in (await run("vyronix"))["message"]
        assert (await client.post("/api/v1/voice/pin", json={"pin": "1234"})).status_code == 422
        assert not (await run("jarvis"))["transcript"]
        assert engine.commands == 1
        # Reopen the saved profile with a fresh service and broken speakers.
        from vyronix.voice.service import VoiceSession

        profile = voice.path.read_bytes()
        app.state.voice = voice = VoiceSession(container)
        voice.engine = engine
        engine.score = 1.0

        def unavailable(text, stop):
            raise OSError("No speakers")

        def direct(stop, wake="", ready=None):
            assert not wake
            ready()
            return "private command"

        engine.capture = direct
        engine.speak = unavailable
        result = await run("test")
        assert "Playback unavailable" in result["output_warning"]
        assert result["transcript"] == "private command"
        engine.score = 0.3
        assert not (await run("test"))["transcript"]
        assert engine.commands == 2
        assert voice.path.read_bytes() == profile
        assert "private command" not in container.settings.resolved_audit_log_path.read_text()
