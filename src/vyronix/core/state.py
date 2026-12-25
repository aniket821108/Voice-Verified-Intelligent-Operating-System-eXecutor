"""Runtime execution state machine and emergency stop coordination."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class ExecutionState(StrEnum):
    """Canonical UI and orchestrator execution states from the architecture blueprint."""

    IDLE = "IDLE"
    LISTENING = "LISTENING"
    VOICE_DETECTED = "VOICE_DETECTED"
    VERIFYING_IDENTITY = "VERIFYING_IDENTITY"
    AUTHENTICATED = "AUTHENTICATED"
    UNDERSTANDING_COMMAND = "UNDERSTANDING_COMMAND"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class StateEvent:
    """Broadcast payload emitted when execution state or emergency status changes."""

    state: ExecutionState
    emergency_stopped: bool
    message: str
    timestamp: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "emergency_stopped": self.emergency_stopped,
            "message": self.message,
            "timestamp": self.timestamp,
        }


class RuntimeStateManager:
    """Manages VYRONIX execution state, emergency stop lock, and live event listeners."""

    def __init__(self) -> None:
        self._state = ExecutionState.IDLE
        self._emergency_stopped = False
        self._last_message = "System initialized."
        self._queues: set[asyncio.Queue[StateEvent]] = set()
        self._callbacks: list[Callable[[StateEvent], None]] = []

    @property
    def state(self) -> ExecutionState:
        return self._state

    @property
    def emergency_stopped(self) -> bool:
        return self._emergency_stopped

    def current_event(self) -> StateEvent:
        return StateEvent(
            state=self._state,
            emergency_stopped=self._emergency_stopped,
            message=self._last_message,
            timestamp=datetime.now(UTC).isoformat(),
        )

    def transition(self, new_state: ExecutionState, message: str = "") -> StateEvent:
        """Transition execution state and notify listeners."""
        if self._emergency_stopped:
            return self.current_event()
        self._state = new_state
        self._last_message = message or f"State transitioned to {new_state.value}"
        event = self.current_event()
        self._broadcast(event)
        return event

    def trigger_emergency_stop(
        self, reason: str = "Emergency stop activated by user."
    ) -> StateEvent:
        """Activate global kill switch blocking Level 2+ operations until reset."""
        self._emergency_stopped = True
        self._state = ExecutionState.CANCELLED
        self._last_message = reason
        event = self.current_event()
        self._broadcast(event)
        return event

    def reset_emergency_stop(self) -> StateEvent:
        """Clear emergency stop lock and return to IDLE."""
        self._emergency_stopped = False
        self._state = ExecutionState.IDLE
        self._last_message = "Emergency stop cleared. System ready."
        event = self.current_event()
        self._broadcast(event)
        return event

    def subscribe_queue(self) -> asyncio.Queue[StateEvent]:
        queue: asyncio.Queue[StateEvent] = asyncio.Queue(maxsize=64)
        self._queues.add(queue)
        return queue

    def unsubscribe_queue(self, queue: asyncio.Queue[StateEvent]) -> None:
        self._queues.discard(queue)

    def add_callback(self, callback: Callable[[StateEvent], None]) -> None:
        self._callbacks.append(callback)

    def _broadcast(self, event: StateEvent) -> None:
        for cb in self._callbacks:
            cb(event)
        for queue in list(self._queues):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass
