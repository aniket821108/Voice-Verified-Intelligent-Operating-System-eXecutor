"""Match only an explicit wake name at the beginning of an utterance."""

import re


def wake_command(text: str) -> str | None:
    """A recognized name alone requests a prompt. Ignore unaddressed speech."""
    wake = re.fullmatch(
        r"(?:(?:hey|hi|hello)[\s,!.:-]+"
        r"(?:v[yi]ron[ -]?(?:[ie](?:x|cs|ks)|x)|computer|jarvis|aniket)"
        r"|aniket)\b[\s,.!?:-]*(.*)",
        " ".join(text.split()),
        re.IGNORECASE,
    )
    return wake[1].strip() if wake else None
