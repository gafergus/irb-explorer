"""How large an ML pack may be. A leaf module, imported by the transport cap.

Separate from `modules.pack.MAX_PACK_BYTES` because the two are different
things by an order of magnitude. A module pack is source code. An ML pack
carries torch, a layout model and their dependencies -- the docling packs
shipped on 2026-09-13 are 1,076 MB (arm64) and 1,264 MB (x86_64) uncompressed.

The number has to clear the largest pack this product publishes *decompressed*,
not merely as published. Transfer tools decompress gzip in flight without being
asked -- the same behaviour that turns a `.kbbundle.json.gz` into a `.json`,
which `api/admin/kb.py` already accommodates. A recipient handed the `.tar` that
their `.tar.gz` became is uploading a file the installer would accept
(`archives.ARCHIVE_FORMATS` takes `.tar` too), and refusing it on size alone
would be an artificial failure.

Its own module rather than a constant in `store.py` so `api.body_limit` can
derive the transport ceiling from it without importing the installer.
"""

from __future__ import annotations

#: 4 GiB. Roughly three times the largest pack shipped today, which leaves room
#: for a model to grow without this becoming the reason an install fails.
#:
#: A large ceiling is affordable here because the upload is streamed to a
#: temporary file rather than held in memory, and the endpoint is behind the
#: system-administrator gate: the cost of a hostile upload is disk that is
#: reclaimed when the request ends, on a machine whose administrator sent it.
MAX_ML_PACK_BYTES = 4 * 1024 * 1024 * 1024
