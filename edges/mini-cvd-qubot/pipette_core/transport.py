"""rLine serial protocol transport for the Qubot end effector.

Message Format (from rLine Manual Section 5.3):
    <PRE><ADR><CODE><DATA><LRC><POST>
    
    - PRE: SOH (0x01) for commands
    - ADR: Single digit address (1-9)  
    - CODE: 2 uppercase characters
    - DATA: Optional data string
    - LRC: Longitudinal Redundancy Check (XOR with MSB set to 0x80-0xFF)
    - POST: CR (0x0D)

Example command frame (RZ to address 1 with LRC):
    0x01 0x31 0x52 0x5A 0xB9 0x0D
    <SOH> '1'  'R'  'Z'  <LRC> <CR>

Response format:
    <TAB><code><data><lrc><CR>
    - TAB: 0x09
    - code: lowercase version of command
    - data: response data
    - lrc: always included in responses
    - CR: 0x0D
"""
from __future__ import annotations

import serial


class RLineTransport:
    """Low-level rLine serial protocol transport.
    
    Handles frame building, LRC calculation, and serial communication.
    """
    
    # Protocol constants
    SOH =0x01  # Start of Header (command prefix)
    TAB = 0x09  # Tab (response prefix)
    CR = 0x0D   # Carriage Return (message terminator)
    
    def __init__(self, port: str, baudrate: int, address: str, enable_lrc: bool, timeout: float) -> None:
        """Initialize rLine transport.
        
        Args:
            port: Serial port (e.g., "COM8")
            baudrate: Baud rate (typically 9600)
            address: Device address as single digit string (1-9)
            enable_lrc: Whether to enable LRC checksum validation
            timeout: Serial read timeout in seconds
        """
        self._port = port
        self._baudrate = baudrate
        self._address = address
        self._enable_lrc = enable_lrc
        self._timeout = timeout
        self._serial: serial.Serial | None = None
    
    @property
    def is_connected(self) -> bool:
        """Check if transport is connected."""
        return self._serial is not None and self._serial.is_open
    
    def connect(self) -> None:
        """Open serial connection."""
        if self.is_connected:
            return
        self._serial = serial.Serial(
            port=self._port,
            baudrate=self._baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=self._timeout,
        )
        self._serial.reset_input_buffer()
        self._serial.reset_output_buffer()
    
    def disconnect(self) -> None:
        """Close serial connection."""
        if self._serial and self._serial.is_open:
            self._serial.close()
        self._serial = None
    
    def send_command(self, code: str, data: str = "") -> str:
        """Send rLine command and return response.
        
        Args:
            code: 2-character uppercase command code (e.g., "RZ", "RI", "DS")
            data: Optional data string (e.g., "40" for RI40)
            
        Returns:
            Response string (lowercase command + data, e.g., "ok", "ds0", "dp123")
            
        Raises:
            RuntimeError: If not connected
            TimeoutError: If no response received
        """
        if not self.is_connected or self._serial is None:
            raise RuntimeError("rLine transport not connected")
        
        # Build command frame
        frame = self._build_command_frame(code, data)
        
        # Send command
        self._serial.write(frame)
        
        # Read response (terminated by CR)
        response_bytes = self._serial.read_until(bytes([self.CR]))
        
        if not response_bytes:
            raise TimeoutError(f"No response received for command {code}{data}")
        
        # Parse response
        command, response_data = self.parse_response(response_bytes)
        
        return command + response_data
    
    def _build_command_frame(self, code: str, data: str) -> bytes:
        """Build rLine command frame.
        
        Frame format: <SOH><ADR><CODE><DATA><LRC><CR>
        
        Args:
            code: 2-character uppercase command
            data: Optional data string
            
        Returns:
            Complete frame as bytes
        """
        # Build payload (everything after SOH, before LRC)
        payload = self._address + code + data
        payload_bytes = payload.encode("ascii")
        
        # Calculate LRC if enabled
        if self._enable_lrc:
            lrc = self._calculate_lrc(payload_bytes)
            frame = bytes([self.SOH]) + payload_bytes + bytes([lrc, self.CR])
        else:
            # Field script shows placeholder character in LRC position
            # Use a placeholder byte (will be ignored if LRC disabled on device)
            frame = bytes([self.SOH]) + payload_bytes + b'\xBA' + bytes([self.CR])
        
        return frame
    
    @staticmethod
    def _calculate_lrc(payload: bytes) -> int:
        """Calculate LRC checksum for payload.
        
        LRC = XOR of all payload bytes, with MSB set (0x80-0xFF range).
        
        Example from manual: "1RZ"
            LRC = '1' XOR 'R' XOR 'Z' OR 0x80
                = 0x31 XOR 0x52 XOR 0x5A OR 0x80
                = 0x39 OR 0x80
                = 0xB9
        
        Args:
            payload: Payload bytes (address + code + data)
            
        Returns:
            LRC byte (0x80-0xFF)
        """
        lrc = 0
        for byte in payload:
            lrc ^= byte
        lrc |= 0x80  # Set MSB
        return lrc
    
    @staticmethod
    def parse_response(response_bytes: bytes) -> tuple[str, str]:
        """Parse rLine response frame.
        
        Response format: <TAB><code><data><lrc><CR>
        
        Args:
            response_bytes: Raw response frame
            
        Returns:
            Tuple of (command, data)
            Example: ("ok", ""), ("ds", "0"), ("dp", "123")
        """
        # Strip TAB prefix and CR suffix
        if response_bytes.startswith(bytes([RLineTransport.TAB])):
            response_bytes = response_bytes[1:]
        if response_bytes.endswith(bytes([RLineTransport.CR])):
            response_bytes = response_bytes[:-1]
        
        # Strip LRC (last byte before CR)
        if len(response_bytes) > 0:
            response_bytes = response_bytes[:-1]  # remove LRC
        
        # Decode to string
        response_str = response_bytes.decode("ascii", errors="replace")
        
        # Parse: first 2 chars = command, rest = data
        if len(response_str) >= 2:
            command = response_str[:2]
            data = response_str[2:]
            return command, data
        else:
            return response_str, ""


