"""ARES CAI augmentation shipped inside the package.

These modules are importable as ``ares.red._caiext`` for packaging, but at run
time the directory is also placed on ``PYTHONPATH`` as a *bare* directory so
CPython auto-loads :mod:`sitecustomize` at interpreter startup (that is how CAI
picks up our first-class ``exploit_sqli`` tool). Nothing here touches the network
or a model at import time.
"""
