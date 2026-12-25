"""Local speaker checks and opt-in, bounded sandbox command sessions."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import secrets
from threading import Event
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select

from vyronix.core.state import ExecutionState as State
from vyronix.db.models import VoiceAuthenticationLog
from vyronix.tools.desktop import normalize_command, parse_command, spoken_result
from vyronix.tools.permissions import ExecutionContext
from vyronix.voice.face import FaceCheck, FaceError
from vyronix.voice.wake import wake_command

if TYPE_CHECKING:
    from vyronix.core.container import ApplicationContainer

PHRASES = (
    "A fresh breeze came through the open window.",
    "I keep a blue notebook beside my computer.",
    "The train arrives at seven thirty tomorrow.",
    "Please put the spare keys on the kitchen shelf.",
    "Today I am setting up my personal voice assistant.",
)


def requested_mode(command: str) -> str | None:
    text = normalize_command(command).replace("voice-only", "voice only")
    text = re.sub(r"^let['’]s ", "", text)
    action = re.fullmatch(
        r"(?:switch|turn|enable|use|activate)(?: on| to| on to| into)? (?:the )?"
        r"(both|combined|face and voice|voice and face|voice only|voice independently|voice|"
        r"speech recognition and computer vision)"
        r"(?: mode)?",
        text,
    )
    if not action:
        return None
    return "voice" if action[1] in {"voice only", "voice independently", "voice"} else "combined"


def challenge_words() -> tuple[str, str, str]:
    return (
        secrets.choice(("green", "blue", "yellow", "purple", "red", "silver")),
        secrets.choice(("book", "cup", "pencil", "bag", "box", "phone")),
        secrets.choice(("window", "door", "chair", "table", "garden", "kitchen")),
    )


def read_profile(path: Any) -> Any:
    import numpy as np
    import win32crypt

    from vyronix.voice.engine import VoiceError, unit

    try:
        _, blob = win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)
        return unit(np.frombuffer(blob, dtype=np.float32))
    except Exception as exc:
        raise VoiceError(
            "Cannot open the voice profile. Check your Windows account or re-enroll."
        ) from exc


class VoiceSession:
    def __init__(self, core: ApplicationContainer) -> None:
        self.core = core
        self.path = core.settings.resolved_data_dir / "voice_profile.bin"
        self.engine: Any = None
        self.stop = Event()
        self.task: asyncio.Task[None] | None = None
        self.message = "Microphone off."
        self.transcript = ""
        self.face = FaceCheck(self.path.parent)
        self.pending_mode = ""
        self.expires = 0.0
        self.output_warning = ""
        self.response = ""
        self.trials = ""
        self.details = ""

    @property
    def combined(self) -> bool:
        value = self.core.vault.get_secret("biometric_mode")
        return self.face.path.exists() if value is None else value != "voice"

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def status(self) -> dict[str, Any]:
        return dict(
            busy=self.busy,
            enrolled=self.path.is_file(),
            output_warning=self.output_warning,
            response=self.response,
            trials=self.trials,
            details=self.details,
            message=self.message,
            transcript=self.transcript,
            face_enrolled=self.face.path.is_file(),
            biometric_mode="combined" if self.combined else "voice",
            voice_threshold=self.core.settings.min_speaker_confidence,
            pending_mode=self.pending_mode,
        )

    def start(self, mode: str) -> None:
        self.details = ""
        self.response = ""
        self.stop.clear()
        self.output_warning = ""
        self.message = "Loading local models..."
        self.transcript = ""
        self.pending_mode = ""
        self.task = asyncio.create_task(self.run(mode))

    def cancel(self) -> None:
        self.details = ""
        self.response = ""
        self.stop.set()
        self.pending_mode = ""
        self.transcript = ""
        self.message = "Stopped."

    def check(self) -> None:
        if self.stop.is_set() or self.core.state_manager.emergency_stopped:
            raise asyncio.CancelledError

    async def work(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        self.check()
        result = await asyncio.to_thread(fn, *args, **kwargs)
        self.check()
        return result

    def load(self) -> None:
        from vyronix.voice.engine import Engine

        if self.engine is None:
            self.engine = Engine(self.path.parent / "models")
        _ = self.engine.speaker, self.engine.whisper

    async def say(self, text: str) -> None:
        if self.output_warning:
            return
        try:
            await self.work(self.engine.speak, text, self.stop)
        except Exception as exc:
            self.check()
            logging.getLogger(__name__).warning("Voice playback failed: %s", type(exc).__name__)
            self.output_warning = (
                "Playback unavailable. Follow the on-screen prompts and check your speakers."
            )

    async def record(self, cue: str, wake: str = "") -> Any:
        loop = asyncio.get_running_loop()
        self.message = "Opening microphone..."

        def listening() -> None:
            if not self.stop.is_set():
                self.message = cue
                self.core.state_manager.transition(State.LISTENING)

        return await self.work(
            self.engine.capture,
            self.stop,
            wake=wake,
            ready=lambda: loop.call_soon_threadsafe(listening),
        )

    async def check_face(self) -> None:
        self.message = "Look at the camera. Verifying your face..."
        self.core.state_manager.transition(State.VERIFYING_IDENTITY)
        await self.work(self.face.verify, self.stop)
        self.audit("FACE_MATCH")
        self.details += "   Face matched"

    async def configure_identity(self, mode: str) -> None:
        if mode == "face_enroll":
            if self.face.path.exists() or self.combined:
                await self.check_face()
            else:
                self.set_mode("voice")
            self.message = "Look at the camera. Capturing five clear face samples..."
            samples = await self.work(self.face.capture, self.stop, 5)
            self.face.save(samples)
            self.audit("FACE_ENROLLED")
            self.message = "Face saved. Select Voice + face to enable combined verification."
        else:
            if self.combined or mode == "combined":
                await self.check_face()
            self.set_mode(mode)
            self.message = (
                "Voice and face enabled." if mode == "combined" else "Voice only enabled."
            )
            self.audit("MODE_" + mode.upper())
        await self.say(self.message)

    def set_mode(self, mode: str) -> None:
        if not getattr(self.core.vault, "is_os_backed", True):
            raise FaceError("Windows Credential Manager unavailable. Mode unchanged.")
        self.core.vault.set_secret("biometric_mode", mode)
        if (
            not getattr(self.core.vault, "is_os_backed", True)
            or self.core.vault.get_secret("biometric_mode") != mode
        ):
            raise FaceError("Could not persist the selected mode.")

    async def run(self, mode: str) -> None:
        state = self.core.state_manager
        try:
            await self.work(self.load)
            from vyronix.voice.engine import VoiceError

            try:
                if mode in {"face_enroll", "combined", "voice"}:
                    await self.configure_identity(mode)
                elif mode == "enroll":
                    if self.combined:
                        await self.check_face()
                    await self.enroll()
                elif mode in {"handsfree", "command"}:
                    await self.handsfree(single=mode == "command")
                elif mode in {"owner_trial", "other_trial"}:
                    await self.trial(mode)
                else:
                    await self.listen(mode)
            except FaceError as exc:
                self.audit("FACE_DENIED")
                self.message = str(exc)
                await self.say(self.message)
            except VoiceError as exc:
                self.message = str(exc)
                await self.say(self.message)
        except asyncio.CancelledError:
            self.message = "Stopped."
        except ImportError:
            self.message = "Install the voice extras. See docs/PHASE_2.md."
        except Exception as exc:
            logging.getLogger(__name__).warning("Voice session failed: %s", type(exc).__name__)
            self.message = f"Voice error ({type(exc).__name__}). Check devices and model files."
        finally:
            if not state.emergency_stopped:
                state.transition(State.IDLE)

    async def enroll(self) -> None:
        import win32crypt

        from vyronix.voice.engine import VoiceError, centroid

        samples = []
        for i, phrase in enumerate(PHRASES, 1):
            self.message = f"{i}/5   Wait for Speak now. {phrase}"
            await self.say(f"Phrase {i}. {phrase}. Your turn.")
            for attempt in range(2):
                try:
                    audio = await self.record(f"{i}/5   Speak now — {phrase}")
                    self.message = f"Checking sample {i} of 5..."
                    self.core.state_manager.transition(State.VERIFYING_IDENTITY)
                    sample = await self.work(self.engine.embed, audio)
                    samples.append(sample)
                    break
                except VoiceError as exc:
                    if attempt:
                        raise
                    self.message = str(exc)
                    await self.say(f"{exc} Please try this phrase again.")
        encrypted = win32crypt.CryptProtectData(
            centroid(samples).tobytes(), "VYRONIX", None, None, None, 1
        )
        temp = self.path.with_suffix(".tmp")
        try:
            temp.write_bytes(encrypted)
            read_profile(temp)
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)
        self.message = "Five samples enrolled. Microphone off."
        self.trials = ""
        self.audit("ENROLLED")
        await self.say("Your voice profile is saved. Select Test my voice to try it.")

    def audit(self, decision: str) -> None:
        self.core.audit_logger.record(
            actor="USER_UI",
            action_name="voice.session",
            risk_level=2,
            parameters={},
            execution_status=decision,
            detail="Local voice check",
        )

    async def listen(self, mode: str) -> None:
        from vyronix.voice.engine import VoiceError, is_wake

        ref = read_profile(self.path)
        if mode == "jarvis":
            await self.work(lambda: self.engine.detector)
        if mode != "test":
            cue = "Say Hey Jarvis." if mode == "jarvis" else "Say Hey Vyronix, then pause."
            wake = await self.record(cue, mode)
            self.message = "Checking wake phrase..."
            if mode != "jarvis" and not is_wake(
                await self.work(self.engine.transcribe, wake, wake=True)
            ):
                raise VoiceError("Wake phrase missed. Try Test my voice to skip the wake phrase.")
        self.message = "Wait for Speak now. Then say a full sentence."
        await self.say("Please say a full sentence." if mode == "test" else "Listening.")
        audio = await self.record(
            "Speak now — for example, Please check the CPU usage on my computer."
        )
        decision, _ = await self.verify(ref, audio)
        if decision == "MATCH":
            if self.combined:
                await self.check_face()
            await self.recognize(audio)
            return
        if decision == "UNCERTAIN":
            self.message = "Voice uncertain. Try again with a full sentence."
        else:
            self.message = (
                "Voice did not match. Try a longer sentence using the enrollment microphone."
            )
        await self.say(self.message)

    async def second_check(self, ref: Any, first: Any) -> float | None:
        from vyronix.voice.engine import VoiceError, combine_checks

        color, item, place = challenge_words()
        phrase = f"I left my {color} {item} near the {place} this morning."
        self.message = f"One more voice sample. Wait for Speak now. {phrase}"
        await self.say(f"Please repeat after me. {phrase} Your turn.")
        try:
            audio = await self.record(f"Speak now — {phrase}")
            self.core.state_manager.transition(State.VERIFYING_IDENTITY)
            self.message = "Checking both voice samples..."
            second = await self.work(self.engine.embed, audio)
            score = combine_checks(
                ref, first, second, self.core.settings.uncertain_speaker_confidence
            )
            if score is None:
                self.details += "  •  Samples did not agree."
                return None
            heard = await self.work(self.engine.transcribe, audio)
            words = re.findall("[a-z]+", heard.lower())
            if [w for w in words if w in (color, item, place)] != [color, item, place]:
                self.details += "  •  Prompt words missed."
                return None
            return score
        except VoiceError as exc:
            self.details += f"  •  {exc}"
            return None

    async def verify(self, ref: Any, audio: Any, label: str = "") -> tuple[str, float]:
        import numpy as np

        from vyronix.voice.engine import unit

        state = self.core.state_manager
        self.message = "Checking your voice against the saved profile..."
        state.transition(State.VOICE_DETECTED)
        state.transition(State.VERIFYING_IDENTITY)
        first = unit(await self.work(self.engine.embed, audio))
        score = float(np.clip(ref @ first, -1, 1))
        cfg = self.core.settings
        self.details = (
            f"Similarity {score:.3f}  •  Match threshold {cfg.min_speaker_confidence:.3f}"
        )
        if cfg.uncertain_speaker_confidence <= score < cfg.min_speaker_confidence:
            combined = await self.second_check(ref, first)
            self.check()
            if combined is not None:
                score = combined
                self.details += f"  •  Combined {score:.3f}"
        if score >= cfg.min_speaker_confidence:
            decision = "MATCH"
        elif score >= cfg.uncertain_speaker_confidence:
            decision = "UNCERTAIN"
        else:
            decision = "REJECTED"
        self.audit(decision)
        async with self.core.db.session() as session:
            session.add(
                VoiceAuthenticationLog(similarity_score=score, decision=decision, client_info=label)
            )
            await session.commit()
        self.check()
        return decision, score

    def trial_key(self) -> str:
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        cfg = self.core.settings
        return f"trial:v2:{digest}:{cfg.min_speaker_confidence}:{cfg.uncertain_speaker_confidence}:"

    async def trial(self, mode: str) -> None:
        key = self.trial_key()
        ref = read_profile(self.path)
        speaker = "Owner" if mode == "owner_trial" else "Other speaker"
        self.message = f"{speaker} trial. Wait for Speak now."
        await self.say("Please say a new sentence for three to five seconds.")
        audio = await self.record(f"{speaker} trial. Speak now for three to five seconds.")
        decision, _ = await self.verify(ref, audio, key + mode)
        await self.refresh_trials()
        self.check()
        self.message = f"{speaker} trial recorded. {decision.lower()}. No command executed."
        await self.say(self.message)

    async def refresh_trials(self) -> None:
        if not self.path.is_file():
            self.trials = ""
            return
        key = self.trial_key()
        log = VoiceAuthenticationLog
        async with self.core.db.session() as session:
            rows = (
                await session.execute(
                    select(log.client_info, log.decision, func.count())
                    .where(log.client_info.in_([key + "owner_trial", key + "other_trial"]))
                    .group_by(log.client_info, log.decision)
                )
            ).all()
        results = []
        for mode, name in [("owner_trial", "False rejects"), ("other_trial", "False accepts")]:
            total = sum(n for tag, _, n in rows if tag == key + mode)
            matches = sum(n for tag, d, n in rows if tag == key + mode and d == "MATCH")
            errors = total - matches if mode == "owner_trial" else matches
            results.append(
                f"{name} {errors}/{total} ({errors / total:.2%})" if total else f"{name} pending"
            )
        self.trials = "   |   ".join(results)

    async def handsfree(self, *, single: bool = False) -> None:
        from vyronix.voice.engine import VoiceError

        ref = read_profile(self.path)
        for _ in range(1 if single else 10):
            self.check()
            try:
                if single:
                    audio = await self.record("Speak now. Say one command, no wake name needed.")
                    command = ""
                else:
                    audio = await self.record(
                        "Listening. Try “Hey Vyronex, can you open notebook?”",
                        "vyronix",
                    )
                    self.message = "Checking wake phrase..."
                    text = await self.work(self.engine.transcribe, audio, wake=True)
                    command = wake_command(text)
                    if command is None:
                        self.details = "Wake name missed. Try “Hey computer” or use Speak command."
                        continue
                    if not command:
                        self.message = "Wait for Speak now."
                        await self.say("Listening.")
                        audio = await self.record("Speak now. Say a command.")
            except VoiceError as exc:
                self.message = f"{exc} Hands-free session ended."
                await self.say(str(exc))
                return
            self.transcript = ""
            self.response = ""
            self.details = ""
            try:
                decision, score = await self.verify(ref, audio)
            except VoiceError as exc:
                self.transcript = ""
                self.response = str(exc)
                await self.say(self.response)
                continue
            if decision != "MATCH":
                self.transcript = ""
                self.response = "Voice not verified. No action taken."
                await self.say(self.response)
                continue
            if not command:
                text = await self.work(self.engine.transcribe, audio)
                command = wake_command(text) or text
            if normalize_command(command) == "stop listening":
                self.message = "Hands-free session ended."
                self.response = self.message
                await self.say(self.message)
                return
            target = requested_mode(command)
            if target:
                if target == "combined" and not self.face.path.is_file():
                    self.message = "Enroll your face before enabling combined mode."
                    await self.say(self.message)
                    return
                self.pending_mode = target
                label = "voice and face" if target == "combined" else "voice only"
                self.message = (
                    f"Enter your four-digit PIN to switch to {label}. Then select Confirm switch."
                )
                loop = asyncio.get_running_loop()
                self.expires = loop.time() + 45
                loop.call_later(45, self.expire, self.task)
                await self.say(self.message)
                return
            if self.combined:
                await self.check_face()
            self.transcript = command
            self.response = await self.dispatch_sandbox(self.transcript, score)
            self.check()
            await self.say(self.response)
        self.message = (
            "Microphone off." if single else "Hands-free session ended after ten utterances."
        )

    async def dispatch_sandbox(self, command: str, score: float) -> str:
        from vyronix.planner import execute_plan, split_request

        commands = split_request(command)
        if len(commands) > 1:
            token = self.core.auth_manager.issue_token(
                auth_method="VOICE_BIOMETRIC", speaker_confidence=score, ttl_override=10
            )
            try:
                result = await execute_plan(self.core, commands, token, "VOICE")
            except ValueError:
                return "I could not validate every step. No steps were run."
            if result["status"] != "SUCCESS":
                return f"Workflow stopped on step {len(result['steps'])}."
            return f"Completed {len(commands)} steps in the desktop sandbox."
        try:
            name, params = parse_command(command)
        except ValueError:
            return "Unknown command. Try open Notepad or check CPU."
        if name not in {
            "system.get_time",
            "system.get_health",
            "sandbox.app",
            "sandbox.window",
            "sandbox.media",
            "network.summary",
            "security.verify_audit_integrity",
            "sandbox.audio",
            "sandbox.undo",
            "sandbox.status",
        }:
            return "Open Desktop Sandbox to review and approve this command."
        self.check()
        token = self.core.auth_manager.issue_token(
            auth_method="VOICE_BIOMETRIC", speaker_confidence=score, ttl_override=10
        )
        result = await self.core.permission_manager.authorize_and_execute(
            tool_name=name,
            raw_parameters=params,
            ctx=ExecutionContext(
                actor="VOICE", auth_token=token, client_nonce=secrets.token_hex(16)
            ),
        )
        if result.status != "SUCCESS":
            return "Command could not be completed."
        data = result.result_data
        if name == "sandbox.app":
            app = params["app"]
            state = "open" if app in data["running_apps"] else "closed"
            return f"{app.capitalize()} is {state} in the desktop sandbox."
        if name == "sandbox.undo":
            return "Sandbox file moves undone."
        if name == "sandbox.audio":
            return (
                "Sandbox muted."
                if data["muted"]
                else f"Sandbox volume is {data['volume']} percent."
            )
        return spoken_result(command, name, data)

    def expire(self, task: asyncio.Task[None] | None) -> None:
        if task is self.task and self.pending_mode:
            self.pending_mode = ""
            self.message = "PIN window expired. Mode unchanged."

    async def recognize(self, audio: Any) -> None:
        self.core.state_manager.transition(State.AUTHENTICATED)
        self.core.state_manager.transition(State.UNDERSTANDING_COMMAND)
        method = "Voice and face matched" if self.combined else "Voice matched"
        self.message = f"{method}. Transcribing..."
        self.transcript = await self.work(self.engine.transcribe, audio)
        self.message = (
            f"{method}. No action executed." if self.transcript else "No speech recognized."
        )
        await self.say(self.message)
