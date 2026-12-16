class LithoError(Exception):
    """Base class for all photolithography controller errors."""


class ConfigError(LithoError):
    """Recipe or configuration is invalid."""


class InterlockError(LithoError):
    """A safety interlock tripped; the tool must go to a safe state."""


class HardwareError(LithoError):
    """A device failed, timed out, or answered unexpectedly."""


class AlignmentError(LithoError):
    """Alignment did not converge within tolerance."""


class ProcessError(LithoError):
    """A process step went out of its allowed window (temperature, dose, speed)."""


class AbortRequested(LithoError):
    """The operator requested an abort."""
