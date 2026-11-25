from dataclasses import dataclass


@dataclass(frozen=True)
class PipetteConfig:
    """Sartorius rLine Electronic Pipette Configuration.

    Protocol: rLine serial messaging with framed commands:
        - Format: <SOH><ADR><CODE><DATA><LRC><CR>
        - SOH = 0x01, CR = 0x0D
        - ADR = single digit device address (1-9)
        - CODE = 2-character uppercase command
        - LRC = optional checksum (XOR with MSB set)

    Tested Defaults (from deployment baseline):
        - port: COM8 (current deployment, legacy was COM12)
        - baudrate: 9600
        - address: "1"
        - enable_lrc: False (field script shows placeholder character in LRC position)

    Command Behavior (from rLine Manual):
        - Drive commands (RI/RO/RP/RE/RB) return "ok" immediately
        - Actual execution continues asynchronously
        - Must poll DS status until drive complete (ds0 = ready)
        - Error flag in DS status (ds8) requires DE query for details

    v1 MVP Scope:
        - Step-based operations: RZ, RI, RO, RP, RE, RB
        - Speed control: SI, SO (levels 1-6)
        - Status queries: DS, DE, DP
        - Optional info queries: DV, DM, DR
        - No volume-based APIs
        - No liquid level sensing (LS) integration
    """
    # Serial communication (current deployment defaults)
    port: str
    baudrate: int = 9600
    address: str = "1"              # device address (1-9)
    enable_lrc: bool = False        # LRC checksum (field script unclear if actually used)
    timeout: float = 1.0            # serial read timeout

    # Protocol timing
    command_delay_s: float = 0.05           # delay between commands
    status_poll_interval_s: float = 0.1     # DS polling interval for drive completion
    status_poll_timeout_s: float = 5.0      # max wait for drive completion
