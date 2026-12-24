"""A test file that re-imports apo_engine must not change what later files see."""

from __future__ import annotations

import importlib
import sys

import apo_engine
from conftest import engine_modules, restore_engine_modules


def test_restore_puts_originals_back_and_drops_the_copies():
    before = engine_modules()
    for name in before:
        del sys.modules[name]
    try:
        # A fresh package tree, with one module the original tree has not loaded.
        copy = importlib.import_module("apo_engine.vaults")
        assert copy is not before["apo_engine.vaults"]
        sys.modules["apo_engine.only_in_the_copy"] = copy
    finally:
        restore_engine_modules(before)
    assert engine_modules() == before
    assert importlib.import_module("apo_engine.vaults") is before["apo_engine.vaults"]


def test_restore_keeps_a_module_imported_normally():
    name = "apo_engine.ext.okf.okf_cli"
    known = {n: m for n, m in engine_modules().items() if n != name}
    mod = importlib.import_module(name)
    restore_engine_modules(known)
    assert sys.modules[name] is mod is apo_engine.ext.okf.okf_cli
