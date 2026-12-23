"""Normalized integration errors shown to application and UI layers."""

from shufflecut.application.contracts import ApplyCancelled


class ResolveIntegrationError(RuntimeError):
    code = "API_ERROR"


class ResolveUnavailableError(ResolveIntegrationError):
    code = "ENV_RESOLVE_UNAVAILABLE"


class NoProjectError(ResolveIntegrationError):
    code = "ENV_NO_PROJECT"


class InvalidSourceError(ResolveIntegrationError):
    code = "INPUT_INVALID_SOURCE"


class BuildCancelledError(ApplyCancelled, ResolveIntegrationError):
    code = "USER_CANCELLED"


class BuildValidationError(ResolveIntegrationError):
    code = "VALIDATION_BUILD_FAILED"

