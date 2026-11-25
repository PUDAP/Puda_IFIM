from __future__ import annotations

from loaderforce_core.models.loader_models import LoaderState
from loaderforce_core.services.loader_service import LoaderService


class LoaderController:
    def __init__(self, service: LoaderService) -> None:
        self._service = service
        self._state = LoaderState()

    @property
    def state(self) -> LoaderState:
        return self._state

    def connect(self) -> None:
        try:
            self._service.connect()
            self._state = LoaderState(connection_status="connected")
        except Exception as exc:
            self._state = LoaderState(connection_status="disconnected", last_error=str(exc))
            raise

    def disconnect(self) -> None:
        self._service.disconnect()
        self._state = LoaderState(connection_status="disconnected")

    def home(self) -> str:
        return self._run_motion(lambda: self._service.home_x(), is_homed=True)

    def set_absolute_mode(self) -> str:
        return self._run_motion(self._service.set_absolute_mode, motion_mode="absolute")

    def set_relative_mode(self) -> str:
        return self._run_motion(self._service.set_relative_mode, motion_mode="relative")

    def move_absolute(self, x_mm: float) -> str:
        return self._run_motion(lambda: self._service.move_absolute(x_mm), motion_mode="absolute")

    def move_relative(self, delta_x_mm: float) -> str:
        return self._run_motion(lambda: self._service.move_relative(delta_x_mm), motion_mode="relative")

    def push_controlled(self, target_x_mm: float, feedrate: float) -> str:
        return self._run_motion(
            lambda: self._service.push_controlled(target_x_mm, feedrate),
            motion_mode="absolute",
        )

    def _run_motion(self, fn, *, motion_mode: str | None = None, is_homed: bool | None = None) -> str:
        self._state = LoaderState(
            connection_status=self._state.connection_status,
            is_busy=True,
            is_homed=self._state.is_homed,
            motion_mode=self._state.motion_mode,
            last_response=self._state.last_response,
            last_error="",
        )
        try:
            response = fn()
            self._state = LoaderState(
                connection_status="connected" if self._service.is_connected else "disconnected",
                is_busy=False,
                is_homed=self._state.is_homed if is_homed is None else is_homed,
                motion_mode=self._state.motion_mode if motion_mode is None else motion_mode,
                last_response=response,
                last_error="",
            )
            return response
        except Exception as exc:
            self._state = LoaderState(
                connection_status="connected" if self._service.is_connected else "disconnected",
                is_busy=False,
                is_homed=self._state.is_homed,
                motion_mode=self._state.motion_mode,
                last_response=self._state.last_response,
                last_error=str(exc),
            )
            raise


