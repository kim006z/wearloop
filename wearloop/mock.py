"""A try-on provider that runs without the network, for local dev and CI."""

from __future__ import annotations

import os
import struct
import uuid
import zlib
from datetime import datetime, timedelta, timezone

from .clothsy import TryOnJob


def _png(width: int, height: int, title: str) -> bytes:
    """A small placeholder PNG: vertical gradient plus a lighter band for the title."""
    rows = []
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(28 + 26 * t)
        g = int(30 + 22 * t)
        b = int(38 + 30 * t)
        if 0.42 < t < 0.58:
            r, g, b = r + 26, g + 22, b + 14
        row = bytes([r, g, b]) * width
        rows.append(b"\x00" + row)
    raw = b"".join(rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    text = f"tEXtTitle\x00{title[:80]}".encode("latin-1", "replace")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"tEXt", text)
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


class MockProvider:
    """Records the calls it receives so tests can assert on them."""

    def __init__(self, out_dir: str):
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.calls: list[tuple] = []
        self.last_upload: dict | None = None

    def upload_image(self, content: bytes, content_type: str | None = None) -> str:
        self.calls.append(("upload_image", len(content), content_type))
        image_id = f"img_mock_{uuid.uuid4().hex[:10]}"
        expires = (datetime.now(timezone.utc) + timedelta(hours=24)).replace(microsecond=0).isoformat()
        self.last_upload = {"id": image_id, "expiresAt": expires}
        return image_id

    def run_sync(
        self,
        person_image_id: str,
        garment_url: str | None,
        title: str,
        consent: bool = True,
        **kwargs,
    ) -> TryOnJob:
        self.calls.append(("run_sync", person_image_id, garment_url, title, consent))
        return TryOnJob(id=f"tryon_mock_{uuid.uuid4().hex[:10]}", status="success", result_url=f"mock://{title}")

    def download_result(self, url: str) -> bytes:
        self.calls.append(("download_result", url))
        return _png(360, 480, url.replace("mock://", ""))
