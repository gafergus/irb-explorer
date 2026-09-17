"""Central byte limits for untrusted request bodies and uploaded files.

The ASGI middleware imports this module before FastAPI parses multipart data,
so it must stay dependency-free. Route handlers reuse the same values when
copying a spooled file into memory or permanent storage.
"""

from __future__ import annotations

MIB = 1024 * 1024

# Ordinary JSON/form requests should never be remotely close to this size.
MAX_DEFAULT_BODY_BYTES = 10 * MIB

# Protocols, applications, consent forms and institution policy documents.
MAX_DOCUMENT_BYTES = 100 * MIB

# A PI response can carry several documents in one multipart request.
MAX_DOCUMENT_BATCH_BYTES = 250 * MIB

# Compressed transfer size and maximum expanded JSON for portable KB bundles.
MAX_KB_BUNDLE_BYTES = 128 * MIB
MAX_KB_BUNDLE_EXPANDED_BYTES = 256 * MIB

MAX_AUDIO_BYTES = 25 * MIB

# Multipart boundaries and form fields around the actual upload.
MULTIPART_ALLOWANCE_BYTES = 1 * MIB

