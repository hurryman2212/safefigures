"""Exception hierarchy for safefigures."""


class SafefiguresError(Exception):
    """Base class for all safefigures errors."""


class LayoutError(SafefiguresError):
    """Raised when objects cannot be placed without violating layout constraints."""


class RoutingError(SafefiguresError):
    """Raised when an edge cannot be routed safely."""


class ValidationError(SafefiguresError):
    """Raised when a figure fails pre-render validation."""
