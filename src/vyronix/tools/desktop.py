"""Phase 3 desktop simulation. State is local to one backend, with no OS mutators."""

import re
from datetime import datetime
from pathlib import PureWindowsPath
from typing import Annotated, Any, Literal

from pydantic import Field, StrictBool

from vyronix.tools.registry import RiskTier, ToolRegistry

GROUPS = {
    "Documents": ".txt .doc .docx .pdf .csv .xlsx .pptx",
    "Pictures": ".png .jpg .jpeg .gif .webp",
    "Archives": ".zip .7z .tar .gz",
    "Music": ".mp3 .wav .flac",
    "Videos": ".mp4 .mkv .mov",
}
EXTENSIONS = {ext: group for group, extensions in GROUPS.items() for ext in extensions.split()}
App = Literal["notepad", "calculator", "paint", "editor", "service", "browser"]
Percent = Annotated[int, Field(strict=True, ge=0, le=100)]


def plan_downloads(files: set[str]) -> dict[str, str]:
    """Plan top-level moves only, preserving existing names case-insensitively."""
    occupied = {name.casefold() for name in files}
    moves = {}
    for name in sorted(files, key=str.casefold):
        path = PureWindowsPath(name)
        group = EXTENSIONS.get(path.suffix.lower())
        if not group or path.name != name or name.startswith(".") or ":" in name:
            continue
        if group.casefold() in occupied:
            continue
        target = f"{group}/{name}"
        index = 1
        while target.casefold() in occupied:
            target = f"{group}/{path.stem} ({index}){path.suffix}"
            index += 1
        occupied.add(target.casefold())
        moves[name] = target
    return moves


class DesktopSandbox:
    def __init__(self) -> None:
        self.files = {
            "Budget.pdf",
            "Documents/budget.pdf",
            "Sunset.JPG",
            "Music.mp3",
            "Archive.zip",
            "Setup.exe",
            "partial.crdownload",
        }
        self.history: dict[str, str] = {}
        self.apps: set[str] = set()
        self.minimized: set[str] = set()
        self.playback = "paused"
        self.volume = 50
        self.muted = False
        self.power = "awake"

    def snapshot(self) -> dict[str, Any]:
        return {
            "simulation": True,
            "minimized": sorted(self.minimized),
            "playback": self.playback,
            "downloads": sorted(self.files),
            "running_apps": sorted(self.apps),
            "volume": self.volume,
            "muted": self.muted,
            "power": self.power,
            "can_undo": bool(self.history),
        }

    def preview(self) -> dict[str, str]:
        return plan_downloads(self.files)

    def organize(self, moves: dict[str, str]) -> dict[str, Any]:
        if not moves or moves != self.preview():
            raise ValueError("The file plan is stale or invalid. Preview again.")
        self.files = (self.files - moves.keys()) | set(moves.values())
        self.history = moves.copy()
        return self.snapshot()

    def undo(self) -> dict[str, Any]:
        if not self.history or not set(self.history.values()) <= self.files:
            raise ValueError("No intact move batch to undo.")
        if self.files.intersection(self.history):
            raise ValueError("Undo would replace a file.")
        self.files = (self.files - set(self.history.values())) | set(self.history)
        self.history.clear()
        return self.snapshot()

    def application(self, app: App, action: Literal["open", "close"]) -> dict[str, Any]:
        self.minimized.discard(app)
        if action == "open":
            self.apps.add(app)
        else:
            self.apps.discard(app)
        return self.snapshot()

    def window(self, app: App, action: Literal["minimize", "restore"]) -> dict[str, Any]:
        if app not in self.apps:
            raise ValueError("Open the sandbox app first.")
        if action == "minimize":
            self.minimized.add(app)
        else:
            self.minimized.discard(app)
        return self.snapshot()

    def media(self, action: Literal["play", "pause"]) -> dict[str, Any]:
        self.playback = "playing" if action == "play" else "paused"
        return self.snapshot()

    def audio(
        self, volume: Percent | None = None, muted: StrictBool | None = None
    ) -> dict[str, Any]:
        if volume is not None:
            self.volume = volume
        if muted is not None:
            self.muted = muted
        return self.snapshot()

    def set_power(self, state: Literal["asleep", "awake"]) -> dict[str, Any]:
        self.power = state
        return self.snapshot()


def register_desktop_sandbox(registry: ToolRegistry) -> None:
    desktop = DesktopSandbox()
    for name, handler, level, description in [
        ("status", desktop.snapshot, RiskTier.LEVEL_1, "List simulated files, apps and hardware."),
        ("preview", desktop.preview, RiskTier.LEVEL_1, "Preview simulated Downloads moves."),
        ("organize", desktop.organize, RiskTier.LEVEL_3, "Apply only the simulated moves shown."),
        ("undo", desktop.undo, RiskTier.LEVEL_2, "Undo the last simulated Downloads batch."),
        ("app", desktop.application, RiskTier.LEVEL_2, "Open or close a simulated application."),
        ("media", desktop.media, RiskTier.LEVEL_2, "Change simulated playback."),
        ("window", desktop.window, RiskTier.LEVEL_2, "Minimize or restore a simulated window."),
        ("audio", desktop.audio, RiskTier.LEVEL_2, "Change simulated volume or mute."),
        ("power", desktop.set_power, RiskTier.LEVEL_3, "Change simulated sleep state."),
    ]:
        registry.register(
            handler,
            name=f"sandbox.{name}",
            description=description,
            category="desktop sandbox",
            risk_level=level,
            reversible=True,
        )


def normalize_command(text: str) -> str:
    command = " ".join(text.casefold().replace("’", "'").split()).rstrip(".?!")
    command = re.sub(r"^(?:please[, ]+)?(?:(?:can|could|would) you )?(?:please[, ]+)?", "", command)
    command = re.sub(r"[, ]+please$", "", command)
    command = re.sub(r"\bc[. ]+p[. ]+u\b\.?", "cpu", command)
    command = re.sub(r"\br[. ]+a[. ]+m\b\.?", "ram", command)
    command = re.sub(r"\bnote ?(?:pad|book)\b", "notepad", command)
    return command


def parse_command(text: str) -> tuple[str, dict[str, Any]]:
    """Accept only complete commands. Never forward arbitrary text or paths."""
    command = normalize_command(text)
    if command in {"network summary", "check network"}:
        return "network.summary", {}
    if command == "verify audit":
        return "security.verify_audit_integrity", {}
    question = re.sub(
        r"^(?:tell me |show me |give me )?(?:what is |what's |what |check |show |tell |get |read )?"
        r"(?:the |my )?(?:current )?",
        "",
        command,
    )
    question = re.sub(r" (?:on my computer|right now|at the moment)$", "", question)
    if question in {
        "time",
        "date",
        "time is it",
        "time now",
        "today's date",
        "date today",
        "day is it",
        "day is it today",
        "time and date",
        "date and time",
    }:
        return "system.get_time", {}
    if re.fullmatch(
        r"(?:cpu|ram|memory|battery|disk|storage|system|cpu and memory)"
        r"(?: usage| utilization| level| percentage| status| health| space| left)?",
        question,
    ) or re.fullmatch(
        r"how much (?:ram|memory|disk space|storage|battery|cpu) "
        r"(?:is free|is left|is available|am i using|is being used|do i have left)",
        question,
    ):
        return "system.get_health", {}
    if command in {
        "organize downloads",
        "organise downloads",
        "organize my downloads",
        "organize my downloads folder",
    }:
        return "sandbox.organize", {}
    if command in {
        "show status",
        "list downloads",
        "list apps",
        "what apps are open",
        "which apps are running",
        "what's in my downloads",
        "list running apps",
    }:
        return "sandbox.status", {}
    if command == "undo organize":
        return "sandbox.undo", {}
    if command in {"sleep", "wake"}:
        return "sandbox.power", {"state": "awake" if command == "wake" else "asleep"}
    if command in {"mute", "unmute"}:
        return "sandbox.audio", {"muted": command == "mute"}
    if command in {"play media", "pause media"}:
        return "sandbox.media", {"action": command.split()[0]}
    app = re.fullmatch(
        r"(open|minimize|restore|"
        r"launch|start|close) (?:the )?(notepad|calculator|paint|editor|service|browser)(?: app)?",
        command,
    )
    if app and app[1] in {"minimize", "restore"}:
        return "sandbox.window", {"action": app[1], "app": app[2]}
    if app:
        return "sandbox.app", {"action": "close" if app[1] == "close" else "open", "app": app[2]}
    volume = re.fullmatch(r"set (?:the )?volume (?:to )?([0-9]{1,3})(?: ?%| percent)?", command)
    if volume and int(volume[1]) <= 100:
        return "sandbox.audio", {"volume": int(volume[1])}
    raise ValueError("Unknown command. Use one of the examples above.")


def spoken_result(command: str, name: str, data: dict[str, Any]) -> str:
    """Answer the requested question using only the executed tool's result."""
    text = normalize_command(command)
    if name == "network.summary":
        return f"Found {len(data['active_interfaces'])} active network interfaces."
    if name == "security.verify_audit_integrity":
        return "Audit chain verified." if data["valid"] else "Audit verification failed."
    if name == "sandbox.media":
        return f"Simulated playback is {data['playback']}."
    if name == "sandbox.window":
        return "Sandbox window updated."
    if name == "system.get_time":
        now = datetime.fromisoformat(data["local_iso"])
        parts = []
        if "date" in text or "day" in text:
            parts.append(f"Today is {now:%A, %B} {now.day}, {now.year}.")
        if "time" in text:
            parts.append(f"It's {now.strftime('%I:%M %p').lstrip('0')}.")
        return " ".join(parts)
    if name == "system.get_health":
        if "battery" in text:
            if data["battery_percent"] is None:
                return "Windows did not report a battery level."
            power = "Plugged in." if data["power_plugged"] else "Running on battery."
            return f"Battery is at {data['battery_percent']:g} percent. {power}"
        if "disk" in text or "storage" in text:
            return f"The project drive has {data['disk_free_gb']} gigabytes free."
        if "ram" in text or ("memory" in text and "cpu" not in text):
            used, total = data["memory_used_gb"], data["memory_total_gb"]
            if re.search("free|left|available", text):
                return f"About {total - used:.1f} gigabytes of memory are available."
            return f"Memory usage is {data['memory_percent']} percent, {used} of {total} gigabytes."
        answer = f"CPU usage is {data['cpu_percent']} percent."
        if "system" in text or "memory" in text:
            answer += f" Memory usage is {data['memory_percent']} percent."
        return answer
    if name == "sandbox.status":
        if "apps" in text:
            apps = ", ".join(data["running_apps"])
            return f"Open sandbox apps: {apps}." if apps else "No sandbox apps are open."
        if "downloads" in text:
            return "Sandbox downloads: " + ", ".join(data["downloads"]) + "."
    return f"Sandbox has {len(data['running_apps'])} open apps and {len(data['downloads'])} files."
