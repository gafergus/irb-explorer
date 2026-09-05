# Module packs

How to build a module for IRB Explorer, how the catalog describes it, and what
the installer will refuse.

`src/modules/pack.py`, `src/modules/registry.py`, `src/modules/migrate.py` and
`corpus/module_catalog.yaml` are the source of truth. This document explains
them; where it disagrees with them, they win.

Design background: design.md §23. Operational rules: CLAUDE.md, "Modules".

## What a module is

A module is a Python package that exposes one name:

```python
DESCRIPTOR: modules.ModuleDescriptor
```

```python
from auth.roles import Module
from modules import ModuleDescriptor, NavEntry

DESCRIPTOR = ModuleDescriptor(
    id=Module.CONSENT,           # a value of the Module enum
    display_name="Consent",
    routers=[router],            # FastAPI APIRouters, mounted in order
    nav=[NavEntry(label="Consent", path="/consent")],
    migrations_dir=MIGRATIONS_DIR,   # or None if the module owns no tables
)
```

Everything else about the package is yours. Discovery imports the package and
reads that one attribute, so "is this a module?" is a question about the code
rather than about where the directory sits.

Two rules that are not negotiable, because the app cannot enforce them for
you after the fact:

- **Gate the router, not each route.** Declare the dependency once —
  `dependencies=[Depends(require_module_member(Module.YOURS))]` — so a route
  added later inherits it. See `src/modules/consent/api.py`.
- **Prefix every table you own with your module id** (`consent_documents`).
  `tests/modules/test_structural_rails.py` enforces this, and rail 2 —
  nothing in core may reference your table — is the one that would otherwise
  fail only at the customer who did not buy your module.

## Two ways a module's code arrives

**Bundled.** The package ships inside the release under `src/modules/<id>/`.
Nothing is installed; an image update or an app update delivers it, and
`module_entitlements` alone decides whether it runs. This is how both current
modules ship.

**Installed as a pack.** An archive is uploaded or downloaded, verified, and
extracted to `<modules dir>/<id>/`.

Bundled always wins. If a release starts bundling a module a customer had
installed, the release's copy is the one that runs.

The modules directory is the first of these that is set:

| Checked in this order | Path |
|---|---|
| `MODULES_DIR` set | that path |
| `IRB_DATA_DIR` set | `$IRB_DATA_DIR/modules` |
| running on macOS | `~/Library/Application Support/IRB Explorer/modules` |
| otherwise | `$STORAGE_DIR/modules` (default `./data/modules`) |

In the container image `STORAGE_DIR=/var/lib/irb-explorer/data`, so packs land
in `/var/lib/irb-explorer/data/modules` — inside the volume an operator
already mounts for storage. Nothing extra needs mounting for packs to survive
an image update.

## Pack layout

A pack is a `.tar.gz`, `.tgz`, `.tar` or `.zip` archive of the **contents** of
the package directory:

```
consent-0.2.0.tar.gz
├── __init__.py        # exposes DESCRIPTOR
├── api.py             # whatever else the module needs
└── migrations/        # the module's OWN alembic chain: version scripts
    └── c001_consent_shell.py   #   ONLY — no env.py, no alembic.ini
```

- A single wrapping directory is lifted for you, so `tar -czf pack.tgz
  consent/` works as well as archiving from inside the directory.
- `DESCRIPTOR.id` **must** equal the directory name it is extracted to, which
  is the catalog `id`. A mismatch is logged and the pack is treated as absent.
- The package is imported by file location, not by `sys.path`. Use relative
  imports inside your package (`from .api import router`); absolute imports of
  the host's own modules (`from auth.roles import Module`) work normally.
- `migrations/` may contain version scripts only. A pack that ships an
  `env.py` or an `alembic.ini` is refused, because the env is how a pack would
  reach the core chain's version table.

## Migrations

Your chain is yours. It runs under `alembic_version_<module id>`, through the
one shared env at `src/modules/_alembic/`, on the app's own connection — never
as a branch of the core chain, and never touched by `alembic upgrade head`.

- Start at `down_revision = None` and chain forward from there.
- Your chain is applied when the module is **enabled**, before the entitlement
  flips. A chain that fails leaves the module off, with whatever applied
  recorded, so a fixed pack resumes rather than restarting.
- **Never drop your tables in a product path.** There is no `downgrade_module`
  and disabling or uninstalling a module does not touch schema: a module
  switched back on must find its data where it left it. `downgrade()` in a
  version script is for a maintainer with a shell.
- Do not reference a core table's rows with a hard dependency you cannot
  survive losing; core owns its own retention.

## Catalog entry

`corpus/module_catalog.yaml` is the release's default catalog. One entry per
module, validated by `modules.catalog.ModulePackSpec` with `extra="forbid"` —
a field nobody implemented is a load error, not a silent default.

```yaml
catalog_url: ""          # the live catalog, or "" for none (air-gapped)

modules:
  - id: consent          # must be a Module enum value to be installable here
    name: Consent
    description: >-
      One or two sentences. This is what an administrator reads.
    version: "0.1.0"     # "" means no published pack
    url: ""              # "" means no download; a bare host gets https://
    sha256: ""           # "" means unpinned — URL install is then REFUSED
    size_bytes: 0        # optional, display only
```

Every entry is shown to every administrator, including modules the
institution has not bought. Being listed is not access: an unentitled module
is never mounted and its endpoints 404 for everyone.

### `MODULE_CATALOG_URL`

The live catalog is read from `MODULE_CATALOG_URL` if that variable is set at
all (including to an empty string, which means "this install refreshes from
nothing"), otherwise from `catalog_url` in the bundled file.

`POST /api/admin/modules/catalog/refresh` (system administrator) fetches it,
caps it at 256 KB, validates every entry, and only then writes the cache to
`<modules dir>/.catalog.yaml`. A refresh that does not validate leaves the
previous catalog in place. Load order at read time is cached-remote first,
bundled second; a cache that will not parse is skipped rather than fatal.

The served document has the same shape as the file above (`modules:` is the
only key read from it).

## Installing

| Route | Who | Notes |
|---|---|---|
| `POST /api/admin/modules/{id}/install` | system admin | downloads the catalog's `url`; **requires** `sha256` |
| `POST /api/admin/modules/{id}/install-file` | system admin | multipart upload; unpinned allowed, pinned still verified |
| `POST /api/admin/modules/{id}/enable` · `/disable` · `DELETE /{id}` | system admin | entitlement and removal |
| `GET /api/admin/modules` | any module admin | the catalog, with `installed` / `code_present` / `enabled` / `availability` / `installable` |

Everything goes through `modules/pack.py::install_module_pack`, which verifies
in this order, all before anything already on disk is touched:

1. a URL install has a pinned SHA-256 (no pin, no download — a module is
   executable code);
2. the checksum matches, on every install including reinstalls and upgrades;
3. the archive is a supported format and every member is a regular file or
   directory landing inside the destination;
4. the layout is a module pack (`__init__.py` at the root; no `env.py` or
   `alembic.ini` under `migrations/`).

Only then is the tree swapped in by rename. A rejected pack leaves the working
install exactly as it was.

Then `activation.activate` runs: **install → migrate → entitle**, in that
order, so nothing that can fail happens after the switch is thrown.

What you get back when something is wrong: **422** for a bad archive, a
failed layout check, a missing pin, a refused downgrade, or an enable of a
module with no code; **502** for a download that could not be fetched; **404**
for a module id this release does not know, or an id with no catalog entry.
A migration that raises is recorded as `module.migration_failed` and comes
back as a **422 carrying alembic's own message**, including the revision that
refused — the pack stays on disk, nothing is entitled, and the install keeps
serving, so a fixed pack resumes from the revision that did apply. It is not a
500: install → migrate → entitle means this failure broke nothing, and "the
server broke" is the one answer that would send an operator to support instead
of back to their version scripts. Fail loudly in development all the same.

### Version numbers

`version` is compared by numeric segments only, and an install of an older
version over a newer one is refused — before the pack lands, not after.
A version string with no numeric segments sorts as older than everything,
which is the fail-closed direction.

## Limits, stated plainly

- **The module id must be in the `Module` enum** (`src/auth/roles.py`) for the
  install and enable endpoints to accept it. A catalog entry for a module a
  later release will carry is listed and is not installable here — deliberate,
  and it means a genuinely third-party module is not yet possible.
- **Packs are not signed.** A pinned checksum proves the bytes are the ones
  the catalog named. It does not prove the catalog is ours, and it does not
  make the code safe: your package is imported into the server process and
  your migrations run against the institution's database. Signing is the next
  layer. Until it exists, whoever controls `MODULE_CATALOG_URL` is the trust
  boundary — which is why re-pointing it is a system-administrator action.
- **Enabling takes effect at the next process start.** Discovery imports code
  and FastAPI has no supported unmount, so `app.py` mounts once at
  construction. The enable response says so.
- **A pack that will not import is skipped**, with a warning, and the module
  reads as absent. That is deliberate: a broken pack must not stop the app
  serving the modules that do work.
