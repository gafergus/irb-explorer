"""The module system: what a module *is*, whether it is switched on, and how
the two combine into what the app actually mounts.

A module is a **descriptor**, not a directory. IRB Review's descriptor points
at `src/api`, `src/review`, `src/triage` and `src/kb` exactly where they
already sit — extracting a module system from a one-module app is only
affordable if it costs zero file moves, and a descriptor buys the seam without
the churn. `tests/modules/test_registry.py::
test_the_irb_review_descriptor_moved_no_files` is what keeps that promise
honest: it asserts the descriptor hands back the very router objects `app.py`
already mounts.

Two facts decide whether a module runs, and they have two mechanisms:

- **Code present** — bundled in this release, or installed under
  `installed_root()`. `registry.discover()`.
- **Entitled** — a row in `module_entitlements`. `entitlement.is_enabled()`.

`registry.active()` is the conjunction, and it is the only thing `app.py`
should ask. Keeping them separate is what lets one design serve both the
desktop (a pack arrives, then somebody enables it) and a container (an image
update delivers the code, and the entitlement row was already there).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter

from auth.roles import Module


@dataclass(frozen=True, slots=True)
class NavEntry:
    """One item in the app's navigation, contributed by a module.

    A module that is not active contributes nothing, which is why nav lives on
    the descriptor rather than in the frontend: a disabled module must not
    leave a link to a route that 404s.
    """

    label: str
    path: str


@dataclass(frozen=True, slots=True)
class ModuleDescriptor:
    """Everything the app needs to know to mount a module, and nothing else.

    Frozen because discovery hands the same descriptor to every caller; a
    mutable one would let a request-time consumer edit what the next boot
    mounts.
    """

    id: Module
    display_name: str
    #: Mounted in order when the module is active, and never mounted when it
    #: is not — which is why a disabled module's endpoints 404 rather than
    #: 403. There is nothing there to refuse.
    routers: list[APIRouter] = field(default_factory=list)
    nav: list[NavEntry] = field(default_factory=list)
    #: None for a module that owns no tables *of its own*. Bundled modules
    #: that predate the module system own tables in the CORE alembic chain and
    #: so pass None here — moving them into a module-owned chain would mean
    #: rewriting migration history that has already run on live installs.
    migrations_dir: Path | None = None
