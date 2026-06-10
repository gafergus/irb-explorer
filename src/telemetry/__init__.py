"""Telemetry subsystem — content-free suggestion catalog and event registry.

NOTE: this Python module is named ``telemetry`` (not ``signal``) because
``signal`` would shadow Python's stdlib signal module under the repo's flat
PYTHONPATH=src layout. Event namespace strings emitted elsewhere still use
the ``signal.*`` prefix; only the Python package name is ``telemetry``.
"""
