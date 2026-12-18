"""Tests for the raw data fetchers (SITES §2–3, P0-B2)."""

from __future__ import annotations

import csv
import io
import json
import threading
import zipfile
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
import pytest
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import Affine

from breakline.sites.sources import (
    RAW_ROOT,
    defences,
    fetch_all,
    hydrology,
    lidar,
    load_site_config,
    os_openmap,
    os_uprn,
    outlines,
)


class _Server:
    """Tiny local HTTP server for offline fetcher tests."""

    def __init__(self) -> None:
        self.routes: dict = {}
        self.requests: list[tuple[str, dict[str, list[str]]]] = []
        self.ranges: list[str | None] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                query = parse_qs(parsed.query, keep_blank_values=True)
                outer.requests.append((parsed.path, query))
                range_header = self.headers.get("Range")
                outer.ranges.append(range_header)
                handler = outer.routes.get(parsed.path)
                if handler is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                result = handler(query)
                if isinstance(result, tuple):
                    status, headers, body = result
                else:
                    status, headers, body = 200, {}, result
                if range_header and status == 200 and range_header.startswith("bytes="):
                    start_s, end_s = range_header[6:].split("-", 1)
                    start = int(start_s) if start_s else 0
                    end = int(end_s) if end_s else len(body) - 1
                    end = min(end, len(body) - 1)
                    headers = {
                        **headers,
                        "Content-Range": f"bytes {start}-{end}/{len(body)}",
                        "Accept-Ranges": "bytes",
                    }
                    status, body = 206, body[start : end + 1]
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture
def server():
    srv = _Server()
    yield srv
    srv.close()


def _read_meta(path: Path) -> dict:
    return json.loads(path.with_suffix(".meta.json").read_text())


def _assert_meta(path: Path, url: str) -> None:
    meta = _read_meta(path)
    assert meta["url"] == url
    assert meta["bytes"] == path.stat().st_size
    assert meta["fetched_utc"].endswith("Z")
    datetime.fromisoformat(meta["fetched_utc"].replace("Z", "+00:00"))


def _tif_bytes(width: int, height: int, value: float, x0: float, y1: float) -> bytes:
    transform = Affine(1, 0, x0, 0, -1, y1)
    with MemoryFile() as mem:
        with mem.open(
            driver="GTiff",
            width=width,
            height=height,
            count=1,
            dtype="float32",
            crs="EPSG:27700",
            transform=transform,
        ) as ds:
            ds.write(np.full((1, height, width), value, dtype=np.float32))
        return mem.read()


def test_lidar_fetch_caches_and_writes_meta(
    server: _Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = b"II*\x00fake-tiff-bytes"
    server.routes["/exportImage"] = lambda q: (200, {}, body)
    monkeypatch.setattr(lidar, "EXPORT_URL", server.base + "/exportImage")
    cfg = {"bbox": [0, 0, 120, 80]}

    out = lidar.fetch(cfg, tmp_path)
    assert out == tmp_path / "lidar.tif"
    assert out.read_bytes() == body
    meta = _read_meta(out)
    assert meta["url"].startswith(server.base + "/exportImage?")
    assert meta["bytes"] == len(body)
    assert meta["fetched_utc"].endswith("Z")

    _, query = server.requests[-1]
    assert query["bbox"] == ["0,0,120,80"]
    assert query["bboxSR"] == ["27700"]
    assert query["imageSR"] == ["27700"]
    assert query["size"] == ["120,80"]
    assert query["format"] == ["tiff"]
    assert query["pixelType"] == ["F32"]
    assert json.loads(query["renderingRule"][0]) == {"rasterFunction": "None"}
    assert query["f"] == ["image"]

    n = len(server.requests)
    assert lidar.fetch(cfg, tmp_path) == out
    assert len(server.requests) == n
    lidar.fetch(cfg, tmp_path, refresh=True)
    assert len(server.requests) == n + 1


def test_lidar_tiles_large_bbox_in_2km_squares(
    server: _Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert lidar._tiles((0, 0, 4500, 2500)) == [
        (0, 0, 2000, 2000),
        (2000, 0, 4000, 2000),
        (4000, 0, 4500, 2000),
        (0, 2000, 2000, 2500),
        (2000, 2000, 4000, 2500),
        (4000, 2000, 4500, 2500),
    ]

    calls: list[list[float]] = []

    def handler(query):
        bbox = [float(v) for v in query["bbox"][0].split(",")]
        calls.append(bbox)
        w, h = (int(v) for v in query["size"][0].split(","))
        return _tif_bytes(w, h, float(len(calls)), bbox[0], bbox[3])

    server.routes["/exportImage"] = handler
    monkeypatch.setattr(lidar, "EXPORT_URL", server.base + "/exportImage")
    out = lidar.fetch({"bbox": [0, 0, 5000, 1000]}, tmp_path)

    assert calls == [
        [0.0, 0.0, 2000.0, 1000.0],
        [2000.0, 0.0, 4000.0, 1000.0],
        [4000.0, 0.0, 5000.0, 1000.0],
    ]
    with rasterio.open(out) as ds:
        assert ds.width == 5000
        assert ds.height == 1000
        data = ds.read(1)
    assert data[500, 100] == 1.0
    assert data[500, 2500] == 2.0
    assert data[500, 4500] == 3.0
    assert _read_meta(out)["bytes"] == out.stat().st_size


def test_outlines_follows_next_link_and_wgs84_bbox(
    server: _Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(query):
        if query.get("startIndex") is None:
            body = {
                "type": "FeatureCollection",
                "features": [{"id": 1}, {"id": 2}],
                "numberMatched": 3,
                "numberReturned": 2,
                "links": [
                    {
                        "rel": "next",
                        "href": server.base + "/outlines?f=json&startIndex=2",
                    }
                ],
            }
        else:
            body = {
                "type": "FeatureCollection",
                "features": [{"id": 3}],
                "numberMatched": 3,
                "numberReturned": 1,
            }
        return 200, {}, json.dumps(body).encode()

    server.routes["/outlines"] = handler
    monkeypatch.setattr(outlines, "ITEMS_URL", server.base + "/outlines")

    cfg = {"bbox": [377550, 275370, 378958, 276650]}
    out = outlines.fetch(cfg, tmp_path)
    assert out == tmp_path / "outlines.json"
    payload = json.loads(out.read_text())
    assert [f["id"] for f in payload["features"]] == [1, 2, 3]
    assert payload["numberReturned"] == 3

    _, query = server.requests[0]
    assert query["f"] == ["json"]
    assert query["limit"] == ["200"]
    lon0, lat0, lon1, lat1 = (float(v) for v in query["bbox"][0].split(","))
    assert lon0 == pytest.approx(-2.331203, abs=1e-5)
    assert lat0 == pytest.approx(52.375905, abs=1e-5)
    assert lon1 == pytest.approx(-2.310602, abs=1e-5)
    assert lat1 == pytest.approx(52.387469, abs=1e-5)
    assert _read_meta(out)["url"].startswith(server.base + "/outlines?")
    assert _read_meta(out)["bytes"] == out.stat().st_size


def test_outlines_uses_startindex_when_no_next_link(
    server: _Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(query):
        start = int(query.get("startIndex", ["0"])[0])
        features = [{"id": start + 1}] if start == 0 else []
        body = {
            "type": "FeatureCollection",
            "features": features,
            "numberMatched": 1,
            "numberReturned": len(features),
        }
        return 200, {}, json.dumps(body).encode()

    server.routes["/outlines"] = handler
    monkeypatch.setattr(outlines, "ITEMS_URL", server.base + "/outlines")
    out = outlines.fetch({"bbox": [0, 0, 10, 10]}, tmp_path)
    assert [f["id"] for f in json.loads(out.read_text())["features"]] == [1]
    assert len(server.requests) == 1


def test_defences_collection_id_and_fetch(
    server: _Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (
        defences.COLLECTION_ID
        == "Spatial_Flood_Defences_Including_Standardised_Attributes"
    )
    assert defences.ITEMS_URL.endswith(
        "/collections/Spatial_Flood_Defences_Including_Standardised_Attributes/items"
    )
    assert "environment.data.gov.uk/spatialdata/" in defences.ITEMS_URL

    body = {
        "type": "FeatureCollection",
        "features": [{"id": "d1"}],
        "numberMatched": 1,
        "numberReturned": 1,
    }
    server.routes["/defences"] = lambda q: (200, {}, json.dumps(body).encode())
    monkeypatch.setattr(defences, "ITEMS_URL", server.base + "/defences")

    out = defences.fetch({"bbox": [377550, 275370, 378958, 276650]}, tmp_path)
    assert out == tmp_path / "defences.json"
    assert [f["id"] for f in json.loads(out.read_text())["features"]] == ["d1"]
    _, query = server.requests[0]
    assert query["f"] == ["json"]
    assert query["limit"] == ["200"]
    assert len(query["bbox"][0].split(",")) == 4
    assert _read_meta(out)["url"].startswith(server.base + "/defences?")


def test_hydrology_per_event_paging(
    server: _Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        hydrology, "READINGS_URL", server.base + "/measures/{measure_id}/readings"
    )
    monkeypatch.setattr(hydrology, "PAGE_LIMIT", 2)

    def handler(query):
        offset = int(query["_offset"][0])
        items = [{"i": i} for i in range(offset, min(offset + 2, 3))]
        return 200, {}, json.dumps({"meta": {"limit": 2}, "items": items}).encode()

    server.routes["/measures/m-flow/readings"] = handler
    server.routes["/measures/m-level/readings"] = handler
    cfg = {
        "gauge": {"flow_measure": "m-flow", "level_measure": "m-level"},
        "events": {
            "nov2000": {"search": ["2000-10-28", "2000-11-12"]},
            "oct1998": {"search": ["1998-10-25", "1998-11-05"]},
        },
    }

    out = hydrology.fetch(cfg, tmp_path)
    assert out == tmp_path
    files = sorted(
        p.name
        for p in tmp_path.glob("hydrology_*.json")
        if not p.name.endswith(".meta.json")
    )
    assert files == [
        "hydrology_nov2000_flow.json",
        "hydrology_nov2000_level.json",
        "hydrology_oct1998_flow.json",
        "hydrology_oct1998_level.json",
    ]
    payload = json.loads((tmp_path / "hydrology_nov2000_flow.json").read_text())
    assert [item["i"] for item in payload["items"]] == [0, 1, 2]

    first_pages = [
        query
        for path, query in server.requests
        if path == "/measures/m-flow/readings" and query["_offset"] == ["0"]
    ]
    assert len(first_pages) == 2
    assert {(q["mineq-date"][0], q["max-date"][0]) for q in first_pages} == {
        ("2000-10-25", "2000-11-15"),
        ("1998-10-22", "1998-11-08"),
    }
    assert all(query["_limit"] == ["2"] for _, query in server.requests)
    for name in files:
        _assert_meta(tmp_path / name, _read_meta(tmp_path / name)["url"])

    n = len(server.requests)
    hydrology.fetch(cfg, tmp_path)
    assert len(server.requests) == n


def test_openmap_follows_redirect(
    server: _Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"PK\x03\x04fake-shapefile-zip"
    server.routes["/oml"] = lambda q: (
        307,
        {"Location": server.base + "/blob/opmplc_essh_so.zip"},
        b"",
    )
    server.routes["/blob/opmplc_essh_so.zip"] = lambda q: (200, {}, payload)
    monkeypatch.setattr(
        os_openmap,
        "DOWNLOAD_URL",
        server.base + "/oml?area={tile}&format=ESRI%C2%AE+Shapefile&redirect",
    )

    out = os_openmap.fetch({"os_tile": "SO"}, tmp_path)
    assert out == tmp_path / "openmap_local_SO.zip"
    assert out.read_bytes() == payload
    meta = _read_meta(out)
    assert meta["url"].startswith(server.base + "/oml?")
    assert "area=SO" in meta["url"]
    assert meta["bytes"] == len(payload)


def _zip_bytes(rows: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("osopenuprn.csv", "\n".join(rows) + "\n")
    return buf.getvalue()


def test_uprn_streams_zip_filters_bbox(
    server: _Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [
        "UPRN,X_COORDINATE,Y_COORDINATE,LATITUDE,LONGITUDE,CLASS",
        "1,377600,275400,52.1,-2.3,R",
        "2,377000,275400,52.1,-2.3,R",
        "3,378900,276600,52.1,-2.3,R",
        "4,379000,275400,52.1,-2.3,R",
    ]
    payload = _zip_bytes(rows)
    server.routes["/uprn"] = lambda q: (200, {}, payload)
    monkeypatch.setattr(os_uprn, "DOWNLOAD_URL", server.base + "/uprn")

    cfg = {"bbox": [377550, 275370, 378958, 276650]}
    monkeypatch.setattr(os_uprn, "BLOCK_SIZE", 64)
    out = os_uprn.fetch(cfg, tmp_path)
    assert out == tmp_path / "uprn.csv"
    assert out.read_text().splitlines() == [rows[0], rows[1], rows[3]]
    assert not list(tmp_path.glob("*.zip"))
    assert server.ranges and all(
        r is not None and r.startswith("bytes=") for r in server.ranges
    )
    meta = _read_meta(out)
    assert meta["url"] == server.base + "/uprn"
    assert meta["bytes"] == out.stat().st_size


def test_bewdley_config_matches_spec() -> None:
    cfg = load_site_config("bewdley")
    assert cfg["site_id"] == "bewdley"
    assert cfg["name"] == "Bewdley"
    assert cfg["river"] == "River Severn"
    assert cfg["bbox"] == [377550, 275370, 378958, 276650]
    assert cfg["dx"] == 8
    assert cfg["render_dx"] == 2
    assert cfg["flow_axis"] == "NS"
    assert cfg["os_tile"] == "SO"
    gauge = cfg["gauge"]
    assert gauge["station_id"] == "2001"
    assert gauge["name"] == "Bewdley"
    assert (
        gauge["level_measure"]
        == "8820d897-a09e-4857-8095-5834fee6962f-level-i-900-m-qualified"
    )
    assert (
        gauge["flow_measure"]
        == "8820d897-a09e-4857-8095-5834fee6962f-flow-i-900-m3s-qualified"
    )
    assert gauge["xy"] is None
    assert gauge["level_datum_m_aod"] == 17.0
    assert cfg["channel"] == {
        "max_z": 19.0,
        "keep": "row_window",
        "row_window_m": 105,
        "bed_depth_m": 1.6,
    }
    assert cfg["boundaries"] == {
        "inflow_edge": "N",
        "outflow_edge": "S",
        "outflow_kind": "stage",
        "outflow_pad_cells": 0,
        "floodplain_edges": "wall",
    }
    assert cfg["manning_n"] == 0.035
    assert cfg["initial_slope"] == pytest.approx(4.03e-4)
    assert cfg["active_max_z"] == 26.0
    assert cfg["max_depth_m"] == 12.0
    assert cfg["dt_s"] == 0.45
    assert cfg["setbacks_m"] == [0, 16, 32, 64, 96]
    assert cfg["screen_hours"] == 6
    events = cfg["events"]
    assert list(events) == ["nov2000", "oct1998", "feb2020"]
    assert events["nov2000"]["search"] == ["2000-10-28", "2000-11-12"]
    assert events["oct1998"]["search"] == ["1998-10-25", "1998-11-05"]
    assert events["feb2020"]["search"] == ["2020-02-15", "2020-03-05"]
    assert events["feb2020"]["validate"] == "auto"
    assert cfg["default_event"] == "nov2000"
    assert len(cfg["climate_allowances"]) == 5
    assert cfg["climate_allowances"][0] == {"label": "2050s central", "uplift_pct": 15}
    assert cfg["climate_allowances"][-1] == {
        "label": "2080s upper end",
        "uplift_pct": 67,
    }
    assert cfg["ea_crest_fallback_m_aod"] == 22.9
    assert cfg["ea_crest_overrides"] == {"164677": 23.3}
    assert cfg["ea_line_ids"]["164677"] == "severnside_north"
    assert cfg["ea_line_ids"]["793197"] == "beales_corner_south"
    assert len(cfg["ea_line_ids"]) == 16
    assert "794671" not in cfg["ea_line_ids"]
    assert len(cfg["limitations"]) == 2


@pytest.mark.network
def test_network_fetch_all_bewdley() -> None:
    cfg = load_site_config("bewdley")
    dest = RAW_ROOT / cfg["site_id"]
    paths = fetch_all(cfg, dest)
    assert all(Path(p).exists() for p in paths)

    for event in cfg["events"]:
        for kind in ("flow", "level"):
            assert (dest / f"hydrology_{event}_{kind}.json").exists()

    with rasterio.open(dest / "lidar.tif") as ds:
        assert ds.width == 1408
        assert ds.height == 1280
        assert ds.count == 1
        assert ds.dtypes == ("float32",)
        assert ds.crs.to_epsg() == 27700
        assert np.isfinite(ds.read(1)).any()

    outline_payload = json.loads((dest / "outlines.json").read_text())
    assert outline_payload["features"]
    assert all("start_date" in f["properties"] for f in outline_payload["features"])

    defence_payload = json.loads((dest / "defences.json").read_text())
    assert defence_payload["features"]
    required = {
        "asset_id",
        "asset_sub_type",
        "bank",
        "actual_dcl",
        "effective_cl",
        "design_sop",
        "asset_start_date",
    }
    assert all(required <= set(f["properties"]) for f in defence_payload["features"])

    for event, spec in cfg["events"].items():
        for kind in ("flow", "level"):
            path = dest / f"hydrology_{event}_{kind}.json"
            items = json.loads(path.read_text())["items"]
            assert items
            dates = [item["dateTime"][:10] for item in items]
            start = datetime.fromisoformat(spec["search"][0]).date()
            end = datetime.fromisoformat(spec["search"][1]).date()
            padded_start = start - timedelta(days=3)
            padded_end = end + timedelta(days=3)
            assert all(
                padded_start.isoformat() <= d <= padded_end.isoformat() for d in dates
            )
            assert any(start.isoformat() <= d <= end.isoformat() for d in dates)

    zip_path = dest / f"openmap_local_{cfg['os_tile']}.zip"
    with zipfile.ZipFile(zip_path) as zf:
        names = [n.lower() for n in zf.namelist()]
    assert any(n.endswith("_building.shp") for n in names)

    with (dest / "uprn.csv").open(newline="") as fh:
        rows = list(csv.reader(fh))
    header = rows[0]
    x_col = header.index("X_COORDINATE")
    y_col = header.index("Y_COORDINATE")
    # Verified against the full 41,756,118-row GB CSV (Dec 2026 release):
    # 1,357 UPRNs fall inside the Bewdley bbox.
    assert 1300 <= len(rows) - 1 <= 1400
    assert len({row[0] for row in rows[1:]}) == len(rows) - 1
    x0, y0, x1, y1 = cfg["bbox"]
    for row in rows[1:]:
        assert x0 <= float(row[x_col]) <= x1
        assert y0 <= float(row[y_col]) <= y1

    outputs = [
        dest / "lidar.tif",
        dest / "outlines.json",
        dest / "defences.json",
        dest / f"openmap_local_{cfg['os_tile']}.zip",
        dest / "uprn.csv",
        *[
            dest / f"hydrology_{event}_{kind}.json"
            for event in cfg["events"]
            for kind in ("flow", "level")
        ],
    ]
    for path in outputs:
        meta = _read_meta(path)
        assert meta["url"].startswith("https://")
        assert meta["bytes"] == path.stat().st_size
        assert meta["fetched_utc"].endswith("Z")
