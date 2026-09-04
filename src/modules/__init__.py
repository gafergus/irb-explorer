"""The module system: what a module *is*, whether it is switched on, and how
the two combine into what the app actually mounts.

A module is a **descriptor**, not a directory. IRB Review's descriptor points
at `src/api`, `src/review`, `src/triage` and `src/kb` exactly where they
already sit — extracting a module system from a one-module app is only
affordable if it costs zero file moves, and a descriptor buys the seam without
the churn.
"""
