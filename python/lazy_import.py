"""Heavy libraries imported on first use (2026-10-30: every scoring command re-imported pandas, numpy and scipy, 0.4 s of the 1.1 s
`import hand_score`, although only rubric fitting and a few reports use them).

    import lazy_import
    np = lazy_import.module('numpy')          # np.mean(...) imports numpy on its first attribute access
    pd = lazy_import.module('pandas')
    spearmanr = lazy_import.function('scipy.stats', 'spearmanr')
"""
from __future__ import annotations

import importlib


class _LazyModule:
    def __init__(self, name: str):
        self.__dict__['_name'] = name
        self.__dict__['_module'] = None

    def _load(self):
        if self.__dict__['_module'] is None:
            self.__dict__['_module'] = importlib.import_module(self.__dict__['_name'])
        return self.__dict__['_module']

    def __getattr__(self, attribute):
        return getattr(self._load(), attribute)


def module(name: str) -> _LazyModule:
    """A stand-in for `import NAME` that imports on the first attribute access."""
    return _LazyModule(name)


def function(module_name: str, name: str):
    """A stand-in for `from MODULE_NAME import NAME` for a function: imports on the first call."""
    def call(*args, **kwargs):
        return getattr(importlib.import_module(module_name), name)(*args, **kwargs)
    call.__name__ = name
    return call
