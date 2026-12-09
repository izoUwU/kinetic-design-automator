#!/usr/bin/env python3
"""
Graphene ballistic diode (Tesla-valve / funnel) mask generator for Heidelberg
uMLA / MLA 150, extending kinetic_design_automator layer conventions.

Layer map (matches kinetic_design_automator):
  1  — alignment / fiducial etch (crosshairs, triangles)
  2  — metal (Cr/Au contacts, pads, bus)
  3  — reserved crosshair overlay (optional)
  4  — chip border
 12  — plasma / graphene etch (diode channel keep-out = brightfield inverse handled in process notes)
 15  — graphene / stack outline (transfer target window)
 16  — graphene channel keep (device body after etch)

Paper CDs (Nguyen et al., Nano Energy 2025; Nguyen et al., npj 2D Mater. 2021):
  neck ~150–175 nm, channel ~2 µm, L ~6 µm, taper ~30°, BN/Gr/BN on Si/SiO2.
uMLA target: min feature 2.0 µm — neck must be relaxed; true paper neck needs e-beam.
"""

from __future__ import annotations

import copy
import json
import math
import os
import sys
from dataclasses import asdict, dataclass, field
from typing import Iterable, List, Sequence, Tuple

try:
    import klayout.db as pya
except ImportError:  # pragma: no cover
    import pya  # type: ignore

# Reuse automator helpers when available (same process as main.py).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from kinetic_design_automator import (
        GLOBAL_PARAMS,
        create_text,
        get_dbu_converter,
    )
except ImportError:  # pragma: no cover
    GLOBAL_PARAMS = {"dbu_um": 0.001}

    def get_dbu_converter(layout):
        dbu = layout.dbu

        def tod(um):
            return int(round(float(um) / dbu))

        return tod

    def create_text(*args, **kwargs):
        return None


Point = Tuple[float, float]
Poly = List[Point]


@dataclass
class DiodeGeometry:
    """One Tesla-funnel diode stage chain (µm)."""

    name: str
    neck_um: float
    channel_um: float
    stage_length_um: float
    n_stages: int = 3
    taper_deg: float = 30.0
    lead_width_um: float = 10.0
    lead_length_um: float = 40.0
    min_feature_um: float = 2.0
    notes: str = ""

    @property
    def total_channel_length_um(self) -> float:
        return self.n_stages * self.stage_length_um + 2 * self.lead_length_um


@dataclass
class ChipParams:
    boundary_um: float = 10000.0
    boundary_width_um: float = 1.0
    pad_um: float = 200.0
    bus_width_um: float = 20.0
    crosshair_length_um: float = 400.0
    crosshair_width_um: float = 10.0
    triangle_um: float = 200.0
    device_pitch_x_um: float = 800.0
    device_pitch_y_um: float = 600.0
    array_nx: int = 4
    array_ny: int = 3
    sample_name: str = "GD_uMLA"
    dbu_um: float = 0.001


# Paper reference (e-beam) vs optical-relaxed (uMLA ≥ 2 µm).
PAPER_DIODE = DiodeGeometry(
    name="paper_ebeam",
    neck_um=0.150,
    channel_um=2.0,
    stage_length_um=2.5,
    n_stages=3,
    taper_deg=30.0,
    lead_width_um=2.0,
    lead_length_um=6.0,
    min_feature_um=0.150,
    notes="Nguyen Nano Energy 2025 FESEM neck ~150 nm; 2021 Device D ~175 nm.",
)

UMLA_DIODE = DiodeGeometry(
    name="umla_relaxed",
    neck_um=2.0,
    channel_um=10.0,
    stage_length_um=20.0,
    n_stages=3,
    taper_deg=30.0,
    lead_width_um=10.0,
    lead_length_um=40.0,
    min_feature_um=2.0,
    notes="Scaled for Heidelberg uMLA/MLA150 min advertised feature ~2 µm.",
)


def _funnel_stage_polygon(
    x0: float,
    y_center: float,
    length: float,
    wide: float,
    neck: float,
    forward_left_to_right: bool = True,
) -> Poly:
    """Asymmetric funnel: wide → neck (forward). Returns outer outline of graphene keep."""
    half_w = wide / 2.0
    half_n = neck / 2.0
    # Straight bottom wall; tapered top wall (Tesla-inspired ratchet).
    if forward_left_to_right:
        return [
            (x0, y_center - half_w),
            (x0 + length, y_center - half_n),
            (x0 + length, y_center + half_n),
            (x0, y_center + half_w),
        ]
    return [
        (x0, y_center - half_n),
        (x0 + length, y_center - half_w),
        (x0 + length, y_center + half_w),
        (x0, y_center + half_n),
    ]


def build_tesla_channel_polygon(geo: DiodeGeometry, origin: Point = (0.0, 0.0)) -> Poly:
    """
    Build a multi-stage Tesla-funnel graphene keep polygon.

    Forward direction is +x (left → right). Each stage funnels wide→neck, then
    a short neck throat, then re-expands into the next stage pocket.
    """
    ox, oy = origin
    pts_bottom: List[Point] = []
    pts_top: List[Point] = []

    x = ox
    # Left lead
    half_lead = geo.lead_width_um / 2.0
    half_ch = geo.channel_um / 2.0
    half_neck = geo.neck_um / 2.0
    pts_bottom.append((x, oy - half_lead))
    pts_top.append((x, oy + half_lead))
    x += geo.lead_length_um
    pts_bottom.append((x, oy - half_ch))
    pts_top.append((x, oy + half_ch))

    stage = geo.stage_length_um
    throat = max(geo.neck_um, geo.min_feature_um)  # axial throat length
    for _ in range(geo.n_stages):
        # Taper wide → neck
        x_mid = x + stage * 0.75
        x_end = x + stage
        pts_bottom.append((x_mid, oy - half_neck))
        pts_top.append((x_mid, oy + half_ch * 0.15))  # sharp reverse pocket
        # Tesla side-loop island is a cutout; keep outer wall with reverse tooth
        pts_bottom.append((x_end, oy - half_neck))
        pts_top.append((x_end, oy + half_neck))
        # Throat
        x_th = x_end + throat
        pts_bottom.append((x_th, oy - half_neck))
        pts_top.append((x_th, oy + half_neck))
        # Re-expand for next stage
        x = x_th + stage * 0.1
        pts_bottom.append((x, oy - half_ch))
        pts_top.append((x, oy + half_ch))

    # Right lead
    x_r = x + geo.lead_length_um
    pts_bottom.append((x_r, oy - half_lead))
    pts_top.append((x_r, oy + half_lead))

    outline = pts_bottom + list(reversed(pts_top))
    return outline


def build_tesla_island_polygons(geo: DiodeGeometry, origin: Point = (0.0, 0.0)) -> List[Poly]:
    """Triangular reverse-flow islands (plasma etch remove) inside each stage."""
    ox, oy = origin
    islands: List[Poly] = []
    x = ox + geo.lead_length_um
    half_ch = geo.channel_um / 2.0
    half_neck = geo.neck_um / 2.0
    stage = geo.stage_length_um
    throat = max(geo.neck_um, geo.min_feature_um)
    tip_clearance = max(geo.neck_um, geo.min_feature_um)

    for _ in range(geo.n_stages):
        # Island sits against top wall, tip points toward neck (blocks reverse).
        x0 = x + stage * 0.15
        x1 = x + stage * 0.72
        tip_x = x + stage * 0.78
        tip_y = oy + half_neck + tip_clearance
        base_y = oy + half_ch
        # Ensure island features ≥ min_feature
        if (base_y - tip_y) < geo.min_feature_um:
            tip_y = base_y - geo.min_feature_um
        if (x1 - x0) < geo.min_feature_um:
            x1 = x0 + geo.min_feature_um
        islands.append(
            [
                (x0, base_y),
                (x1, base_y),
                (tip_x, tip_y),
            ]
        )
        x = x + stage + throat + stage * 0.1
    return islands


def _poly_to_region(layout, poly: Poly, tod) -> "pya.Region":
    pts = [pya.Point(tod(x), tod(y)) for x, y in poly]
    sp = pya.SimplePolygon(pts)
    return pya.Region(sp)


def _insert_poly(cell, layer, poly: Poly, tod) -> None:
    pts = [pya.Point(tod(x), tod(y)) for x, y in poly]
    cell.shapes(layer).insert(pya.SimplePolygon(pts))


def _insert_box(cell, layer, x0, y0, x1, y1, tod) -> None:
    cell.shapes(layer).insert(pya.Box(tod(x0), tod(y0), tod(x1), tod(y1)))


def _crosshair(cell, layer, cx, cy, length, width, tod) -> None:
    half_l, half_w = length / 2.0, width / 2.0
    _insert_box(cell, layer, cx - half_l, cy - half_w, cx + half_l, cy + half_w, tod)
    _insert_box(cell, layer, cx - half_w, cy - half_l, cx + half_w, cy + half_l, tod)


def feasibility_report(paper: DiodeGeometry, optical: DiodeGeometry, umla_min_um: float = 2.0) -> dict:
    lambda_mfp_um = 0.7  # Nguyen 2021 estimate for high-μ encapsulated graphene
    paper_ok_optical = paper.neck_um >= umla_min_um
    optical_ballistic = optical.neck_um <= lambda_mfp_um
    verdict = "NO"
    detail = (
        f"Paper neck {paper.neck_um*1000:.0f} nm << uMLA min {umla_min_um} µm; "
        f"ballistic diode requires d_neck ≲ λ_MFP (~{lambda_mfp_um} µm)."
    )
    if paper_ok_optical and optical_ballistic:
        verdict = "YES"
        detail = "All critical CDs clear uMLA min feature and ballistic criterion."
    elif optical.neck_um >= umla_min_um:
        verdict = "CONDITIONAL"
        detail = (
            "Chip-scale layers (alignment, pads, transfer window, coarse leads) and a "
            f"relaxed {optical.neck_um} µm neck are uMLA-printable, but paper-equivalent "
            f"ballistic rectification still needs e-beam for ~{paper.neck_um*1000:.0f} nm necks "
            f"(λ_MFP ~{lambda_mfp_um} µm)."
        )
    return {
        "verdict": verdict,
        "umla_min_feature_um": umla_min_um,
        "lambda_mfp_um": lambda_mfp_um,
        "paper_neck_um": paper.neck_um,
        "optical_neck_um": optical.neck_um,
        "paper_printable_on_umla": paper_ok_optical,
        "optical_meets_ballistic_criterion": optical_ballistic,
        "detail": detail,
        "needs_ebeam": [
            "Graphene/hBN channel etch at paper neck (~150–175 nm)",
            "Any Tesla island tip/gap intended to stay ≲ λ_MFP (~0.7 µm)",
            "Optional: fine edge definition for specular scattering",
        ],
        "umla_ok": [
            "Global / quadrant alignment crosshairs (400×10 µm)",
            "Cr/Au probe pads (200×200 µm) and ≥10 µm buslines",
            "Graphene transfer / stack outline window",
            f"Relaxed optical diode body with min feature ≥ {umla_min_um} µm",
        ],
    }


def create_diode_chip(
    output_dir: str,
    chip: ChipParams | None = None,
    optical: DiodeGeometry | None = None,
    paper: DiodeGeometry | None = None,
) -> dict:
    chip = chip or ChipParams()
    optical = optical or UMLA_DIODE
    paper = paper or PAPER_DIODE
    os.makedirs(output_dir, exist_ok=True)

    layout = pya.Layout()
    layout.dbu = chip.dbu_um
    tod = get_dbu_converter(layout)

    layers = {
        "align": layout.layer(pya.LayerInfo(1, 0, "align")),
        "metal": layout.layer(pya.LayerInfo(2, 0, "metal")),
        "crosshairs": layout.layer(pya.LayerInfo(3, 0, "crosshairs")),
        "border": layout.layer(pya.LayerInfo(4, 0, "border")),
        "plasma": layout.layer(pya.LayerInfo(12, 0, "plasma_graphene_etch")),
        "stack_outline": layout.layer(pya.LayerInfo(15, 0, "stack_outline")),
        "graphene_keep": layout.layer(pya.LayerInfo(16, 0, "graphene_keep")),
    }

    top = layout.create_cell("TOP_DIODE_CHIP")
    device_cell = layout.create_cell("DIODE_UMLA")
    paper_cell = layout.create_cell("DIODE_PAPER_REF")

    # --- Optical device cell ---
    channel = build_tesla_channel_polygon(optical, (0.0, 0.0))
    islands = build_tesla_island_polygons(optical, (0.0, 0.0))
    keep = _poly_to_region(layout, channel, tod)
    for isl in islands:
        keep -= _poly_to_region(layout, isl, tod)
    keep.merge()
    device_cell.shapes(layers["graphene_keep"]).insert(keep)
    # Plasma etch = bounding box minus keep (positive resist open-field etch mask)
    bb = keep.bbox()
    pad = tod(5.0)
    etch_box = pya.Region(bb.enlarged(pad))
    plasma = etch_box - keep
    plasma.merge()
    device_cell.shapes(layers["plasma"]).insert(plasma)

    # Metal leads overlapping channel ends
    x_max = max(p[0] for p in channel)
    y0 = -optical.lead_width_um / 2.0
    y1 = optical.lead_width_um / 2.0
    _insert_box(device_cell, layers["metal"], -5.0, y0, 15.0, y1, tod)
    _insert_box(device_cell, layers["metal"], x_max - 15.0, y0, x_max + 5.0, y1, tod)

    # --- Paper reference cell (for comparison; not for uMLA write) ---
    pchan = build_tesla_channel_polygon(paper, (0.0, 0.0))
    pislands = build_tesla_island_polygons(paper, (0.0, 0.0))
    pkeep = _poly_to_region(layout, pchan, tod)
    for isl in pislands:
        pkeep -= _poly_to_region(layout, isl, tod)
    pkeep.merge()
    paper_cell.shapes(layers["graphene_keep"]).insert(pkeep)

    # Chip frame + alignment
    half = chip.boundary_um / 2.0
    pts = [
        pya.Point(tod(-half), tod(-half)),
        pya.Point(tod(half), tod(-half)),
        pya.Point(tod(half), tod(half)),
        pya.Point(tod(-half), tod(half)),
        pya.Point(tod(-half), tod(-half)),
    ]
    top.shapes(layers["border"]).insert(pya.Path(pts, tod(chip.boundary_width_um)))

    # Corner crosshairs (layer 1 + 3), matching automator style
    ch_off = half - 800.0
    for cx, cy in [
        (-ch_off, ch_off),
        (ch_off, ch_off),
        (-ch_off, -ch_off),
        (ch_off, -ch_off),
    ]:
        _crosshair(top, layers["align"], cx, cy, chip.crosshair_length_um, chip.crosshair_width_um, tod)
        _crosshair(top, layers["crosshairs"], cx, cy, chip.crosshair_length_um, chip.crosshair_width_um, tod)

    # Central alignment triangle on layer 1
    tip = pya.Point(tod(0), tod(-half + 500.0))
    base_y = tip.y + tod(chip.triangle_um)
    tri = pya.SimplePolygon(
        [
            tip,
            pya.Point(tod(-chip.triangle_um / 2.0), base_y),
            pya.Point(tod(chip.triangle_um / 2.0), base_y),
        ]
    )
    top.shapes(layers["align"]).insert(tri)

    # Device array + pads
    total_w = (chip.array_nx - 1) * chip.device_pitch_x_um
    total_h = (chip.array_ny - 1) * chip.device_pitch_y_um
    x0 = -total_w / 2.0
    y0 = -total_h / 2.0
    device_origins = []
    for iy in range(chip.array_ny):
        for ix in range(chip.array_nx):
            dx = x0 + ix * chip.device_pitch_x_um
            dy = y0 + iy * chip.device_pitch_y_um
            top.insert(pya.CellInstArray(device_cell.cell_index(), pya.Trans(tod(dx), tod(dy))))
            device_origins.append((dx, dy))

            # Stack outline window around each device
            win = 180.0
            _insert_box(top, layers["stack_outline"], dx - 20, dy - win / 2, dx + 160, dy + win / 2, tod)

            # Probe pads left/right
            pad = chip.pad_um
            bus = chip.bus_width_um
            left_pad_x = dx - 220.0
            right_pad_x = dx + 280.0
            _insert_box(top, layers["metal"], left_pad_x - pad, dy - pad / 2, left_pad_x, dy + pad / 2, tod)
            _insert_box(top, layers["metal"], right_pad_x, dy - pad / 2, right_pad_x + pad, dy + pad / 2, tod)
            # Bus to device leads
            _insert_box(top, layers["metal"], left_pad_x, dy - bus / 2, dx + 10, dy + bus / 2, tod)
            _insert_box(top, layers["metal"], dx + 100, dy - bus / 2, right_pad_x, dy + bus / 2, tod)

    # Place one paper-scale reference in a labeled corner (for e-beam overlay field)
    top.insert(
        pya.CellInstArray(
            paper_cell.cell_index(),
            pya.Trans(tod(-half + 1200.0), tod(half - 1200.0)),
        )
    )
    create_text(
        -half + 1200.0,
        half - 1050.0,
        "EBEAM_REF",
        top,
        layers["align"],
        80.0,
        anchor="bottom-center",
        use_klayout_font=True,
        text_width=40.0,
    )
    create_text(
        0.0,
        half - 300.0,
        chip.sample_name,
        top,
        layers["align"],
        200.0,
        anchor="top-center",
        use_klayout_font=True,
        text_width=100.0,
    )

    # Exports
    gds_path = os.path.join(output_dir, f"{chip.sample_name}_FULL.gds")
    save_opts = pya.SaveLayoutOptions()
    save_opts.gds2_write_timestamps = False
    save_opts.gds2_lib_name = "GD_UMLA"
    layout.write(gds_path, save_opts)

    # Per-mask DXFs (automator-style single-layer exports)
    mask_exports = {}
    for mask_name, layer_num in [("ALIGN", 1), ("GOLD", 2), ("PLASMA", 12)]:
        lo = pya.Layout()
        lo.dbu = layout.dbu
        # copy by re-reading is heavy; use layer copy
        lo_top = lo.create_cell("TOP")
        src_idx = None
        for li in layout.layer_indexes():
            info = layout.get_info(li)
            if int(info.layer) == layer_num:
                src_idx = li
                break
        if src_idx is None:
            continue
        dst = lo.layer(pya.LayerInfo(layer_num, 0, mask_name))
        # Flatten from original into temporary then copy shapes via cell hierarchy walk
        # Simpler: write full GDS then filter — instead insert from top recursively
        def copy_shapes(src_cell, dst_cell, dx=0, dy=0):
            for shape in src_cell.shapes(src_idx).each():
                if shape.is_box():
                    b = shape.box.moved(dx, dy)
                    dst_cell.shapes(dst).insert(b)
                elif shape.is_polygon() or shape.is_simple_polygon():
                    poly = shape.simple_polygon.moved(dx, dy) if shape.is_simple_polygon() else shape.polygon.moved(dx, dy)
                    dst_cell.shapes(dst).insert(poly)
                elif shape.is_path():
                    dst_cell.shapes(dst).insert(shape.path.moved(dx, dy))
            for inst in src_cell.each_inst():
                tr = inst.trans
                copy_shapes(inst.cell, dst_cell, dx + tr.disp.x, dy + tr.disp.y)

        copy_shapes(top, lo_top)
        dxf_path = os.path.join(output_dir, f"{chip.sample_name}_{mask_name}.dxf")
        opts = pya.SaveLayoutOptions()
        opts.format = "DXF"
        opts.dxf_polygon_mode = 0
        lo.write(dxf_path, opts)
        mask_exports[mask_name] = dxf_path

    report = feasibility_report(paper, optical)
    meta = {
        "chip": asdict(chip),
        "optical_diode": asdict(optical),
        "paper_diode": asdict(paper),
        "feasibility": report,
        "layers": {
            "1": "align / fiducials",
            "2": "metal Cr/Au",
            "3": "crosshairs overlay",
            "4": "chip border",
            "12": "plasma graphene etch",
            "15": "BN/Gr/BN stack outline / transfer window",
            "16": "graphene keep (channel body)",
        },
        "process_flow": [
            {
                "step": 1,
                "name": "Alignment marks",
                "tool": "uMLA / MLA150",
                "layer": 1,
                "ok_at_2um": True,
                "detail": "400×10 µm crosshairs + triangle on Si/SiO2 (300 nm oxide).",
            },
            {
                "step": 2,
                "name": "Optional coarse metal markers",
                "tool": "uMLA",
                "layer": 2,
                "ok_at_2um": True,
                "detail": "Optional; paper uses post-etch edge contacts only.",
            },
            {
                "step": 3,
                "name": "hBN / graphene / hBN dry transfer",
                "tool": "transfer stage",
                "layer": 15,
                "ok_at_2um": True,
                "detail": "Exfoliate + pickup (PVA/PMMA); Ar shielding for bubble-free stacks (paper).",
            },
            {
                "step": 4,
                "name": "Plasma etch diode geometry",
                "tool": "uMLA (relaxed) or e-beam (paper)",
                "layer": 12,
                "ok_at_2um": "conditional",
                "detail": (
                    f"Paper neck {paper.neck_um*1000:.0f} nm → e-beam + RIE (SF6/Ar). "
                    f"Optical mask uses neck {optical.neck_um} µm."
                ),
            },
            {
                "step": 5,
                "name": "Vacuum edge clean / anneal",
                "tool": "vacuum",
                "layer": None,
                "ok_at_2um": True,
                "detail": "1e-5 Torr ~24 h to remove trapped molecules near etched edges.",
            },
            {
                "step": 6,
                "name": "Metal pads / 1D edge contacts",
                "tool": "uMLA (pads) / e-beam optional for fine contacts",
                "layer": 2,
                "ok_at_2um": True,
                "detail": "Cr/Au 5/60 nm lift-off; 200 µm bond pads are optical.",
            },
            {
                "step": 7,
                "name": "Wire bond / package",
                "tool": "bonder",
                "layer": None,
                "ok_at_2um": True,
                "detail": "Probe or wire-bond to pads; back-gate via Si substrate.",
            },
        ],
        "artifacts": {
            "gds": gds_path,
            "masks": mask_exports,
            "device_origins_um": device_origins,
        },
    }

    json_path = os.path.join(output_dir, f"{chip.sample_name}_design.json")
    with open(json_path, "w") as f:
        json.dump(meta, f, indent=2)
    meta["artifacts"]["json"] = json_path

    # SVG previews (chip + device)
    svg_chip = os.path.join(output_dir, f"{chip.sample_name}_chip.svg")
    svg_dev = os.path.join(output_dir, f"{chip.sample_name}_device.svg")
    _write_chip_svg(svg_chip, chip, optical, device_origins, report)
    _write_device_svg(svg_dev, optical, paper, report)
    meta["artifacts"]["svg_chip"] = svg_chip
    meta["artifacts"]["svg_device"] = svg_dev
    with open(json_path, "w") as f:
        json.dump(meta, f, indent=2)
    return meta


def _write_chip_svg(path, chip: ChipParams, geo: DiodeGeometry, origins, report) -> None:
    S = chip.boundary_um
    margin = 200
    vb = f"{-S/2-margin} {-S/2-margin} {S+2*margin} {S+2*margin}"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="900" height="900">',
        "<style>text{font-family:ui-monospace,Menlo,Consolas,monospace;fill:#1a1a1a}</style>",
        f'<rect x="{-S/2}" y="{-S/2}" width="{S}" height="{S}" fill="#f7f4ef" stroke="#222" stroke-width="8"/>',
        f'<text x="0" y="{-S/2+280}" text-anchor="middle" font-size="180">{chip.sample_name}</text>',
        f'<text x="0" y="{-S/2+480}" text-anchor="middle" font-size="90">uMLA field / chip view · verdict {report["verdict"]}</text>',
    ]
    # crosshairs
    ch_off = S / 2 - 800
    for cx, cy in [(-ch_off, ch_off), (ch_off, ch_off), (-ch_off, -ch_off), (ch_off, -ch_off)]:
        L, W = chip.crosshair_length_um, chip.crosshair_width_um
        parts.append(f'<rect x="{cx-L/2}" y="{cy-W/2}" width="{L}" height="{W}" fill="#c45c26"/>')
        parts.append(f'<rect x="{cx-W/2}" y="{cy-L/2}" width="{W}" height="{L}" fill="#c45c26"/>')
    body_w = geo.lead_length_um * 2 + geo.n_stages * (geo.stage_length_um + geo.neck_um) + geo.n_stages * geo.stage_length_um * 0.1
    body_h = max(geo.channel_um, 40.0)  # exaggerate height slightly for chip readability
    for dx, dy in origins:
        # stack / transfer window
        parts.append(
            f'<rect x="{dx-30}" y="{dy-110}" width="{body_w+60}" height="220" fill="#dfece4" stroke="#2f6f4e" stroke-width="5"/>'
        )
        # diode channel body (schematic)
        parts.append(
            f'<rect x="{dx}" y="{dy-body_h/2}" width="{body_w}" height="{body_h}" rx="8" fill="#2f6f8f" opacity="0.92"/>'
        )
        # neck notches for visual Tesla cue
        for k in range(geo.n_stages):
            nx = dx + geo.lead_length_um + k * (geo.stage_length_um + geo.neck_um + geo.stage_length_um * 0.1) + geo.stage_length_um * 0.7
            parts.append(
                f'<polygon points="{nx-8},{dy-body_h/2} {nx+12},{dy-body_h/2} {nx+4},{dy-geo.neck_um}" fill="#eef3f6"/>'
            )
        pad = chip.pad_um
        parts.append(f'<rect x="{dx-220-pad}" y="{dy-pad/2}" width="{pad}" height="{pad}" fill="#c9a227"/>')
        parts.append(f'<rect x="{dx+body_w+80}" y="{dy-pad/2}" width="{pad}" height="{pad}" fill="#c9a227"/>')
        parts.append(
            f'<rect x="{dx-220}" y="{dy-chip.bus_width_um/2}" width="{body_w+300}" height="{chip.bus_width_um}" fill="#c9a227"/>'
        )
    parts.append(
        f'<text x="0" y="{S/2-200}" text-anchor="middle" font-size="70">10 mm field · 4×3 diode array · pads 200 µm · align 400×10 µm</text>'
    )
    parts.append("</svg>")
    with open(path, "w") as f:
        f.write("\n".join(parts))


def _poly_svg(poly: Poly, **attrs) -> str:
    d = "M " + " L ".join(f"{x:.3f},{y:.3f}" for x, y in poly) + " Z"
    a = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in attrs.items())
    return f'<path d="{d}" {a}/>'


def _write_device_svg(path, optical: DiodeGeometry, paper: DiodeGeometry, report) -> None:
    """Readable device-scale schematic (optical) + magnified paper overlay."""
    och = build_tesla_channel_polygon(optical)
    oisl = build_tesla_island_polygons(optical)
    pch = build_tesla_channel_polygon(paper)
    pislands = build_tesla_island_polygons(paper)

    # Optical panel in µm coordinates, padded.
    xs = [p[0] for p in och] + [p[0] for isl in oisl for p in isl]
    ys = [p[1] for p in och] + [p[1] for isl in oisl for p in isl]
    minx, maxx = min(xs) - 15, max(xs) + 15
    miny, maxy = -optical.channel_um / 2 - 18, optical.channel_um / 2 + 22
    w = maxx - minx
    # Paper panel: ×25 so 150 nm features are visible
    scale = 25.0
    py0 = maxy + 28
    pscaled = [(x * scale + minx, y * scale + py0 + 40) for x, y in pch]
    pisl_s = [[(x * scale + minx, y * scale + py0 + 40) for x, y in isl] for isl in pislands]
    pxs = [p[0] for p in pscaled]
    pys = [p[1] for p in pscaled]
    total_h = max(pys) - miny + 50
    total_w = max(max(pxs) - minx, w) + 30

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{minx-5} {miny-22} {total_w} {total_h}" width="1100" height="720">',
        "<style>text{font-family:IBM Plex Mono,ui-monospace,Menlo,monospace;fill:#14212b}</style>",
        f'<rect x="{minx-5}" y="{miny-22}" width="{total_w}" height="{total_h}" fill="#eef3f6"/>',
        f'<text x="{minx}" y="{miny-10}" font-size="5.2" font-weight="700">uMLA device — Tesla funnel, neck {optical.neck_um:.1f} µm (min feature)</text>',
        _poly_svg(och, fill="#2f6f8f", stroke="#0f2a38", stroke_width="0.35"),
    ]
    for isl in oisl:
        parts.append(_poly_svg(isl, fill="#eef3f6", stroke="#0f2a38", stroke_width="0.3"))
    # Dimension callouts
    neck_x = optical.lead_length_um + optical.stage_length_um * 0.78
    parts += [
        f'<line x1="{neck_x}" y1="{-optical.neck_um/2}" x2="{neck_x}" y2="{optical.neck_um/2}" stroke="#b33b1a" stroke-width="0.45"/>',
        f'<text x="{neck_x+1.5}" y="{-optical.neck_um/2-1.2}" font-size="3.2" fill="#b33b1a">d_neck = {optical.neck_um:.1f} µm</text>',
        f'<line x1="{optical.lead_length_um}" y1="{optical.channel_um/2+4}" x2="{optical.lead_length_um+optical.stage_length_um}" y2="{optical.channel_um/2+4}" stroke="#1f4d3a" stroke-width="0.35"/>',
        f'<text x="{optical.lead_length_um}" y="{optical.channel_um/2+8}" font-size="3" fill="#1f4d3a">stage L = {optical.stage_length_um:.0f} µm · d_ch = {optical.channel_um:.0f} µm · {optical.n_stages} stages</text>',
        f'<text x="{minx}" y="{py0+8}" font-size="4.5" font-weight="700">Paper FESEM reference ×{scale:.0f} — true neck {paper.neck_um*1000:.0f} nm (e-beam only)</text>',
        _poly_svg(pscaled, fill="#6f8fa3", stroke="#0f2a38", stroke_width="0.7"),
    ]
    for isl in pisl_s:
        parts.append(_poly_svg(isl, fill="#eef3f6", stroke="#0f2a38", stroke_width="0.5"))
    parts += [
        f'<text x="{minx}" y="{max(pys)+14}" font-size="3.4" fill="#b33b1a">Paper CDs: neck ~150–175 nm · d_ch ~2 µm · L/stage ~2–3 µm · λ_MFP ~0.7 µm</text>',
        f'<text x="{minx}" y="{max(pys)+20}" font-size="3.2">Verdict {report["verdict"]}: optical body printable; ballistic paper neck is not.</text>',
        "</svg>",
    ]
    with open(path, "w") as f:
        f.write("\n".join(parts))


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(argv or sys.argv[1:])
    out = argv[0] if argv else os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "graphene_diode_umla_out",
    )
    # Prefer Project store path when provided via env
    store_default = os.environ.get("GD_UMLA_OUT")
    if store_default:
        out = store_default
    meta = create_diode_chip(out)
    print(json.dumps({"verdict": meta["feasibility"]["verdict"], "artifacts": meta["artifacts"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
