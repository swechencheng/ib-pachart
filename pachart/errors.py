"""Exceptions of pachart. Every expected failure is one of these, so a caller can tell it from a bug."""

from __future__ import annotations


class PachartError(Exception):
    """Base class of every expected failure."""


class ConfigError(PachartError):
    """The configuration is missing, unreadable or invalid."""


class NotConnected(PachartError):
    """The gateway needed for a request is not connected (or not ready)."""


class FeedError(PachartError):
    """A market data request failed, was refused or timed out."""


class BrokerError(PachartError):
    """A request to the order gateway failed, was refused or timed out."""


class GuardError(PachartError):
    """A gateway is not the one that was configured (account kind, version). Reconnecting does not help."""


class StoreError(PachartError):
    """A database file (bars or orders) cannot be read or written."""


class StartError(PachartError):
    """This computer does not let pachart start: a folder it may not write, an address in use."""


class LockHeld(PachartError):
    """Another pachart process already uses the same data folder or the same client ids of a gateway."""


class CommandRejected(PachartError):
    """A command of the user was refused. `code` is stable text for the browser, the message is for people."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
