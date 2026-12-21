import logging
import re
import select
import socket
import threading
import time
from typing import Optional, Union

import numpy as np

logger = logging.getLogger(__name__)

# Port Feedback: binary packet structure for real-time state (port 30004)
# Official MG400 4-axis format from Dobot-Arm/TCP-IP-4Axis-Python
MyType = np.dtype([
    ('len', np.int16,),
    ('Reserve', np.int16, (3,)),
    ('digital_input_bits', np.int64,),
    ('digital_outputs', np.int64,),
    ('robot_mode', np.int64,),
    ('controller_timer', np.int64,),
    ('run_time', np.int64,),
    ('test_value', np.int64,),
    ('safety_mode', np.float64,),
    ('speed_scaling', np.float64,),
    ('linear_momentum_norm', np.float64,),
    ('v_main', np.float64,),
    ('v_robot', np.float64,),
    ('i_robot', np.float64,),
    ('program_state', np.float64,),
    ('safety_status', np.float64,),
    ('tool_accelerometer_values', np.float64, (3,)),
    ('elbow_position', np.float64, (3,)),
    ('elbow_velocity', np.float64, (3,)),
    ('q_target', np.float64, (6,)),
    ('qd_target', np.float64, (6,)),
    ('qdd_target', np.float64, (6,)),
    ('i_target', np.float64, (6,)),
    ('m_target', np.float64, (6,)),
    ('q_actual', np.float64, (6,)),
    ('qd_actual', np.float64, (6,)),
    ('i_actual', np.float64, (6,)),
    ('i_control', np.float64, (6,)),
    ('tool_vector_actual', np.float64, (6,)),
    ('TCP_speed_actual', np.float64, (6,)),
    ('TCP_force', np.float64, (6,)),
    ('Tool_vector_target', np.float64, (6,)),
    ('TCP_speed_target', np.float64, (6,)),
    ('motor_temperatures', np.float64, (6,)),
    ('joint_modes', np.float64, (6,)),
    ('v_actual', np.float64, (6,)),
    ('handtype', np.int8, (4,)),
    ('userCoordinate', np.int8, (1,)),
    ('toolCoordinate', np.int8, (1,)),
    ('isRunQueuedCmd', np.int8, (1,)),
    ('isPauseCmdFlag', np.int8, (1,)),
    ('velocityRatio', np.int8, (1,)),
    ('accelerationRatio', np.int8, (1,)),
    ('jerkRatio', np.int8, (1,)),
    ('xyzVelocityRatio', np.int8, (1,)),
    ('rVelocityRatio', np.int8, (1,)),
    ('xyzAccelerationRatio', np.int8, (1,)),
    ('rAccelerationRatio', np.int8, (1,)),
    ('xyzJerkRatio', np.int8, (1,)),
    ('rJerkRatio', np.int8, (1,)),
    ('BrakeStatus', np.int8, (1,)),
    ('EnableStatus', np.int8, (1,)),
    ('DragStatus', np.int8, (1,)),
    ('RunningStatus', np.int8, (1,)),
    ('ErrorStatus', np.int8, (1,)),
    ('JogStatus', np.int8, (1,)),
    ('RobotType', np.int8, (1,)),
    ('DragButtonSignal', np.int8, (1,)),
    ('EnableButtonSignal', np.int8, (1,)),
    ('RecordButtonSignal', np.int8, (1,)),
    ('ReappearButtonSignal', np.int8, (1,)),
    ('JawButtonSignal', np.int8, (1,)),
    ('SixForceOnline', np.int8, (1,)),
    ('Reserve2', np.int8, (82,)),
    ('m_actual', np.float64, (6,)),
    ('load', np.float64, (1,)),
    ('centerX', np.float64, (1,)),
    ('centerY', np.float64, (1,)),
    ('centerZ', np.float64, (1,)),
    ('user', np.float64, (6,)),
    ('tool', np.float64, (6,)),
    ('traceIndex', np.int64,),
    ('SixForceValue', np.int64, (6,)),
    ('TargetQuaternion', np.float64, (4,)),
    ('ActualQuaternion', np.float64, (4,)),
    ('Reserve3', np.int8, (24,)),
])

DASHBOARD_PORT = 29999
MOVE_PORT = 30003
FEED_PORT = 30004
DEFAULT_TIMEOUT = 10.0
KEEPALIVE_IDLE_SECONDS = 30


def _enable_keepalive(sock: socket.socket) -> None:
    """Probe idle TCP connections without sending controller commands."""
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, KEEPALIVE_IDLE_SECONDS)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class DobotError(Exception):
    """Base exception for Dobot communication errors."""


class DobotCommandError(DobotError):
    """Raised when the robot returns a non-zero error code."""

    def __init__(self, error_id: int, reply: str):
        self.error_id = error_id
        self.reply = reply
        super().__init__(f"Dobot command error {error_id}: {reply}")


def _check_reply(reply: str) -> None:
    """Raise if the reply has a missing/invalid or non-zero leading ErrorID."""
    parts = reply.split(",", 1)
    if not parts or not parts[0].strip():
        raise DobotError(f"Malformed Dobot reply (empty ErrorID): {reply!r}")
    try:
        error_id = int(parts[0].strip())
    except ValueError as exc:
        raise DobotError(f"Malformed Dobot reply (non-numeric ErrorID): {reply!r}") from exc
    if error_id != 0:
        raise DobotCommandError(error_id, reply)


# ---------------------------------------------------------------------------
# Dashboard (port 29999) — control / configuration commands
# ---------------------------------------------------------------------------

class _TextChannel:
    """One outstanding command per connection. Only explicit probes can recover."""

    def __init__(self, ip: str, port: int, timeout: float):
        self.ip, self.port, self._timeout = ip, port, timeout
        self._lock = threading.RLock()
        self._socket: Optional[socket.socket] = None
        self._recv_buf = b""
        self._closed = False
        self._last_reply = time.monotonic()
        self.reconnects = 0
        self.uncertain = False
        self._connect()

    def _connect(self):
        sock = socket.create_connection((self.ip, self.port), self._timeout)
        try:
            _enable_keepalive(sock)
        except OSError:
            sock.close()
            raise
        self._socket = sock
        self._last_reply = time.monotonic()
        logger.info("Connected %s:%d (reconnects=%d)", self.ip, self.port, self.reconnects)

    def _discard(self, reason):
        sock, self._socket = self._socket, None
        self._recv_buf = b""
        if sock is not None:
            logger.warning("Dropping %s:%d after %.2fs since last reply/connect: %s",
                           self.ip, self.port, time.monotonic() - self._last_reply, reason)
            sock.close()

    @property
    def connected(self) -> bool:
        # Never peek into a transaction that is waiting for its own reply.
        if not self._lock.acquire(blocking=False):
            return self._socket is not None
        try:
            sock = self._socket
            if sock is None:
                return False
            try:
                readable, _, exceptional = select.select([sock], [], [sock], 0)
                if exceptional or readable:
                    # A quiescent request/reply channel should have no pending data.
                    data = sock.recv(1, socket.MSG_PEEK) if readable else None
                    self._discard("unexpected idle data" if data else "idle EOF or reset")
            except (OSError, ValueError) as exc:
                self._discard(exc)
            return self._socket is not None
        finally:
            self._lock.release()

    def recover_idle(self):
        """Replace a known dead idle channel without sending a command."""
        with self._lock:
            if not self._closed and not self.uncertain and not self.connected:
                self.reconnects += 1
                self._connect()

    def close(self):
        with self._lock:
            self._closed = True
            if self._socket is not None:
                self._socket.close()
                self._socket = None
            self._recv_buf = b""

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def _send_command(self, cmd: str, *, probe: bool = False) -> str:
        with self._lock:
            if self._closed or (self._socket is None and not probe):
                raise DobotError(f"Port {self.port} disconnected; verify state before continuing")
            # Only a read or a pre-motion barrier can be repeated. Never repeat
            # an output, motion, enable, or the Sync following a motion.
            for attempt in range(2):
                if self._socket is None:
                    self.reconnects += 1
                    self._connect()
                try:
                    reply = self._exchange(cmd)
                    self._last_reply = time.monotonic()
                    return reply
                except DobotCommandError:
                    raise
                except (OSError, UnicodeError, DobotError) as exc:
                    self._discard(exc)
                    if probe and not attempt and isinstance(exc, OSError) and not isinstance(exc, TimeoutError):
                        continue
                    if not probe:
                        self.uncertain = True
                    raise DobotError(f"{cmd} outcome unknown ({exc}); port {self.port} closed, "
                                     "no action replayed. Verify state before continuing.") from exc

    def _reply_timeout(self, cmd: str) -> float:
        return max(self._timeout, 30.0) if cmd == "EnableRobot()" else self._timeout

    def _exchange(self, cmd: str) -> str:
        sock = self._socket
        timeout = self._reply_timeout(cmd)
        deadline = time.monotonic() + timeout
        sock.settimeout(timeout)
        sock.sendall(cmd.encode("utf-8"))
        while b";" not in self._recv_buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("command reply deadline exceeded")
            sock.settimeout(remaining)
            chunk = sock.recv(1024)
            if not chunk:
                raise ConnectionError("peer closed connection")
            self._recv_buf += chunk
        frame, tail = self._recv_buf.split(b";", 1)
        self._recv_buf = b""
        reply = frame.decode("utf-8").strip()
        echo = re.fullmatch(r"-?\d+,\s*\{[^{}]*\},\s*(\w+)\(.*\)", reply)
        if tail.strip() or not echo or echo[1].lower() != cmd.split("(")[0].lower():
            raise DobotError(f"unexpected command reply {reply!r}")
        sock.settimeout(self._timeout)
        _check_reply(reply)
        return reply


class DobotDashboard(_TextChannel):
    """Dashboard command interface for Dobot MG400 (port 29999)."""

    def __init__(self, ip: str, port: int = DASHBOARD_PORT, timeout: float = DEFAULT_TIMEOUT):
        super().__init__(ip, port, timeout)

    def GetErrorID(self) -> str:
        return self._send_command("GetErrorID()", probe=True)

    # ------ Lifecycle ------

    def EnableRobot(self) -> str:
        return self._send_command("EnableRobot()")

    def DisableRobot(self) -> str:
        return self._send_command("DisableRobot()")

    def ClearError(self) -> str:
        return self._send_command("ClearError()")

    def ResetRobot(self) -> str:
        return self._send_command("ResetRobot()")

    def PowerOn(self) -> str:
        logger.info("Sending PowerOn(); robot may take ~10 s to enable.")
        return self._send_command("PowerOn()")

    # ------ Configuration ------

    def SpeedFactor(self, speed: int) -> str:
        """Set the global speed ratio (1–100)."""
        return self._send_command(f"SpeedFactor({speed:d})")

    def User(self, index: int) -> str:
        """Select the calibrated user coordinate system."""
        return self._send_command(f"User({index:d})")

    def Tool(self, index: int) -> str:
        """Select the calibrated tool coordinate system."""
        return self._send_command(f"Tool({index:d})")

    def RobotMode(self) -> str:
        """
        Query current robot operating mode.
        Reply format: ``'0,{5},RobotMode();'`` where the braced value is the mode.
        """
        return self._send_command("RobotMode()", probe=True)

    def GetPose(self) -> tuple[float, float, float, float]:
        """
        Query the current Cartesian pose in the global user and tool frames.
        Reply format: ``'0,{x,y,z,r},GetPose();'``. Returns ``(x, y, z, r)``.

        Immediate command: call ``Sync()`` on the move port first, or the pose
        may be taken mid-motion.
        """
        reply = self._send_command("GetPose()", probe=True)
        match = re.search(r"\{([^}]*)\}", reply)
        values = match.group(1).split(",") if match else []
        if len(values) < 4:
            raise DobotError(f"Malformed GetPose reply: {reply!r}")
        try:
            x, y, z, r = (float(v) for v in values[:4])
        except ValueError as exc:
            raise DobotError(f"Malformed GetPose reply: {reply!r}") from exc
        return x, y, z, r

    def PayLoad(self, weight: float, inertia: float) -> str:
        return self._send_command(f"PayLoad({weight:f},{inertia:f})")

    # ------ Digital / Analog IO (vacuum on DO1) ------

    def DO(self, index: int, status: int) -> str:
        """Set digital output (queued). index: 1–24, status: 0 or 1. Vacuum is DO1."""
        return self._send_command(f"DO({index:d},{status:d})")

    def DOExecute(self, index: int, status: int) -> str:
        """Set digital output (immediate). index: 1–24, status: 0 or 1. Vacuum is DO1."""
        return self._send_command(f"DOExecute({index:d},{status:d})")

    def ToolDO(self, index: int, status: int) -> str:
        """Set tool digital output (queued). index: 1–2, status: 0 or 1."""
        return self._send_command(f"ToolDO({index:d},{status:d})")

    def ToolDOExecute(self, index: int, status: int) -> str:
        """Set tool digital output (immediate). index: 1–2, status: 0 or 1."""
        return self._send_command(f"ToolDOExecute({index:d},{status:d})")

    def AO(self, index: int, val: float) -> str:
        """Set analog output (queued). index: 1–2, val: 0–10 V."""
        return self._send_command(f"AO({index:d},{val:f})")

    def AOExecute(self, index: int, val: float) -> str:
        """Set analog output (immediate). index: 1–2, val: 0–10 V."""
        return self._send_command(f"AOExecute({index:d},{val:f})")

    # ------ Motion parameters ------

    def AccJ(self, speed: int) -> str:
        """Set joint acceleration ratio (1–100). For MovJ/JointMovJ commands."""
        return self._send_command(f"AccJ({speed:d})")

    def AccL(self, speed: int) -> str:
        """Set Cartesian acceleration ratio (1–100). For MovL commands."""
        return self._send_command(f"AccL({speed:d})")

    def SpeedJ(self, speed: int) -> str:
        """Set joint speed ratio (1–100). For MovJ/JointMovJ commands."""
        return self._send_command(f"SpeedJ({speed:d})")

    def SpeedL(self, speed: int) -> str:
        """Set Cartesian speed ratio (1–100). For MovL commands."""
        return self._send_command(f"SpeedL({speed:d})")

    def Arch(self, index: int) -> str:
        """Set the Jump gate parameter index (0–9)."""
        return self._send_command(f"Arch({index:d})")

    def CP(self, ratio: int) -> str:
        """Set smooth transition ratio (1–100)."""
        return self._send_command(f"CP({ratio:d})")

    def LimZ(self, value: int) -> str:
        """Set the maximum lifting height for door-type parameters."""
        return self._send_command(f"LimZ({value:d})")

    def SetArmOrientation(self, r: int, d: int, n: int, cfg: int) -> str:
        """
        Set arm orientation.
        r: forward(1)/backward(-1), d: up-elbow(1)/down-elbow(-1),
        n: wrist-no-flip(1)/flip(-1), cfg: 6th-axis angle identifier.
        """
        return self._send_command(f"SetArmOrientation({r:d},{d:d},{n:d},{cfg:d})")

    # ------ Scripts ------

    def RunScript(self, project_name: str) -> str:
        return self._send_command(f"RunScript({project_name})")

    def StopScript(self) -> str:
        return self._send_command("StopScript()")

    def PauseScript(self) -> str:
        return self._send_command("PauseScript()")

    def ContinueScript(self) -> str:
        return self._send_command("ContinueScript()")

    # ------ Modbus registers ------

    def GetHoldRegs(self, device_id: int, addr: int, count: int, data_type: str) -> str:
        """
        Read holding registers.
        device_id: 0–4, addr: 3095–4095, count: 1–16,
        data_type: "U16" | "U32" | "F32" | "F64".
        """
        return self._send_command(
            f"GetHoldRegs({device_id:d},{addr:d},{count:d},{data_type})"
        )

    def SetHoldRegs(
        self,
        device_id: int,
        addr: int,
        count: int,
        table: Union[int, float, list, tuple],
        data_type: str,
    ) -> str:
        """
        Write holding registers.
        device_id: 0–4, addr: 3095–4095, count: 1–16,
        table: single value or list of values,
        data_type: "U16" | "U32" | "F32" | "F64".
        """
        if isinstance(table, (list, tuple)):
            table_str = ",".join(str(v) for v in table)
        else:
            table_str = str(table)
        return self._send_command(
            f"SetHoldRegs({device_id:d},{addr:d},{count:d},{table_str},{data_type})"
        )

    # ------ Sync ------

    def Sync(self) -> str:
        """Block until all queued dashboard commands have finished."""
        return self._send_command("Sync()")


# ---------------------------------------------------------------------------
# Move (port 30003) — motion commands
# ---------------------------------------------------------------------------

class DobotMove(_TextChannel):
    """
    Motion command interface for Dobot MG400 (port 30003).
    MG400 is 4-axis: commands use (x, y, z, r) or (j1, j2, j3, j4).
    All public methods are thread-safe.
    """

    def __init__(self, ip: str, port: int = MOVE_PORT, timeout: float = DEFAULT_TIMEOUT):
        self._pending = False
        super().__init__(ip, port, timeout)

    def _reply_timeout(self, cmd: str) -> float:
        # A completion Sync waits for physical travel, unlike an idle probe.
        if cmd == "Sync()" and self._pending:
            return max(self._timeout, 30.0)
        return super()._reply_timeout(cmd)

    def _discard(self, reason):
        if self._pending:
            self.uncertain = True
        super()._discard(reason)

    def _send_command(self, cmd: str, *, probe: bool = False) -> str:
        with self._lock:
            # sync=False leaves a move outstanding across driver calls. Its
            # completion barrier must stay on the original connection.
            if self.uncertain:
                raise DobotError("Motion outcome unknown; verify before reinitializing")
            reply = super()._send_command(cmd, probe=probe and not self._pending)
            self._pending = cmd != "Sync()"
            return reply

    def acknowledge_idle(self):
        """Called only after explicit initialization verifies enabled and idle."""
        with self._lock:
            self._pending = self.uncertain = False

    def preflight_sync(self) -> str:
        """Probe an idle motion channel before issuing any move."""
        return self._send_command("Sync()", probe=True)

    @staticmethod
    def _build_cmd(name: str, *args, dynParams: tuple = ()) -> str:
        parts = [f"{v:f}" for v in args]
        parts.extend(str(p) for p in dynParams)
        return f"{name}({','.join(parts)})"

    def MovJ(self, x: float, y: float, z: float, r: float, *dynParams) -> str:
        """Joint motion (point-to-point) — 4-axis: x, y, z, r."""
        return self._send_command(self._build_cmd("MovJ", x, y, z, r, dynParams=dynParams))

    def MovL(self, x: float, y: float, z: float, r: float, *dynParams) -> str:
        """Linear motion — 4-axis: x, y, z, r."""
        return self._send_command(self._build_cmd("MovL", x, y, z, r, dynParams=dynParams))

    def JointMovJ(self, j1: float, j2: float, j3: float, j4: float, *dynParams) -> str:
        """Joint-space motion — 4 joints: j1, j2, j3, j4."""
        return self._send_command(self._build_cmd("JointMovJ", j1, j2, j3, j4, dynParams=dynParams))

    def RelMovJ(self, x: float, y: float, z: float, r: float, *dynParams) -> str:
        """Relative offset motion (point-to-point) — 4-axis."""
        return self._send_command(self._build_cmd("RelMovJ", x, y, z, r, dynParams=dynParams))

    def RelMovL(self, x: float, y: float, z: float, r: float, *dynParams) -> str:
        """Relative offset motion (linear) — 4-axis."""
        return self._send_command(self._build_cmd("RelMovL", x, y, z, r, dynParams=dynParams))

    def RelMovLUser(
        self,
        offset_x: float,
        offset_y: float,
        offset_z: float,
        offset_r: float,
        user: int,
        *dynParams,
    ) -> str:
        """Relative linear motion along user coordinate system ``user`` (V1.5.6+)."""
        return self._send_command(
            self._build_cmd(
                "RelMovLUser",
                offset_x,
                offset_y,
                offset_z,
                offset_r,
                dynParams=(f"{user:d}", *dynParams),
            )
        )

    def MovLIO(self, x: float, y: float, z: float, r: float, *dynParams) -> str:
        """Linear motion with parallel digital output."""
        return self._send_command(self._build_cmd("MovLIO", x, y, z, r, dynParams=dynParams))

    def MovJIO(self, x: float, y: float, z: float, r: float, *dynParams) -> str:
        """Point-to-point motion with parallel digital output."""
        return self._send_command(self._build_cmd("MovJIO", x, y, z, r, dynParams=dynParams))

    def Sync(self) -> str:
        """Block until all queued motion commands have finished."""
        return self._send_command("Sync()")


# ---------------------------------------------------------------------------
# Feed (port 30004) — real-time binary feedback
# ---------------------------------------------------------------------------

class DobotFeed:
    """
    Real-time feedback reader for Dobot MG400 (port 30004).
    The controller pushes 1440-byte binary packets every 8 ms.
    This is a receive-only connection.  All public methods are thread-safe.
    """

    PACKET_SIZE = 1440
    FEED_MAGIC = 0x123456789ABCDEF
    # How many byte-slides to attempt when seeking packet alignment.
    MAX_RESYNC_SLIDES = 1440

    def __init__(self, ip: str, port: int = FEED_PORT, timeout: float = DEFAULT_TIMEOUT):
        self.ip = ip
        self.port = port
        self._lock = threading.RLock()
        self._timeout = timeout
        self._closed = False
        self.reconnects = 0
        self._socket = None
        self._connect()

    def _connect(self):
        sock = socket.create_connection((self.ip, self.port), self._timeout)
        try:
            _enable_keepalive(sock)
        except OSError:
            sock.close()
            raise
        self._socket = sock
        logger.info("Feedback connected to %s:%d (reconnects=%d)", self.ip, self.port, self.reconnects)

    @property
    def connected(self):
        return self._socket is not None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def close(self):
        with self._lock:
            self._closed = True
            if self._socket is not None:
                try:
                    self._socket.close()
                finally:
                    self._socket = None
                    logger.debug("Feed socket closed for %s:%d", self.ip, self.port)

    def _recv_exact(self, nbytes: int) -> Optional[bytes]:
        """Read exactly ``nbytes`` from the socket, or ``None`` on clean EOF."""
        buf = b""
        while len(buf) < nbytes:
            chunk = self._socket.recv(nbytes - len(buf))
            if not chunk:
                logger.error(
                    "Feed socket closed before full read (%d/%d bytes)",
                    len(buf), nbytes,
                )
                return None
            buf += chunk
        return buf

    def _parse_packet(self, raw: bytes) -> Optional[np.ndarray]:
        """Parse one packet, sliding a byte at a time until the magic matches.

        Caller must hold ``_lock``. Returns ``None`` if the socket closes
        during resync.
        """
        for slide in range(self.MAX_RESYNC_SLIDES + 1):
            feed_info = np.frombuffer(raw, dtype=MyType)
            magic = int(feed_info["test_value"][0])
            if magic == self.FEED_MAGIC:
                if slide:
                    logger.info(
                        "Feed stream resynchronized after sliding %d byte(s)",
                        slide,
                    )
                return feed_info

            if slide == 0:
                logger.warning(
                    "Feed packet test_value mismatch (0x%x); attempting resync",
                    magic,
                )
            # Drop one byte and pull one more to slide the window.
            nxt = self._recv_exact(1)
            if nxt is None:
                return None
            raw = raw[1:] + nxt

        raise DobotError(
            f"Feed stream desynchronized: could not find magic "
            f"0x{self.FEED_MAGIC:x} within {self.MAX_RESYNC_SLIDES} slides"
        )

    def read_once(self) -> Optional[np.ndarray]:
        """
        Read one complete 1440-byte feedback packet and return parsed numpy record.

        Returns the next queued packet, which can be older than the arm's
        current pose. Use :meth:`read_latest` for the newest frame.

        Returns ``None`` if the socket closes prematurely.
        Raises :class:`DobotError` if the stream cannot be resynchronized to a
        packet with the expected ``test_value`` magic.
        """
        with self._lock:
            if self._socket is None:
                raise DobotError("Feed not connected")

            raw = self._recv_exact(self.PACKET_SIZE)
            if raw is None:
                return None
            return self._parse_packet(raw)

    def read_latest(self) -> np.ndarray:
        """Discard incomplete streams. The next poll starts with a new frame."""
        with self._lock:
            if self._closed:
                raise DobotError("Feedback explicitly closed")
            if self._socket is None:
                self.reconnects += 1
                self._connect()
            try:
                frame = self._read_latest()
                if frame is None:
                    raise DobotError("Feedback stream ended")
                return frame
            except (DobotError, OSError):
                sock, self._socket = self._socket, None
                sock.close()
                raise

    def _read_latest(self) -> Optional[np.ndarray]:
        """Return the newest feedback packet, discarding any queued older ones.

        Blocks until one packet arrives, then drains the socket without
        blocking and keeps the last complete frame. ``tool_vector_actual``
        on that frame is the current TCP: X, Y, Z, R, then two unused zeros.

        Returns ``None`` if the socket closes prematurely.
        Raises :class:`DobotError` if the stream cannot be resynchronized to a
        packet with the expected ``test_value`` magic.
        """
        with self._lock:
            if self._socket is None:
                raise DobotError("Feed not connected")

            latest = self._recv_exact(self.PACKET_SIZE)
            if latest is None:
                return None

            previous = self._socket.gettimeout()
            self._socket.settimeout(0.0)
            try:
                while True:
                    try:
                        chunk = self._socket.recv(self.PACKET_SIZE)
                    except (BlockingIOError, socket.timeout, TimeoutError):
                        break
                    if not chunk:
                        return None
                    if len(chunk) < self.PACKET_SIZE:
                        self._socket.settimeout(previous)
                        rest = self._recv_exact(self.PACKET_SIZE - len(chunk))
                        self._socket.settimeout(0.0)
                        if rest is None:
                            return None
                        latest = chunk + rest
                        continue
                    latest = chunk
            finally:
                self._socket.settimeout(previous)

            return self._parse_packet(latest)


# ---------------------------------------------------------------------------
# Unified wrapper
# ---------------------------------------------------------------------------

class Dobot:
    """
    Wrapper for Dobot MG400 combining three TCP connections:
      - .dashboard (port 29999): control/config commands (text send/recv)
      - .move      (port 30003): motion commands (text send/recv)
      - .feed      (port 30004): real-time state stream (binary 1440-byte packets)

    Use :meth:`exclusive` to serialize multi-step sequences across sockets
    (e.g. ClearError → Enable → configure) against concurrent callers.
    """

    def __init__(
        self,
        ip: str,
        dashboard_port: int = DASHBOARD_PORT,
        move_port: int = MOVE_PORT,
        feed_port: int = FEED_PORT,
        timeout: float = DEFAULT_TIMEOUT,
    ):
        self.ip = ip
        self._sequence_lock = threading.RLock()
        self.dashboard: Optional[DobotDashboard] = None
        self.move: Optional[DobotMove] = None
        self.feed: Optional[DobotFeed] = None
        try:
            self.dashboard = DobotDashboard(ip, dashboard_port, timeout)
            self.move = DobotMove(ip, move_port, timeout)
            self.feed = DobotFeed(ip, feed_port, timeout)
        except Exception:
            self.close()
            raise
        logger.info(
            "Dobot MG400 wrapper initialized for %s (dashboard=%d, move=%d, feed=%d)",
            ip, dashboard_port, move_port, feed_port,
        )

    def exclusive(self):
        """Context manager that holds the cross-socket sequence lock."""
        return self._sequence_lock

    def close(self):
        """Close all three socket connections."""
        with self._sequence_lock:
            for attr in ("dashboard", "move", "feed"):
                conn = getattr(self, attr, None)
                if conn is not None:
                    conn.close()
            logger.debug("Dobot wrapper closed for %s", self.ip)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


