"""Exercise the real SDK transport against a loopback-only Blob fixture."""

import gzip
import unittest
import zlib
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import quote, urlsplit

from azure.storage.blob import ContainerClient

from MDPMCP.storage import BlobStore, ReadError, Settings


class BlobHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def send_blob(self, *, head=False):
        self.server.paths.append(urlsplit(self.path).path)
        payload = self.server.payload
        start, end = 0, len(payload) - 1
        byte_range = self.headers.get("x-ms-range") or self.headers.get("Range")
        if byte_range and not head:
            first, last = byte_range.removeprefix("bytes=").split("-")
            start, end = int(first), min(int(last) if last else end, end)
        self.send_response(206 if byte_range and not head else 200)
        self.send_header("Content-Length", str(len(payload) if head else end - start + 1))
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Encoding", self.server.encoding)
        self.send_header("ETag", '"fixture"')
        self.send_header("Last-Modified", formatdate(usegmt=True))
        self.send_header("x-ms-blob-type", "BlockBlob")
        if byte_range and not head:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
        self.end_headers()
        if not head:
            self.server.ranges.append((start, end))
            self.server.conditions.append(self.headers.get("If-Match"))
            self.wfile.write(payload[start:end + 1])

    def do_HEAD(self):
        self.send_blob(head=True)

    def do_GET(self):
        self.send_blob()


class StorageHttpTests(unittest.TestCase):
    def test_real_sdk_compressed_and_plain_reads_respect_bounds(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BlobHandler)
        server.paths = []
        thread = Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
        thread.start()
        container = ContainerClient(
            f"http://127.0.0.1:{server.server_port}/account", "logs",
            credential=None, retry_total=0, connection_timeout=2, read_timeout=2,
        )
        store = BlobStore.__new__(BlobStore)
        store.settings = Settings("testlogs123", "logs", max_display_bytes=1024)
        store.container = container
        try:
            source = b"0123456789" * 100
            for encoding, compressor in (
                ("gzip", gzip.compress), ("x-gzip", gzip.compress), ("deflate", zlib.compress),
                ("deflate", lambda data: zlib.compress(data, wbits=-zlib.MAX_WBITS)),
            ):
                with self.subTest(encoding=encoding, compressor=compressor):
                    server.encoding, server.payload, server.ranges = encoding, compressor(source), []
                    server.conditions = []
                    result = store.read_text("stdout.log", 900, 64, '"fixture"')
                    self.assertEqual(result.text, source[900:964].decode())
                    self.assertEqual(result.next_byte_offset, 964)
                    self.assertEqual(result.decoded_size_bytes, 1000)
                    self.assertEqual(server.ranges, [(0, len(server.payload) - 1)])
                    self.assertEqual(server.conditions, ['"fixture"'])
                    server.payload = compressor(b"x" * 100_000)
                    with self.assertRaisesRegex(ReadError, "after decompression"):
                        store.read_text("stdout.log", 0, 65536, None)
            server.encoding, server.payload, server.ranges = "identity", source, []
            result = store.read_text("stdout.log", 12, 4, None)
            self.assertEqual(result.text, "2345")
            self.assertEqual(server.ranges, [(12, 15)])
        finally:
            container.close()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_real_sdk_reads_cannot_escape_the_configured_container(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BlobHandler)
        server.paths, server.ranges, server.conditions = [], [], []
        server.encoding, server.payload = "identity", b"log text"
        thread = Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
        thread.start()
        container = ContainerClient(
            f"http://127.0.0.1:{server.server_port}/account", "logs",
            credential=None, retry_total=0, connection_timeout=2, read_timeout=2,
        )
        store = BlobStore.__new__(BlobStore)
        store.settings = Settings("testlogs123", "logs")
        store.container = container
        try:
            for name in ("../private/secrets.txt", "pool/../../private/secrets.txt", "pool/./stdout.log"):
                with self.subTest(name=name):
                    with self.assertRaisesRegex(ReadError, "dot segments"):
                        store.get_metadata(name)
                    with self.assertRaisesRegex(ReadError, "dot segments"):
                        store.read_text(name, 0, 64, None)
            self.assertEqual(server.paths, [])
            for name in (
                "pool/stdout.log", ".hidden/stdout.log", "pool/.../stdout.log",
                "pool/%2e%2e/stdout.log", "/pool//stdout.log",
            ):
                with self.subTest(name=name):
                    server.paths.clear()
                    store.get_metadata(name)
                    self.assertEqual(store.read_text(name, 0, 64, None).text, "log text")
                    self.assertEqual(server.paths, ["/account/logs/" + quote(name, safe="/")] * 3)
        finally:
            container.close()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
