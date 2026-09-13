"""An ML pack must fit through the door it is delivered to.

The transport cap was derived from the MODULE-pack ceiling (1 GiB) on the
stated grounds that a module pack is "the largest thing the product
legitimately accepts by a wide margin". That was wrong, and by a wide margin:
a module pack is source code, while an ML pack carries torch and a layout
model. Measured 2026-09-13 on the packs actually shipped:

    docling-parser  darwin-arm64    295.0 MB gzipped   1,076.3 MB uncompressed
    docling-parser  darwin-x86_64   357.7 MB gzipped   1,264.5 MB uncompressed

Both exceed the 1,074.8 MB transport cap once decompressed, and the arm64 one
exceeds it by 1.5 MB even so.

That matters because transfer tools decompress gzip in flight -- the same
behaviour that turns a `.kbbundle.json.gz` into a `.json` and is already
handled for that case. A recipient who was sent a `.tar.gz` and hands the
uploader the `.tar` it became is refused with a bare 413 from a layer that
knows nothing about packs, for a file the installer would happily accept:
`archives.ARCHIVE_FORMATS` takes `.tar` as readily as `.tar.gz`.
"""

from __future__ import annotations

from api.body_limit import MAX_REQUEST_BODY_BYTES
from mlpacks.limits import MAX_ML_PACK_BYTES

#: What the shipped packs actually weigh, uncompressed, on 2026-09-13.
_LARGEST_SHIPPED_PACK = 1_264_500_000


def test_the_ceiling_clears_the_packs_we_actually_ship() -> None:
    assert MAX_ML_PACK_BYTES > _LARGEST_SHIPPED_PACK, (
        "a pack this product publishes must be installable from the archive "
        "it was published as, decompressed or not"
    )


def test_the_transport_cap_is_looser_than_the_pack_cap() -> None:
    """The refusal must come from the layer that knows what a pack is.

    A bare 413 from the transport says "too big" and nothing else. The pack
    layer can say which pack, how big, and what the limit is -- so the
    transport has to be the looser of the two or it answers first and the
    readable message never runs.
    """
    assert MAX_REQUEST_BODY_BYTES > MAX_ML_PACK_BYTES


def test_a_decompressed_pack_still_fits() -> None:
    """The reported failure, as an assertion. Gzip decompression in transit is
    a thing tools do without asking, and it must not be the difference between
    installable and not."""
    assert MAX_REQUEST_BODY_BYTES > _LARGEST_SHIPPED_PACK
