"""Minimal Python 3.12 compatibility shim for the bundled Waf 1.8.19.

Python 3.12 removed the deprecated standard-library ``imp`` module.  This
ns-3.23-era Waf launcher only needs ``imp.new_module`` during normal C++
configure/build operations (and may query ``imp.get_tag`` when Python bindings
are enabled).  Keeping the shim beside ``waf`` makes the old build reproducible
without installing an obsolete Python interpreter.
"""

import sys
import types


def new_module(name):
    """Return a new empty module, matching the old imp.new_module API."""

    return types.ModuleType(name)


def get_tag():
    """Return the interpreter cache tag used for extension-module suffixes."""

    return sys.implementation.cache_tag
