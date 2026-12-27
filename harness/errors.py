"""Errors a person can act on."""


class HarnessError(Exception):
    """Says what went wrong and, where possible, what to do about it."""

    def __init__(self, message: str, fix: str = "") -> None:
        super().__init__(f"{message}\n  Fix: {fix}" if fix else message)
        self.message, self.fix = message, fix


class ConfigError(HarnessError):
    """The config file is wrong. The message names the file and the line."""


class ProductError(HarnessError):
    """The product cannot be reached or does not behave as the config says."""


class ConflictError(HarnessError):
    """The real document changed since the draft or the accepted change was made."""


class ModelError(HarnessError):
    """The AI model cannot be used."""


class LimitReached(HarnessError):
    """The next model call could cost more than the limit allows."""
