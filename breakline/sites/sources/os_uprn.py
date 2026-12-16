"""OS Open UPRN property points fetcher (SITES §2)."""

from __future__ import annotations

import csv
import io
import time
import zipfile
from pathlib import Path
from typing import Any

import httpx

from breakline.sites.sources import cfg_get, is_cached, write_meta

DOWNLOAD_URL = (
    "https://api.os.uk/downloads/v1/products/OpenUPRN/downloads"
    "?area=GB&format=CSV&redirect"
)
BLOCK_SIZE = 8 << 20
RETRIES = 4
RETRY_DELAY_S = 2.0


class _HTTPRangeFile(io.RawIOBase):
    """Seekable, read-only view of a remote file backed by HTTP Range requests.

    Only one block (BLOCK_SIZE bytes by default) is held in memory at a time.
    """

    def __init__(
        self, url: str, *, block_size: int | None = None, timeout: float = 300.0
    ) -> None:
        super().__init__()
        self._client = httpx.Client(follow_redirects=True, timeout=timeout)
        self._block_size = BLOCK_SIZE if block_size is None else block_size
        self._pos = 0
        self._buf = b""
        self._buf_start = 0
        response = self._client.get(
            url, headers={"Range": "bytes=0-0"}, follow_redirects=True
        )
        response.raise_for_status()
        content_range = response.headers.get("Content-Range", "")
        if response.status_code != 206 or "/" not in content_range:
            raise RuntimeError("UPRN server did not honour HTTP range requests")
        self._size = int(content_range.rsplit("/", 1)[1])
        self._url = str(response.url)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            new_pos = offset
        elif whence == io.SEEK_CUR:
            new_pos = self._pos + offset
        elif whence == io.SEEK_END:
            new_pos = self._size + offset
        else:
            raise ValueError(f"invalid whence: {whence}")
        if new_pos < 0:
            raise ValueError("negative seek position")
        self._pos = new_pos
        return self._pos

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            size = self._size - self._pos
        if size == 0 or self._pos >= self._size:
            return b""
        size = min(size, self._size - self._pos)
        end = self._buf_start + len(self._buf)
        if not (self._buf_start <= self._pos < end):
            self._fill(max(size, self._block_size))
        start = self._pos - self._buf_start
        chunk = self._buf[start : start + size]
        self._pos += len(chunk)
        return chunk

    def _fill(self, want: int) -> None:
        want = min(want, self._size - self._pos)
        end = self._pos + want - 1
        response = self._get_range(self._pos, end)
        if len(response.content) != want:
            raise OSError(
                f"short range read: wanted {want} bytes, got {len(response.content)}"
            )
        self._buf = response.content
        self._buf_start = self._pos

    def _get_range(self, start: int, end: int) -> httpx.Response:
        """GET one byte range, retrying transient network failures."""
        last_error: Exception | None = None
        for attempt in range(RETRIES):
            try:
                response = self._client.get(
                    self._url, headers={"Range": f"bytes={start}-{end}"}
                )
                response.raise_for_status()
                return response
            except httpx.TransportError as exc:
                last_error = exc
                if attempt + 1 < RETRIES:
                    time.sleep(RETRY_DELAY_S * (attempt + 1))
        assert last_error is not None
        raise last_error

    def close(self) -> None:
        self._client.close()
        super().close()


def _column(header: list[str], name: str) -> int:
    target = name.strip().lower()
    for index, column in enumerate(header):
        if column.strip().lower() == target:
            return index
    raise ValueError(f"UPRN CSV has no {name} column: {header}")


def _filter_zip(
    zip_file: Any, out_path: Path, bbox: tuple[float, float, float, float]
) -> int:
    """Stream the zip's CSV and keep rows inside bbox (EPSG:27700)."""
    x0, y0, x1, y1 = bbox
    count = 0
    with zipfile.ZipFile(zip_file) as zf:
        csv_names = [name for name in zf.namelist() if name.lower().endswith(".csv")]
        if not csv_names:
            raise ValueError(f"no CSV in UPRN zip: {zf.namelist()}")
        with out_path.open("w", newline="", encoding="utf-8") as out_fh:
            writer: csv.writer | None = None
            x_col = y_col = 0
            for name in csv_names:
                with (
                    zf.open(name) as raw,
                    io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as text,
                ):
                    reader = csv.reader(text)
                    header = next(reader, None)
                    if header is None:
                        continue
                    if writer is None:
                        x_col = _column(header, "x_coordinate")
                        y_col = _column(header, "y_coordinate")
                        writer = csv.writer(out_fh, lineterminator="\n")
                        writer.writerow(header)
                    needed = max(x_col, y_col)
                    for row in reader:
                        if len(row) <= needed:
                            continue
                        x = float(row[x_col])
                        y = float(row[y_col])
                        if x0 <= x <= x1 and y0 <= y <= y1:
                            writer.writerow(row)
                            count += 1
    if writer is None:
        raise ValueError("UPRN CSV files were empty")
    return count


def fetch(cfg: Any, dest: Path, *, refresh: bool = False) -> Path:
    """Stream the 620 MB GB zip, keep rows in cfg.bbox, cache as uprn.csv."""
    dest = Path(dest)
    path = dest / "uprn.csv"
    if is_cached(path, refresh=refresh):
        return path
    dest.mkdir(parents=True, exist_ok=True)
    bbox = tuple(float(v) for v in cfg_get(cfg, "bbox"))
    with _HTTPRangeFile(DOWNLOAD_URL) as remote:
        _filter_zip(remote, path, bbox)  # type: ignore[arg-type]
    write_meta(path, DOWNLOAD_URL)
    return path
