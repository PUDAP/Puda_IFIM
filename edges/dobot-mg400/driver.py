"""PUDA driver for the Dobot MG400."""

from __future__ import annotations

from dataclasses import asdict
from math import isfinite
import re
import threading
import time

import numpy as np
from puda import command, machine_state, safety, tlm_stream

from dobot_core import Dobot
from positions import DEFAULT_Z_SAFE, HOME_SLOT, HOME_WELL, get_position, go_to_configured_position, load_positions


class DobotMg400Driver:
    """Controls a Dobot MG400 directly through its dashboard, motion, and feedback TCP ports."""

    def __init__(
        self, robot_ip: str, positions_file: str, timeout: float = 10.0, bot=None,
        *, home_on_startup: bool = False,
    ):
        self._positions = load_positions(positions_file)
        if home_on_startup:
            home = get_position(self._positions, HOME_SLOT, HOME_WELL)
            if not all(map(isfinite, (home.x, home.y, home.z, home.r))):
                raise ValueError("Home/A1 coordinates must be finite")
        self._bot = bot or Dobot(robot_ip, timeout=timeout)
        self._initialized = False
        self._mode: int | None = None
        self._lock = threading.RLock()
        if home_on_startup:
            try:
                self.initialize_robot()
                self.home()
            except BaseException:
                self.shutdown()
                raise

    def _require_initialized(self) -> None:
        if not self._initialized:
            raise RuntimeError("robot is not initialized; run initialize_robot first")

    @machine_state
    def snapshot(self) -> dict:
        return {"connected": self._bot is not None, "initialized": self._initialized, "robot_mode": self._mode}

    @command
    @safety(summary="Clears errors, enables servos, selects coordinate frames, and sets robot speed.", hazards=["robot motion", "collision", "pinch"], requires="The MG400 workspace must be clear and the speed factor reviewed.", forbidden_when="Do not enable the robot while a person is inside its safeguarded workspace.", confirm=True)
    def initialize_robot(self, speed_factor: int = 10) -> dict:
        """Prepare the robot for motion using User 0 and Tool 0."""
        if not 1 <= speed_factor <= 100:
            raise ValueError("speed_factor must be between 1 and 100")
        with self._lock, self._bot.exclusive():
            replies = {
                "clear_error": self._bot.dashboard.ClearError(),
            }
            time.sleep(0.5)
            replies["enable"] = self._bot.dashboard.EnableRobot()
            time.sleep(1.0)
            replies["user"] = self._bot.dashboard.User(0)
            replies["tool"] = self._bot.dashboard.Tool(0)
            replies["speed_factor"] = self._bot.dashboard.SpeedFactor(speed_factor)
            self._initialized = True
        return replies

    @command
    @safety(summary="Enables MG400 servos.", hazards=["robot motion", "pinch"], requires="The safeguarded workspace must be clear.", forbidden_when="Do not enable while a person is inside the robot workspace.", confirm=True)
    def enable_robot(self) -> str:
        return self._bot.dashboard.EnableRobot()

    @command
    def disable_robot(self) -> str:
        """Disable MG400 servos."""
        self._initialized = False
        return self._bot.dashboard.DisableRobot()

    @command
    def clear_error(self) -> str:
        return self._bot.dashboard.ClearError()

    @command
    @safety(summary="Resets the robot controller and invalidates edge initialization state.", hazards=["loss of motion state"], requires="The robot must be stopped and recovery steps understood.", forbidden_when="Do not reset during an uncontrolled or unobserved motion.", confirm=True)
    def reset_robot(self) -> str:
        self._initialized = False
        return self._bot.dashboard.ResetRobot()

    @command
    @safety(summary="Powers on the MG400 controller.", hazards=["unexpected startup"], requires="The safeguarded workspace must be clear.", confirm=True)
    def power_on(self) -> str:
        with self._lock:
            return self._bot.dashboard.PowerOn()

    @command
    def get_robot_mode(self) -> dict:
        reply = self._bot.dashboard.RobotMode()
        match = re.search(r"\{([^}]*)\}", reply)
        if not match:
            raise RuntimeError(f"cannot parse robot mode from {reply!r}")
        self._mode = int(match.group(1))
        return {"mode": self._mode, "reply": reply}

    @command
    def set_speed_factor(self, speed: int) -> str:
        if not 1 <= speed <= 100:
            raise ValueError("speed must be between 1 and 100")
        return self._bot.dashboard.SpeedFactor(speed)

    @command
    @safety(summary="Selects a calibrated user coordinate frame.", hazards=["unexpected motion path", "collision"], requires="Verify the frame against the intended targets, including any taught poses.", confirm=True)
    def set_user_coordinate(self, index: int) -> str:
        if not 0 <= index <= 9:
            raise ValueError("user coordinate index must be between 0 and 9")
        with self._lock:
            return self._bot.dashboard.User(index)

    @command
    @safety(summary="Selects a calibrated tool coordinate frame.", hazards=["unexpected motion path", "collision"], requires="Verify the frame against the installed tool and intended targets, including any taught poses.", confirm=True)
    def set_tool_coordinate(self, index: int) -> str:
        if not 0 <= index <= 9:
            raise ValueError("tool coordinate index must be between 0 and 9")
        with self._lock:
            return self._bot.dashboard.Tool(index)

    def _set_motion_ratio(self, setter, ratio: int) -> str:
        if not 1 <= ratio <= 100:
            raise ValueError("ratio must be between 1 and 100")
        return setter(ratio)

    @command
    def set_joint_acceleration(self, ratio: int) -> str:
        return self._set_motion_ratio(self._bot.dashboard.AccJ, ratio)

    @command
    def set_linear_acceleration(self, ratio: int) -> str:
        return self._set_motion_ratio(self._bot.dashboard.AccL, ratio)

    @command
    def set_joint_speed(self, ratio: int) -> str:
        return self._set_motion_ratio(self._bot.dashboard.SpeedJ, ratio)

    @command
    def set_linear_speed(self, ratio: int) -> str:
        return self._set_motion_ratio(self._bot.dashboard.SpeedL, ratio)

    @command
    def set_smooth_transition(self, ratio: int) -> str:
        return self._set_motion_ratio(self._bot.dashboard.CP, ratio)

    @command
    def configure_motion(self, joint_acceleration: int, linear_acceleration: int, joint_speed: int, linear_speed: int, smooth_transition: int) -> dict:
        """Set motion ratios, each from 1 through 100 percent."""
        values = (joint_acceleration, linear_acceleration, joint_speed, linear_speed, smooth_transition)
        if any(not 1 <= value <= 100 for value in values):
            raise ValueError("all motion ratios must be between 1 and 100")
        return {
            "joint_acceleration": self._bot.dashboard.AccJ(joint_acceleration),
            "linear_acceleration": self._bot.dashboard.AccL(linear_acceleration),
            "joint_speed": self._bot.dashboard.SpeedJ(joint_speed),
            "linear_speed": self._bot.dashboard.SpeedL(linear_speed),
            "smooth_transition": self._bot.dashboard.CP(smooth_transition),
        }

    @command
    @safety(summary="Changes the configured end-effector payload.", hazards=["robot dynamics", "collision"], requires="Weight and inertia must match the installed end effector and sample.", forbidden_when="Do not use guessed payload values.", confirm=True)
    def set_payload(self, weight: float, inertia: float) -> str:
        return self._bot.dashboard.PayLoad(weight, inertia)

    @command
    def sync_dashboard(self) -> str:
        """Wait for queued dashboard instructions to finish."""
        return self._bot.dashboard.Sync()

    @command
    @safety(summary="Moves the MG400 in Cartesian space using joint interpolation.", hazards=["collision", "pinch", "robot motion"], requires="Robot initialization and a verified target and path.", forbidden_when="Do not move into an occupied workspace or outside the validated cell envelope.", confirm=True)
    def move_joint(self, x: float, y: float, z: float, r: float, sync: bool = True) -> dict:
        self._require_initialized()
        with self._lock:
            reply = self._bot.move.MovJ(x, y, z, r)
            sync_reply = self._bot.move.Sync() if sync else ""
        return {"reply": reply, "sync": sync_reply}

    @command
    @safety(summary="Moves the MG400 along a Cartesian line.", hazards=["collision", "pinch", "robot motion"], requires="Robot initialization and a verified target and line segment.", forbidden_when="Do not move through occupied space or outside the validated cell envelope.", confirm=True)
    def move_linear(self, x: float, y: float, z: float, r: float, sync: bool = True) -> dict:
        self._require_initialized()
        with self._lock:
            reply = self._bot.move.MovL(x, y, z, r)
            sync_reply = self._bot.move.Sync() if sync else ""
        return {"reply": reply, "sync": sync_reply}

    @command
    @safety(summary="Moves MG400 joints to explicit joint angles.", hazards=["collision", "pinch", "robot motion"], requires="Robot initialization and validated joint targets.", forbidden_when="Do not use joint targets that cross cell fixtures or singular configurations.", confirm=True)
    def move_joints(self, j1: float, j2: float, j3: float, j4: float, sync: bool = True) -> dict:
        self._require_initialized()
        reply = self._bot.move.JointMovJ(j1, j2, j3, j4)
        return {"reply": reply, "sync": self._bot.move.Sync() if sync else ""}

    @command
    @safety(summary="Moves the MG400 by a relative Cartesian joint-interpolated offset.", hazards=["collision", "pinch"], requires="Robot initialization and a verified resulting pose.", forbidden_when="Do not use relative motion without knowing the current pose.", confirm=True)
    def move_relative_joint(self, x: float, y: float, z: float, r: float, sync: bool = True) -> dict:
        self._require_initialized()
        reply = self._bot.move.RelMovJ(x, y, z, r)
        return {"reply": reply, "sync": self._bot.move.Sync() if sync else ""}

    @command
    @safety(summary="Moves the MG400 by a relative Cartesian linear offset.", hazards=["collision", "pinch"], requires="Robot initialization and a verified resulting pose and path.", forbidden_when="Do not use relative motion without knowing the current pose.", confirm=True)
    def move_relative_linear(self, x: float, y: float, z: float, r: float, sync: bool = True) -> dict:
        self._require_initialized()
        reply = self._bot.move.RelMovL(x, y, z, r)
        return {"reply": reply, "sync": self._bot.move.Sync() if sync else ""}

    @command
    def sync_motion(self) -> str:
        """Wait for queued motion instructions to finish."""
        with self._lock:
            return self._bot.move.Sync()

    @command
    def get_configured_positions(self) -> list[dict[str, str | float]]:
        """Return the taught Slot/Well poses loaded at startup."""
        return [asdict(position) for position in self._positions.values()]

    @command
    @safety(summary="Moves the MG400 to a taught position using a safe-Z approach.", hazards=["collision", "pinch", "robot motion"], requires="Robot initialization and taught coordinates validated against current fixtures.", forbidden_when="Do not use after fixture or labware changes without revalidation.", confirm=True)
    def go_to_configured_position(self, slot: str, well: str, z_safe: float = DEFAULT_Z_SAFE) -> str:
        self._require_initialized()
        position = get_position(self._positions, slot, well)
        return go_to_configured_position(self._bot, x=position.x, y=position.y, z=position.z, r=position.r, z_safe=z_safe)

    @command
    @safety(summary="Moves the MG400 to the deployment Home taught pose.", hazards=["collision", "pinch", "robot motion"], requires="Robot initialization and the Home pose validated against current fixtures.", forbidden_when="Do not use if the taught Home path is obstructed.", confirm=True)
    def home(self) -> str:
        return self.go_to_configured_position(HOME_SLOT, HOME_WELL, DEFAULT_Z_SAFE)

    @command
    @safety(summary="Changes a robot digital output, including possible vacuum tooling.", hazards=["tool actuation", "dropped sample"], requires="Output wiring and active polarity must be verified.", forbidden_when="Do not release a held sample over an unsafe area.", confirm=True)
    def set_digital_output(self, index: int, status: int, immediate: bool = False) -> str:
        if status not in (0, 1):
            raise ValueError("status must be 0 or 1")
        fn = self._bot.dashboard.DOExecute if immediate else self._bot.dashboard.DO
        return fn(index, status)

    @command
    @safety(summary="Changes a tool digital output.", hazards=["tool actuation", "dropped sample"], requires="Output wiring and active polarity must be verified.", forbidden_when="Do not actuate an unknown tool output.", confirm=True)
    def set_tool_digital_output(self, index: int, status: int, immediate: bool = False) -> str:
        if status not in (0, 1):
            raise ValueError("status must be 0 or 1")
        fn = self._bot.dashboard.ToolDOExecute if immediate else self._bot.dashboard.ToolDO
        return fn(index, status)

    @command
    @safety(summary="Changes a robot analog output voltage.", hazards=["external device actuation"], requires="Connected load and permitted voltage range must be verified.", forbidden_when="Do not drive an unknown or incompatible analog load.", confirm=True)
    def set_analog_output(self, index: int, voltage: float, immediate: bool = False) -> str:
        fn = self._bot.dashboard.AOExecute if immediate else self._bot.dashboard.AO
        return fn(index, voltage)

    @command
    def read_feedback(self) -> dict:
        feed = self._bot.feed.read_latest()
        if feed is None:
            raise RuntimeError("robot feedback stream closed")
        return {
            "robot_mode": int(feed["robot_mode"][0]),
            "enabled": bool(feed["EnableStatus"][0].item()),
            "speed_scaling": float(feed["speed_scaling"][0]),
            "tool_vector_actual": np.around(feed["tool_vector_actual"], 4).flatten().tolist(),
            "joint_angles_actual": np.around(feed["q_actual"], 4).flatten().tolist(),
        }

    @tlm_stream(interval=0.5, name="feedback")
    def feedback_stream(self) -> dict | None:
        try:
            result = self.read_feedback()
            self._mode = result["robot_mode"]
            return result
        except Exception:
            return None

    @command
    def shutdown(self) -> bool:
        self._bot.close()
        self._bot = None
        self._initialized = False
        return True




