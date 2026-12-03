class BeatMapStudioError(Exception):
    """Base class for user-facing errors."""


class DependencyError(BeatMapStudioError):
    """A required external tool (e.g. FFmpeg) is missing."""


class AudioError(BeatMapStudioError):
    """Audio could not be read, decoded or converted."""


class CancelledError(BeatMapStudioError):
    """The user cancelled a long-running operation."""


class LowConfidenceError(BeatMapStudioError):
    """Timing analysis is not reliable enough to proceed automatically."""


class ExportBlockedError(BeatMapStudioError):
    """Export refused because critical validation errors remain."""
