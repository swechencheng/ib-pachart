"""Shared fixtures, and a guard: no test may reach a real gateway or the internet."""

from __future__ import annotations

import socket
import urllib.request
from pathlib import Path

import pytest

from tests.sample_config import sample_config

GATEWAY_PORTS = frozenset({4001, 4002, 7496, 7497})


@pytest.fixture
def checkout_config(monkeypatch, tmp_path_factory) -> Path:
    """Stands in for `config/` when the command line names no other folder."""
    folder = sample_config(tmp_path_factory.mktemp("checkout") / "config")
    monkeypatch.setattr("pachart.cli.CONFIG_DIR", folder)
    return folder


@pytest.fixture(autouse=True)
def no_real_gateway(monkeypatch):
    """Orders to a real account must be impossible from a test, whatever the code under test does."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def refuse(address) -> None:
        port = address[1] if isinstance(address, tuple) and len(address) > 1 else None
        if port in GATEWAY_PORTS:
            raise AssertionError(f"a test tried to connect to the gateway port {port}")

    def connect(self, address):
        refuse(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        refuse(address)
        return real_connect_ex(self, address)

    def urlopen(*_args, **_kwargs):
        raise AssertionError("a test tried to open a URL")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
