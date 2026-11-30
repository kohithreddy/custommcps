"""Bounded decoding shared by the MCP reader and local viewer."""

import gzip
import zlib
from io import BytesIO

CONTENT_ENCODINGS = {"", "identity", "gzip", "x-gzip", "deflate"}


def decompress_log(payload: bytes, encoding: str, limit: int) -> bytes:
    """Return at most limit + 1 bytes so callers can reject oversized output."""
    if encoding in {"gzip", "x-gzip"}:
        if not payload:
            raise EOFError("Missing gzip stream")
        with gzip.GzipFile(fileobj=BytesIO(payload)) as stream:
            return stream.read(limit + 1)
    if encoding == "deflate":
        decoder = zlib.decompressobj()
        try:
            content = decoder.decompress(payload, limit + 1)
        except zlib.error:
            # Some HTTP producers use raw DEFLATE instead of a zlib wrapper.
            decoder = zlib.decompressobj(-zlib.MAX_WBITS)
            content = decoder.decompress(payload, limit + 1)
        if len(content) <= limit and (not decoder.eof or decoder.unused_data):
            raise zlib.error("Incomplete deflate stream or trailing data")
        return content
    return payload
