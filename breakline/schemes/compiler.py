"""Scheme compiler: elements -> modified DEM, footprint, stats and diagnostics (ENGINE §6)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from rasterio.features import rasterize
from rasterio.transform import from_origin
from shapely.geometry import LineString, mapping

from breakline.contracts import (
    BankElement,
    Diagnostic,
    ElementKind,
    ElementStats,
    PolylineElement,
    Scheme,
)
from breakline.schemes.geometry import (
    TIE_IN_MAX_M,
    bank_segment,
    offset_landward,
    tie_in,
)
from breakline.schemes.templates import CREST_RAISES_M, template_catalogue
from breakline.sites.sitepack import SitePack

MAX_ELEMENTS = 6
MIN_LENGTH_CELLS = 3
MAX_CHANNEL_FRACTION = 0.20
MIN_CREST_ABOVE_MEDIAN_M = 0.3
MAX_HEIGHT_M = {"wall": 3.0, "embankment": 3.0, "demountable": 2.25}
FLOAT32_MAX = float(np.finfo(np.float32).max)
EPS = 1e-9


@dataclass(frozen=True)
class TemplatePart:
    """One constituent EA asset of a compiled template, for costing."""

    asset_id: str
    kind: ElementKind
    crest_m_aod: float  # pack crest + raise
    length_m: float  # full asset length, including any off-grid part
    mean_height_m: float
    max_height_m: float
    footprint_cells: int


@dataclass
class CompiledScheme:
    scheme_id: str
    dem: np.ndarray  # float32, modified copy
    footprint: np.ndarray  # bool [rows, cols]
    element_cells: list[np.ndarray]  # flat indices per element (main line + tie-ins)
    element_lines: list[LineString]
    stats: list[ElementStats]
    diagnostics: list[Diagnostic]  # source="compiler"
    # Element index -> constituents, for template elements only.
    template_parts: dict[int, list[TemplatePart]] = field(default_factory=dict)

    @property
    def feasible(self) -> bool:
        return not any(d.severity == "critical" for d in self.diagnostics)


def _rasterise(geometry, grid) -> np.ndarray:
    transform = from_origin(grid.x0, grid.y_top, grid.dx, grid.dx)
    mask = rasterize(
        [(mapping(geometry), 1)],
        out_shape=(grid.rows, grid.cols),
        transform=transform,
        fill=0,
        all_touched=True,
        dtype="uint8",
    )
    return mask.astype(bool)


def _rasterise_element(line: LineString, kind: str, grid) -> np.ndarray:
    """Rasterise an element line; embankments are buffered by dx (ENGINE §6)."""
    geometry = line.buffer(grid.dx) if kind == "embankment" else line
    return _rasterise(geometry, grid)


def _join_line(
    main: LineString,
    start_tie: LineString | None,
    end_tie: LineString | None,
) -> LineString:
    coords: list[tuple[float, float]] = []
    if start_tie is not None:
        coords.extend((float(x), float(y)) for x, y in reversed(list(start_tie.coords)))
        coords.extend((float(x), float(y)) for x, y in list(main.coords)[1:])
    else:
        coords.extend((float(x), float(y)) for x, y in main.coords)
    if end_tie is not None:
        coords.extend((float(x), float(y)) for x, y in list(end_tie.coords)[1:])
    return LineString(coords)


def _point_at(line: LineString, fraction: float) -> tuple[float, float]:
    point = line.interpolate(fraction, normalized=True)
    return (float(point.x), float(point.y))


def _cell_centroid(flat: np.ndarray, grid) -> tuple[float, float]:
    cols = flat % grid.cols
    rows = flat // grid.cols
    return (
        float(grid.x0 + (cols.mean() + 0.5) * grid.dx),
        float(grid.y_top - (rows.mean() + 0.5) * grid.dx),
    )


def _building_map(site: SitePack) -> dict[int, list[int]]:
    cells = site.building_cells
    mapping_cells: dict[int, list[int]] = {}
    for building in range(len(cells.bld_ptr) - 1):
        start = int(cells.bld_ptr[building])
        stop = int(cells.bld_ptr[building + 1])
        for cell in cells.bld_cells[start:stop]:
            mapping_cells.setdefault(int(cell), []).append(building)
    return mapping_cells


def _invalid_crest_code(crest: float) -> str | None:
    """Return a critical diagnostic code for a crest that cannot be applied."""
    if not math.isfinite(crest):
        return "crest_too_low"
    if crest > FLOAT32_MAX:
        return "crest_too_high"
    if crest < -FLOAT32_MAX:
        return "crest_too_low"
    return None


def _fmt_m(value: float) -> str:
    """Format a height for a diagnostic message, short for extreme values."""
    if abs(value) < 1e6:
        return f"{value:.1f}"
    return f"{value:.1e}"


def _invalid_crest_message(crest: float, loc_text: str) -> str:
    if not math.isfinite(crest):
        return f"Crest is not a finite number at {loc_text}"
    return f"Crest {crest:.1e} m is outside the float32 range at {loc_text}"


def _inside_bbox(site: SitePack, x: float, y: float) -> bool:
    grid = site.manifest.grid
    x_max = grid.x0 + grid.cols * grid.dx
    y_min = grid.y_top - grid.rows * grid.dx
    return grid.x0 <= x <= x_max and y_min <= y <= grid.y_top


def compile_scheme(site: SitePack, scheme: Scheme) -> CompiledScheme:
    """Compile a scheme onto a copy of the site DEM (ENGINE §6)."""
    grid = site.manifest.grid
    elements: list[BankElement | PolylineElement] = [
        *scheme.bank_elements,
        *scheme.polyline_elements,
    ]
    dem = site.dem.copy()
    footprint = np.zeros((grid.rows, grid.cols), dtype=bool)
    element_cells: list[np.ndarray] = []
    element_lines: list[LineString] = []
    stats: list[ElementStats] = []
    diagnostics: list[Diagnostic] = []

    def add(
        code: str,
        severity: str,
        index: int | None,
        message: str,
        location: tuple[float, float] | None = None,
        value: float | None = None,
    ) -> None:
        diagnostics.append(
            Diagnostic(
                code=code,
                severity=severity,
                source="compiler",
                element_index=index,
                message=message,
                location=location,
                value=value,
            )
        )

    # Templates come only from the pack catalogue; an unknown ID or raise is invalid input.
    templates = list(scheme.template_elements)
    catalogue = template_catalogue(site) if templates else {}
    seen: set[str] = set()
    for template in templates:
        if not isinstance(template.template_id, str) or (
            template.template_id not in catalogue
        ):
            raise ValueError(
                f"unknown template_id {template.template_id!r} for site "
                f"{site.manifest.site_id}"
            )
        if template.template_id in seen:
            raise ValueError(f"duplicate template_id {template.template_id!r}")
        seen.add(template.template_id)
        if template.crest_raise_m not in CREST_RAISES_M:
            raise ValueError(
                f"crest_raise_m {template.crest_raise_m!r} is not one of {CREST_RAISES_M}"
            )

    # EA assets are as-built ground truth, and the EA baseline has more than 6 of them.
    counted = len(templates) + sum(
        1
        for element in elements
        if not (isinstance(element, PolylineElement) and element.source == "ea_asset")
    )
    if counted > MAX_ELEMENTS:
        add(
            "too_many_elements",
            "critical",
            None,
            f"Scheme has {counted} elements; the maximum is {MAX_ELEMENTS}",
            value=float(counted),
        )
        return CompiledScheme(
            scheme_id=scheme.scheme_id,
            dem=dem,
            footprint=footprint,
            element_cells=element_cells,
            element_lines=element_lines,
            stats=stats,
            diagnostics=diagnostics,
        )

    building_map = _building_map(site)
    bank_lengths = {info.bank: info.length_m for info in site.manifest.banks}

    for index, element in enumerate(elements):
        is_bank = isinstance(element, BankElement)
        # As-built EA assets are ground truth: diagnostics that would make the EA
        # baseline infeasible are warnings for them (ENGINE §6 step 11).
        is_ea = isinstance(element, PolylineElement) and element.source == "ea_asset"
        if is_bank:
            assert isinstance(element, BankElement)
            bank = element.bank
            length = bank_lengths[bank]
            chainage_ok = 0.0 <= element.from_ch_m < element.to_ch_m <= length
            invalid = False
            if element.setback_m not in site.manifest.setbacks_m:
                mid_ch = (element.from_ch_m + element.to_ch_m) / 2
                location = None
                if chainage_ok:
                    location = _point_at(
                        bank_segment(site, bank, element.from_ch_m, element.to_ch_m),
                        0.5,
                    )
                add(
                    "bad_setback",
                    "critical",
                    index,
                    f"Setback {element.setback_m} m is not allowed on "
                    f"{bank} bank at ch {mid_ch:.0f} m "
                    f"(allowed: {site.manifest.setbacks_m})",
                    location=location,
                    value=float(element.setback_m),
                )
                invalid = True
            if not chainage_ok:
                add(
                    "bad_chainage",
                    "critical",
                    index,
                    f"Chainage {element.from_ch_m:.0f}–{element.to_ch_m:.0f} m "
                    f"is invalid for bank length {length:.0f} m",
                    value=float(element.to_ch_m - element.from_ch_m),
                )
                invalid = True
            elif element.to_ch_m - element.from_ch_m < MIN_LENGTH_CELLS * grid.dx - EPS:
                length_m = element.to_ch_m - element.from_ch_m
                add(
                    "too_short",
                    "critical",
                    index,
                    f"Length {length_m:.1f} m is under the 3-cell minimum "
                    f"{MIN_LENGTH_CELLS * grid.dx:.0f} m at ch {element.from_ch_m:.0f} m",
                    value=float(length_m),
                )
                invalid = True
            if invalid:
                continue

            crest_code = _invalid_crest_code(element.crest_m_aod)
            if crest_code is not None:
                add(
                    crest_code,
                    "critical",
                    index,
                    _invalid_crest_message(
                        element.crest_m_aod,
                        f"ch {(element.from_ch_m + element.to_ch_m) / 2:.0f} m",
                    ),
                )
                continue

            seg = bank_segment(site, bank, element.from_ch_m, element.to_ch_m)
            try:
                main_line = offset_landward(seg, bank, element.setback_m)
            except ValueError:
                seg_mid = _point_at(seg, 0.5)
                add(
                    "bad_setback",
                    "critical",
                    index,
                    f"Setback {element.setback_m} m leaves no line at "
                    f"ch {(element.from_ch_m + element.to_ch_m) / 2:.0f} m",
                    location=seg_mid,
                    value=float(element.setback_m),
                )
                continue
            end_chainages = {
                "start": element.from_ch_m,
                "end": element.to_ch_m,
            }
            start_tie = tie_in(site, main_line, bank, "start", element.crest_m_aod)
            end_tie = tie_in(site, main_line, bank, "end", element.crest_m_aod)
            mid = _point_at(main_line, 0.5)

            def place(end: str) -> str:
                return f"ch {end_chainages[end]:.0f} m"

            loc_text = f"ch {(element.from_ch_m + element.to_ch_m) / 2:.0f} m"

            def end_location(end: str) -> tuple[float, float]:
                coords = list(main_line.coords)
                xy = coords[0] if end == "start" else coords[-1]
                return (float(xy[0]), float(xy[1]))
        else:
            assert isinstance(element, PolylineElement)
            bad_vertex = next(
                (xy for xy in element.coords if not _inside_bbox(site, xy[0], xy[1])),
                None,
            )
            if bad_vertex is not None:
                add(
                    "outside_domain",
                    "warning" if is_ea else "critical",
                    index,
                    f"Vertex ({bad_vertex[0]:.0f}, {bad_vertex[1]:.0f}) m "
                    "lies outside the grid",
                    location=(float(bad_vertex[0]), float(bad_vertex[1])),
                )
                if not is_ea:
                    continue

            crest_code = _invalid_crest_code(element.crest_m_aod)
            if crest_code is not None:
                add(
                    crest_code,
                    "critical",
                    index,
                    _invalid_crest_message(
                        element.crest_m_aod,
                        f"({float(element.coords[0][0]):.0f}, "
                        f"{float(element.coords[0][1]):.0f}) m",
                    ),
                )
                continue

            main_line = LineString(element.coords)
            start_tie = None
            end_tie = None
            mid = (
                _point_at(main_line, 0.5)
                if main_line.length > 0
                else (
                    float(element.coords[0][0]),
                    float(element.coords[0][1]),
                )
            )

            def place(end: str) -> str:
                coords = list(main_line.coords)
                xy = coords[0] if end == "start" else coords[-1]
                return f"({float(xy[0]):.0f}, {float(xy[1]):.0f}) m"

            loc_text = f"({mid[0]:.0f}, {mid[1]:.0f}) m"

            def end_location(end: str) -> tuple[float, float]:
                coords = list(main_line.coords)
                xy = coords[0] if end == "start" else coords[-1]
                return (float(xy[0]), float(xy[1]))

        # Step 4 tie-in warnings (bank elements only).
        if is_bank:
            for end, tie in (("start", start_tie), ("end", end_tie)):
                if tie is None:
                    add(
                        "open_end",
                        "warning",
                        index,
                        f"{'Start' if end == 'start' else 'End'} end at "
                        f"{place(end)} not tied to high ground within "
                        f"{TIE_IN_MAX_M:.0f} m "
                        f"(crest {_fmt_m(element.crest_m_aod)} m)",
                        location=end_location(end),
                    )
        final_line = _join_line(main_line, start_tie, end_tie)

        # Step 5: rasterise the final geometry (embankments buffered by dx).
        raw_mask = _rasterise_element(final_line, element.kind, grid)
        main_mask = _rasterise_element(main_line, element.kind, grid)
        raw_total = int(raw_mask.sum())
        if raw_total == 0:
            # A line lying on the east/south grid boundary covers no cells.
            add(
                "outside_domain",
                "warning" if is_ea else "critical",
                index,
                f"Element covers no grid cells at {loc_text}",
                location=mid,
            )
            if not is_ea:
                continue
        channel_in_raw = int((raw_mask & site.channel).sum())
        channel_fraction = channel_in_raw / raw_total if raw_total else 0.0
        if channel_fraction > MAX_CHANNEL_FRACTION + 1e-12:
            add(
                "crosses_channel",
                "warning" if is_ea else "critical",
                index,
                f"Crosses channel: {channel_in_raw} of {raw_total} cells "
                f"({channel_fraction:.0%}) at {loc_text}",
                location=mid,
                value=channel_fraction,
            )

        # Step 6: remove channel cells from the element and the footprint.
        mask = raw_mask & ~site.channel
        main_mask = main_mask & ~site.channel
        flat_cells = np.flatnonzero(mask.ravel()).astype(np.int64)
        main_flat = np.flatnonzero(main_mask.ravel()).astype(np.int64)

        # Step 7: buildings.
        overlap_cells = [int(c) for c in flat_cells if int(c) in building_map]
        building_count = len({b for c in overlap_cells for b in building_map[c]})
        if building_count:
            severity = (
                "critical" if len(overlap_cells) >= 2 and not is_ea else "warning"
            )
            overlap_arr = np.array(overlap_cells, dtype=np.int64)
            location = _cell_centroid(overlap_arr, grid)
            noun = "building" if building_count == 1 else "buildings"
            cell_noun = "cell" if len(overlap_cells) == 1 else "cells"
            main_overlap = {int(c) for c in main_flat if int(c) in building_map}
            tie_overlap = set(overlap_cells) - main_overlap
            sources: list[str] = []
            if main_overlap:
                sources.append("main line")
            if tie_overlap:
                tie_masks: list[tuple[str, set[int]]] = []
                for end, tie in (("start", start_tie), ("end", end_tie)):
                    if tie is None:
                        continue
                    tie_mask = (
                        _rasterise_element(tie, element.kind, grid) & ~site.channel
                    )
                    tie_masks.append(
                        (end, {int(c) for c in np.flatnonzero(tie_mask.ravel())})
                    )
                matched: set[int] = set()
                for end, cells in tie_masks:
                    if tie_overlap & cells:
                        sources.append(f"{end} tie-in")
                        matched |= tie_overlap & cells
                if tie_overlap - matched:
                    sources.append("tie-in")
            add(
                "crosses_building",
                severity,
                index,
                f"Crosses {building_count} {noun} ({len(overlap_cells)} {cell_noun}) "
                f"at {loc_text} ({', '.join(sources)})",
                location=location,
                value=float(building_count),
            )

        # Step 8: heights from the main line's cells.
        if main_flat.size:
            g_main = site.dem.ravel()[main_flat].astype(np.float64)
            median_g = float(np.median(g_main))
            p5_g = float(np.percentile(g_main, 5))
            margin = element.crest_m_aod - median_g
            if margin < MIN_CREST_ABOVE_MEDIAN_M - EPS:
                severity = "warning" if is_ea else "critical"
                if margin >= 0:
                    relation = f"only {_fmt_m(margin)} m above ground"
                else:
                    relation = f"{_fmt_m(abs(margin))} m below ground"
                add(
                    "crest_too_low",
                    severity,
                    index,
                    f"Crest {_fmt_m(element.crest_m_aod)} m is {relation} at "
                    f"{loc_text} (min {MIN_CREST_ABOVE_MEDIAN_M:.1f} m)",
                    location=mid,
                    value=margin,
                )
            height_above_ground = element.crest_m_aod - p5_g
            if height_above_ground > MAX_HEIGHT_M[element.kind] + EPS:
                severity = "warning" if is_ea else "critical"
                add(
                    "crest_too_high",
                    severity,
                    index,
                    f"Crest {_fmt_m(element.crest_m_aod)} m is "
                    f"{_fmt_m(height_above_ground)} m above ground at {loc_text} "
                    f"(max {MAX_HEIGHT_M[element.kind]:.2f} m for {element.kind}s)",
                    location=mid,
                    value=height_above_ground,
                )

        # Step 9: apply on the modified copy.
        if flat_cells.size:
            dem.ravel()[flat_cells] = np.maximum(
                dem.ravel()[flat_cells], element.crest_m_aod
            )
        footprint.ravel()[flat_cells] = True

        # Step 10: stats.
        if flat_cells.size:
            heights = np.maximum(
                0.0,
                element.crest_m_aod - site.dem.ravel()[flat_cells].astype(np.float64),
            )
            mean_height = float(heights.mean())
            max_height = float(heights.max())
        else:
            mean_height = 0.0
            max_height = 0.0
        element_cells.append(flat_cells)
        element_lines.append(final_line)
        stats.append(
            ElementStats(
                index=index,
                kind=element.kind,
                length_m=float(final_line.length),
                mean_height_m=mean_height,
                max_height_m=max_height,
                footprint_cells=int(flat_cells.size),
                line=[(float(x), float(y)) for x, y in final_line.coords],
            )
        )

    # Step 13: templates. As-built geometry from the pack, so building, channel
    # and low-crest checks are warnings and the raise bound replaces the height check.
    template_parts: dict[int, list[TemplatePart]] = {}
    ground = site.dem.ravel().astype(np.float64)
    for offset, template in enumerate(templates):
        index = len(elements) + offset
        line = catalogue[template.template_id]
        mid = _point_at(line.line, 0.5)
        loc_text = f"({mid[0]:.0f}, {mid[1]:.0f}) m"
        cell_crest = np.full(grid.rows * grid.cols, -np.inf)
        raw_mask = np.zeros((grid.rows, grid.cols), dtype=bool)
        parts: list[TemplatePart] = []
        lowest: tuple[float, str] | None = None
        outside: tuple[float, float] | None = None
        for asset in line.assets:
            geometry = asset["geometry"]
            crest = float(asset["crest_m_aod"]) + template.crest_raise_m
            if outside is None:
                outside = next(
                    (
                        (float(x), float(y))
                        for part in getattr(geometry, "geoms", [geometry])
                        for x, y in part.coords
                        if not _inside_bbox(site, x, y)
                    ),
                    None,
                )
            mask = _rasterise_element(geometry, asset["kind"], grid)
            raw_mask |= mask
            cells = np.flatnonzero((mask & ~site.channel).ravel())
            cell_crest[cells] = np.maximum(cell_crest[cells], crest)
            heights = np.maximum(0.0, crest - ground[cells])
            if cells.size:
                margin = crest - float(np.median(ground[cells]))
                if lowest is None or margin < lowest[0]:
                    lowest = (margin, str(asset["asset_id"]))
            parts.append(
                TemplatePart(
                    asset_id=str(asset["asset_id"]),
                    kind=asset["kind"],
                    crest_m_aod=crest,
                    length_m=float(geometry.length),
                    mean_height_m=float(heights.mean()) if cells.size else 0.0,
                    max_height_m=float(heights.max()) if cells.size else 0.0,
                    footprint_cells=int(cells.size),
                )
            )

        if outside is not None:
            add(
                "outside_domain",
                "warning",
                index,
                f"Extends past the grid at ({outside[0]:.0f}, {outside[1]:.0f}) m; "
                "assumes it ties in beyond the model boundary",
                location=outside,
            )
        raw_total = int(raw_mask.sum())
        channel_in_raw = int((raw_mask & site.channel).sum())
        if raw_total and channel_in_raw / raw_total > MAX_CHANNEL_FRACTION + 1e-12:
            add(
                "crosses_channel",
                "warning",
                index,
                f"Crosses channel: {channel_in_raw} of {raw_total} cells "
                f"({channel_in_raw / raw_total:.0%}) at {loc_text}",
                location=mid,
                value=channel_in_raw / raw_total,
            )
        flat_cells = np.flatnonzero(np.isfinite(cell_crest)).astype(np.int64)
        overlap_cells = [int(c) for c in flat_cells if int(c) in building_map]
        building_count = len({b for c in overlap_cells for b in building_map[c]})
        if building_count:
            noun = "building" if building_count == 1 else "buildings"
            cell_noun = "cell" if len(overlap_cells) == 1 else "cells"
            add(
                "crosses_building",
                "warning",
                index,
                f"Crosses {building_count} {noun} ({len(overlap_cells)} {cell_noun}) "
                f"at {loc_text} (template line)",
                location=_cell_centroid(np.array(overlap_cells, dtype=np.int64), grid),
                value=float(building_count),
            )
        if lowest is not None and lowest[0] < MIN_CREST_ABOVE_MEDIAN_M - EPS:
            relation = (
                f"only {_fmt_m(lowest[0])} m above ground"
                if lowest[0] >= 0
                else f"{_fmt_m(abs(lowest[0]))} m below ground"
            )
            add(
                "crest_too_low",
                "warning",
                index,
                f"Crest of asset {lowest[1]} is {relation} on the template at "
                f"{loc_text} (min {MIN_CREST_ABOVE_MEDIAN_M:.1f} m)",
                location=mid,
                value=lowest[0],
            )

        crests = cell_crest[flat_cells]
        dem.ravel()[flat_cells] = np.maximum(dem.ravel()[flat_cells], crests)
        footprint.ravel()[flat_cells] = True
        heights = np.maximum(0.0, crests - ground[flat_cells])
        element_cells.append(flat_cells)
        element_lines.append(line.line)
        template_parts[index] = parts
        stats.append(
            ElementStats(
                index=index,
                kind=line.kind,
                template_id=line.template_id,
                length_m=line.length_m,
                mean_height_m=float(heights.mean()) if flat_cells.size else 0.0,
                max_height_m=float(heights.max()) if flat_cells.size else 0.0,
                footprint_cells=int(flat_cells.size),
                line=[(float(x), float(y)) for x, y in line.line.coords],
            )
        )

    return CompiledScheme(
        scheme_id=scheme.scheme_id,
        dem=dem,
        footprint=footprint,
        element_cells=element_cells,
        element_lines=element_lines,
        stats=stats,
        diagnostics=diagnostics,
        template_parts=template_parts,
    )
