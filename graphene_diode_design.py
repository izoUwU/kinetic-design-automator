#!/usr/bin/env python3
"""
Graphene ballistic diode mask generator for Heidelberg uMLA / MLA 150.

Geometry follows Supplementary Fig. S2 of Nguyen et al., Nano Energy 136 (2025)
110687 (mmc1.docx): a single BN/Gr/BN Tesla-comb / diamond-aperture device with
**12 sawtooth teeth on four arms**, left/right anchors — NOT a 4×3 array of
separate diodes and NOT a linear funnel chain.

SI Table S2 (Device #1 typical): neck 150 nm, channel width 900 nm, 2 diodes/channel.
Best Device #5: 4 diodes/channel, neck 100 nm, channel 600 nm.
SI text: four channels in a bridge configuration; λ_MFP ~ 0.8 µm.

Layer map (kinetic_design_automator conventions):
  1 align, 2 metal, 3 crosshairs, 4 border,
  12 plasma etch, 15 stack outline, 16 graphene keep.
"""

from __future__ import annotations

import json
import math
import os
import struct
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List, Sequence, Tuple

try:
    import klayout.db as pya
except ImportError:  # pragma: no cover
    import pya  # type: ignore

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from kinetic_design_automator import create_text, get_dbu_converter
except ImportError:  # pragma: no cover
    def get_dbu_converter(layout):
        dbu = layout.dbu
        return lambda um: int(round(float(um) / dbu))

    def create_text(*args, **kwargs):
        return None


Point = Tuple[float, float]
Poly = List[Point]

# Canonical EMF outline extracted from SI Fig. S2 (image2.emf EMR_POLYGON16).
# Split into outer rim + diamond aperture hole (even-odd).
_SI_EMF_OUTER: Poly = [
    (1509, 2810), (600, 2810), (600, 1931), (4906, 1447), (3010, 613),
    (3010, -8), (4845, -8), (6028, 1780), (5831, 947), (6376, 1159),
    (7089, 2219), (6922, 1386), (7453, 1628), (8181, 2673), (8181, 1507),
    (9560, 1507), (9560, 4112), (8181, 4112), (8181, 2916), (7423, 4067),
    (6907, 4279), (7059, 3416), (6407, 4476), (5891, 4733), (6028, 3840),
    (4800, 5672), (3101, 5672), (3101, 4976), (4936, 4173), (584, 3719),
    (615, 2810),
]
_SI_EMF_HOLE: Poly = [
    (2647, 3794), (2207, 3007), (2768, 3082), (3769, 3931), (3374, 3158),
    (3981, 3234), (5044, 4132), (8135, 2795), (5042, 1492), (3890, 2386),
    (3435, 2446), (3784, 1719), (2768, 2537), (2192, 2567), (2647, 1901),
]


@dataclass
class CombGeometry:
    name: str
    neck_um: float
    channel_um: float
    min_feature_um: float
    n_teeth: int = 12
    n_arms: int = 4
    diodes_per_channel: int = 2
    notes: str = ""


PAPER_COMB = CombGeometry(
    name="paper_si_figS2",
    neck_um=0.150,
    channel_um=0.900,
    n_teeth=12,
    n_arms=4,
    diodes_per_channel=2,
    min_feature_um=0.150,
    notes="SI Table S2 Device #1; Fig S2 diamond/comb outline from mmc1 image2.emf.",
)

UMLA_COMB = CombGeometry(
    name="umla_relaxed_comb",
    neck_um=2.0,
    channel_um=12.0,  # 900 nm × (2.0/0.15)
    n_teeth=12,
    n_arms=4,
    diodes_per_channel=2,
    min_feature_um=2.0,
    notes="Uniform scale of SI Fig S2 so min keep width ≥ 2 µm (uMLA).",
)


@dataclass
class ChipParams:
    boundary_um: float = 8000.0
    boundary_width_um: float = 1.0
    pad_um: float = 200.0
    bus_width_um: float = 20.0
    crosshair_length_um: float = 400.0
    crosshair_width_um: float = 10.0
    triangle_um: float = 200.0
    sample_name: str = "GD_uMLA"
    dbu_um: float = 0.001


def _emf_bbox(outer: Poly, hole: Poly) -> Tuple[float, float, float, float]:
    xs = [p[0] for p in outer + hole]
    ys = [p[1] for p in outer + hole]
    return min(xs), min(ys), max(xs), max(ys)


def scale_si_polygons(target_min_width_um: float | None = None, nm_per_unit: float = 1.0) -> Tuple[Poly, Poly, dict]:
    """
    Map SI EMF units → µm.

    Default: 1 EMF unit = 1 nm → device ≈ 9.0 × 5.7 µm (schematic absolute size).
    If target_min_width_um is set, uniformly scale so the keep min-width matches
    (used for the uMLA-relaxed mask where min feature must be ≥ 2 µm).

    Note: SI Table S2 necks (100–250 nm) are smaller than the schematic's drawn
    min keep (~1.5 µm at 1 nm/unit); the EMF is topology-faithful, not a metrology
    tracing of the FESEM neck.
    """
    emf_min_um_at_1nm = 1.466
    um_per_unit = nm_per_unit * 1e-3
    if target_min_width_um is not None:
        um_per_unit *= target_min_width_um / emf_min_um_at_1nm

    minx, miny, maxx, maxy = _emf_bbox(_SI_EMF_OUTER, _SI_EMF_HOLE)
    cx, cy = 0.5 * (minx + maxx), 0.5 * (miny + maxy)

    def conv(pts: Poly) -> Poly:
        return [((x - cx) * um_per_unit, -(y - cy) * um_per_unit) for x, y in pts]

    outer, hole = conv(_SI_EMF_OUTER), conv(_SI_EMF_HOLE)
    meta = {
        "um_per_emf_unit": um_per_unit,
        "target_min_width_um": target_min_width_um,
        "nm_per_emf_unit_base": nm_per_unit,
        "emf_bbox_units": [minx, miny, maxx, maxy],
        "length_um": (maxx - minx) * um_per_unit,
        "height_um": (maxy - miny) * um_per_unit,
        "n_teeth": 12,
        "n_arms": 4,
        "si_table_neck_um": 0.150,
        "si_table_channel_um": 0.900,
    }
    return outer, hole, meta


def feasibility_report(paper: CombGeometry, optical: CombGeometry, umla_min_um: float = 2.0) -> dict:
    lambda_mfp_um = 0.8  # SI §6
    paper_ok = paper.neck_um >= umla_min_um
    optical_ballistic = optical.neck_um <= lambda_mfp_um
    if paper_ok and optical_ballistic:
        verdict, detail = "YES", "All CDs clear uMLA min feature and ballistic criterion."
    elif optical.neck_um >= umla_min_um:
        verdict = "CONDITIONAL"
        detail = (
            "SI Fig S2 diamond/comb topology can be printed optically if neck/channel "
            f"are relaxed to ≥{umla_min_um} µm, but paper necks ({paper.neck_um*1000:.0f}–250 nm, "
            f"channel {paper.channel_um*1000:.0f} nm, λ_MFP ~{lambda_mfp_um} µm) still need e-beam."
        )
    else:
        verdict, detail = "NO", "Critical CDs below uMLA min feature."
    return {
        "verdict": verdict,
        "umla_min_feature_um": umla_min_um,
        "lambda_mfp_um": lambda_mfp_um,
        "paper_neck_um": paper.neck_um,
        "paper_channel_um": paper.channel_um,
        "optical_neck_um": optical.neck_um,
        "optical_channel_um": optical.channel_um,
        "paper_printable_on_umla": paper_ok,
        "optical_meets_ballistic_criterion": optical_ballistic,
        "geometry": "SI Fig S2 Tesla-comb / diamond aperture — 12 teeth on 4 arms",
        "detail": detail,
        "needs_ebeam": [
            "Graphene/hBN comb etch at SI necks (100–250 nm; Device #1 = 150 nm)",
            "Channel widths 600–1500 nm (all < 2 µm)",
            "Tooth tip gaps / diamond aperture features ≲ λ_MFP (~0.8 µm)",
        ],
        "umla_ok": [
            "Alignment crosshairs (400×10 µm)",
            "Cr/Au pads (200 µm) and ≥10 µm buslines",
            "Stack transfer window around the comb",
            f"Relaxed optical comb with min feature ≥ {umla_min_um} µm",
        ],
    }


def _poly_to_region(poly: Poly, tod) -> "pya.Region":
    pts = [pya.Point(tod(x), tod(y)) for x, y in poly]
    return pya.Region(pya.SimplePolygon(pts))


def _insert_box(cell, layer, x0, y0, x1, y1, tod) -> None:
    cell.shapes(layer).insert(pya.Box(tod(min(x0, x1)), tod(min(y0, y1)), tod(max(x0, x1)), tod(max(y0, y1))))


def _crosshair(cell, layer, cx, cy, length, width, tod) -> None:
    hl, hw = length / 2.0, width / 2.0
    _insert_box(cell, layer, cx - hl, cy - hw, cx + hl, cy + hw, tod)
    _insert_box(cell, layer, cx - hw, cy - hl, cx + hw, cy + hl, tod)


def _comb_keep_region(outer: Poly, hole: Poly, tod) -> "pya.Region":
    return (_poly_to_region(outer, tod) - _poly_to_region(hole, tod)).merged()


def si_contact_sites(outer: Poly) -> dict:
    """
    Four Cr/Au takeoffs matching the paper measurement schematic polarity marks:
      TL (input +), BL (input −), TR (output +), BR (output −).

    Graphene landings:
      - Left: dual stubs (must stay electrically separate in metal).
      - Right: one graphene tab, but two metal landings on its top & bottom
        halves (paper marks +/− on the right block).
    Si back-gate remains a separate terminal.
    """
    xmin = min(p[0] for p in outer)
    xmax = max(p[0] for p in outer)
    left = [p for p in outer if p[0] <= xmin + 2.5]
    left_top = [p for p in left if p[1] > 0.05]
    left_bot = [p for p in left if p[1] < -0.05]
    right = [p for p in outer if p[0] >= xmax - 2.5]
    if not left_top or not left_bot or not right:
        raise ValueError("SI outer polygon missing left stubs or right tab for contacts")

    def yspan(pts: Sequence[Point], margin: float = 0.1) -> Tuple[float, float, float]:
        y0 = min(p[1] for p in pts) - margin
        y1 = max(p[1] for p in pts) + margin
        return y0, y1, 0.5 * (y0 + y1)

    tl_y0, tl_y1, tl_yc = yspan(left_top)
    bl_y0, bl_y1, bl_yc = yspan(left_bot)
    # Never let left metal bands cross y=0 (would short input +/−).
    tl_y0, tl_yc = max(tl_y0, 0.1), max(tl_yc, 0.55)
    bl_y1, bl_yc = min(bl_y1, -0.1), min(bl_yc, -0.55)

    r_x_inner = min(p[0] for p in right)
    r_y0 = min(p[1] for p in right)
    r_y1 = max(p[1] for p in right)
    r_mid = 0.5 * (r_y0 + r_y1)
    # Split right tab into upper / lower landings with a clear metal gap.
    split = 0.35  # µm half-gap at mid-tab
    return {
        "tl": {"x_tip": xmin, "y0": tl_y0, "y1": tl_y1, "yc": tl_yc},
        "bl": {"x_tip": xmin, "y0": bl_y0, "y1": bl_y1, "yc": bl_yc},
        "tr": {
            "x_tip": xmax, "x_inner": r_x_inner,
            "y0": r_mid + split, "y1": r_y1, "yc": 0.5 * (r_mid + split + r_y1),
        },
        "br": {
            "x_tip": xmax, "x_inner": r_x_inner,
            "y0": r_y0, "y1": r_mid - split, "yc": 0.5 * (r_y0 + r_mid - split),
        },
    }


def left_lead_extensions(outer: Poly, lead_len_um: float = 8.0, lead_h_um: float = 2.4) -> List[Tuple[float, float, float, float]]:
    """
    Clean rectangular graphene leads on the left stubs (fixes the ragged
    'back part' where metal used to smash into slanted arm geometry).
    Returns axis-aligned boxes (x0,y0,x1,y1) to union into the keep.
    """
    sites = si_contact_sites(outer)
    boxes = []
    for key in ("tl", "bl"):
        s = sites[key]
        h = max(lead_h_um, 2.0)
        y0 = s["yc"] - h / 2.0
        y1 = s["yc"] + h / 2.0
        # Keep TL/BL leads from touching across y=0.
        if key == "tl":
            y0 = max(y0, 0.15)
        else:
            y1 = min(y1, -0.15)
        x1 = s["x_tip"] + 1.5  # slight weld into stub
        x0 = s["x_tip"] - lead_len_um
        boxes.append((x0, y0, x1, y1))
    return boxes


def add_edge_contact_metal(
    cell,
    layer,
    outer: Poly,
    tod,
    pad_um: float = 200.0,
    bus_um: float = 20.0,
    overlap_um: float = 2.5,
    tip_clearance_um: float = 60.0,
    lead_boxes: Sequence[Tuple[float, float, float, float]] | None = None,
) -> dict:
    """
    Four bond pads + clean edge-contact fingers (TL, BL, TR, BR).

    Fingers land only on rectangular lead / tab landings — not on slanted
    sawtooth arms — so the contact region does not grow wedge artifacts.
    """
    sites = si_contact_sites(outer)
    bus = max(float(bus_um), 2.0)
    pad = float(pad_um)
    ov = float(overlap_um)
    gap = float(tip_clearance_um)
    pad_sep = pad + 40.0

    tl, bl, tr, br = sites["tl"], sites["bl"], sites["tr"], sites["br"]

    if lead_boxes and len(lead_boxes) >= 2:
        tl_x0, tl_y0, tl_x1, tl_y1 = lead_boxes[0]
        bl_x0, bl_y0, bl_x1, bl_y1 = lead_boxes[1]
        tl_yc = 0.5 * (tl_y0 + tl_y1)
        bl_yc = 0.5 * (bl_y0 + bl_y1)
        left_end = min(tl_x0, bl_x0)
    else:
        h = 2.4
        tl_yc, bl_yc = tl["yc"], bl["yc"]
        tl_y0, tl_y1 = tl_yc - h / 2, tl_yc + h / 2
        bl_y0, bl_y1 = bl_yc - h / 2, bl_yc + h / 2
        tl_x0 = bl_x0 = tl["x_tip"] - 8.0
        tl_x1 = bl_x1 = tl["x_tip"] + 1.5
        left_end = tl_x0

    def west_contact(pad_yc: float, y0: float, y1: float, yc: float, land_x1: float) -> dict:
        pad_x1 = left_end - gap
        pad_x0 = pad_x1 - pad
        _insert_box(cell, layer, pad_x0, pad_yc - pad / 2, pad_x1, pad_yc + pad / 2, tod)
        _insert_box(cell, layer, pad_x1 - bus, min(pad_yc, yc) - bus / 2,
                    pad_x1, max(pad_yc, yc) + bus / 2, tod)
        # Finger lands on rectangular lead only (height = lead height).
        _insert_box(cell, layer, pad_x1 - bus, y0, land_x1 + ov, y1, tod)
        return {"x0": pad_x0, "x1": pad_x1, "yc": pad_yc}

    def east_contact(pad_yc: float, site: dict) -> dict:
        pad_x0 = site["x_tip"] + gap
        pad_x1 = pad_x0 + pad
        y0, y1, yc = site["y0"], site["y1"], site["yc"]
        # Ensure litho-legal finger height without closing the TR/BR gap.
        if (y1 - y0) < 2.0:
            mid = yc
            y0, y1 = mid - 1.0, mid + 1.0
        _insert_box(cell, layer, pad_x0, pad_yc - pad / 2, pad_x1, pad_yc + pad / 2, tod)
        _insert_box(cell, layer, pad_x0, min(pad_yc, yc) - bus / 2,
                    pad_x0 + bus, max(pad_yc, yc) + bus / 2, tod)
        _insert_box(cell, layer, site["x_inner"] - ov, y0, pad_x0 + bus, y1, tod)
        return {"x0": pad_x0, "x1": pad_x1, "yc": pad_yc}

    pads = {
        "tl": west_contact(pad_sep / 2.0, tl_y0, tl_y1, tl_yc, tl_x1),
        "bl": west_contact(-pad_sep / 2.0, bl_y0, bl_y1, bl_yc, bl_x1),
        "tr": east_contact(pad_sep / 2.0, tr),
        "br": east_contact(-pad_sep / 2.0, br),
    }
    return {
        "topology": "4 Cr/Au edge contacts (TL/BL input, TR/BR output) + Si back-gate",
        "overlap_um": ov,
        "sites": sites,
        "lead_boxes": [list(b) for b in (lead_boxes or [])],
        "pads": pads,
    }


def create_diode_chip(
    output_dir: str,
    chip: ChipParams | None = None,
    optical: CombGeometry | None = None,
    paper: CombGeometry | None = None,
) -> dict:
    chip = chip or ChipParams()
    optical = optical or UMLA_COMB
    paper = paper or PAPER_COMB
    os.makedirs(output_dir, exist_ok=True)

    # Optical: force min keep ≥ uMLA min feature. Paper: schematic 1 nm/unit.
    opt_outer, opt_hole, opt_meta = scale_si_polygons(target_min_width_um=optical.min_feature_um)
    pap_outer, pap_hole, pap_meta = scale_si_polygons(target_min_width_um=None, nm_per_unit=1.0)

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
    comb = layout.create_cell("COMB_UMLA_SI")
    paper_cell = layout.create_cell("COMB_PAPER_REF")

    keep = _comb_keep_region(opt_outer, opt_hole, tod)
    # Clean rectangular left leads (fixes ragged left "back" contact region).
    lead_boxes = left_lead_extensions(opt_outer, lead_len_um=8.0, lead_h_um=2.4)
    for x0, y0, x1, y1 in lead_boxes:
        keep.insert(pya.Box(tod(min(x0, x1)), tod(min(y0, y1)), tod(max(x0, x1)), tod(max(y0, y1))))
    keep = keep.merged()
    comb.shapes(layers["graphene_keep"]).insert(keep)
    bb = keep.bbox()
    plasma = pya.Region(bb.enlarged(tod(8.0))) - keep
    plasma.merge()
    comb.shapes(layers["plasma"]).insert(plasma)

    pkeep = _comb_keep_region(pap_outer, pap_hole, tod)
    paper_cell.shapes(layers["graphene_keep"]).insert(pkeep)

    # Chip frame
    half = chip.boundary_um / 2.0
    border_pts = [
        pya.Point(tod(-half), tod(-half)), pya.Point(tod(half), tod(-half)),
        pya.Point(tod(half), tod(half)), pya.Point(tod(-half), tod(half)),
        pya.Point(tod(-half), tod(-half)),
    ]
    top.shapes(layers["border"]).insert(pya.Path(border_pts, tod(chip.boundary_width_um)))

    ch_off = half - 700.0
    for cx, cy in [(-ch_off, ch_off), (ch_off, ch_off), (-ch_off, -ch_off), (ch_off, -ch_off)]:
        _crosshair(top, layers["align"], cx, cy, chip.crosshair_length_um, chip.crosshair_width_um, tod)
        _crosshair(top, layers["crosshairs"], cx, cy, chip.crosshair_length_um, chip.crosshair_width_um, tod)

    tip = pya.Point(tod(0), tod(-half + 450.0))
    base_y = tip.y + tod(chip.triangle_um)
    top.shapes(layers["align"]).insert(pya.SimplePolygon([
        tip, pya.Point(tod(-chip.triangle_um / 2), base_y), pya.Point(tod(chip.triangle_um / 2), base_y),
    ]))

    # Place single optical comb at origin
    top.insert(pya.CellInstArray(comb.cell_index(), pya.Trans(0, 0)))

    # Stack / transfer window (include left lead extensions)
    ox = [p[0] for p in opt_outer] + [b[0] for b in lead_boxes] + [b[2] for b in lead_boxes]
    oy = [p[1] for p in opt_outer] + [b[1] for b in lead_boxes] + [b[3] for b in lead_boxes]
    pad_m = 15.0
    _insert_box(top, layers["stack_outline"], min(ox) - pad_m, min(oy) - pad_m,
                max(ox) + pad_m, max(oy) + pad_m, tod)

    # Metal: 4 Cr/Au edge contacts (TL/BL input, TR/BR output)
    metal_meta = add_edge_contact_metal(
        top, layers["metal"], opt_outer, tod,
        pad_um=chip.pad_um, bus_um=chip.bus_width_um,
        overlap_um=2.5, tip_clearance_um=60.0, lead_boxes=lead_boxes,
    )

    # Paper-scale e-beam reference in corner
    top.insert(pya.CellInstArray(
        paper_cell.cell_index(),
        pya.Trans(tod(-half + 900.0), tod(half - 900.0)),
    ))
    create_text(-half + 900.0, half - 780.0, "EBEAM_SI_REF", top, layers["align"], 70.0,
                anchor="bottom-center", use_klayout_font=True, text_width=35.0)
    create_text(0.0, half - 280.0, chip.sample_name, top, layers["align"], 180.0,
                anchor="top-center", use_klayout_font=True, text_width=90.0)

    gds_path = os.path.join(output_dir, f"{chip.sample_name}_FULL.gds")
    opts = pya.SaveLayoutOptions()
    opts.gds2_write_timestamps = False
    opts.gds2_lib_name = "GD_UMLA"
    layout.write(gds_path, opts)

    mask_exports = {}
    for mask_name, layer_num in [("ALIGN", 1), ("GOLD", 2), ("PLASMA", 12)]:
        lo = pya.Layout()
        lo.dbu = layout.dbu
        lo_top = lo.create_cell("TOP")
        src_idx = None
        for li in layout.layer_indexes():
            if int(layout.get_info(li).layer) == layer_num:
                src_idx = li
                break
        if src_idx is None:
            continue
        dst = lo.layer(pya.LayerInfo(layer_num, 0, mask_name))

        def copy_shapes(src_cell, dst_cell, dx=0, dy=0):
            for shape in src_cell.shapes(src_idx).each():
                if shape.is_box():
                    dst_cell.shapes(dst).insert(shape.box.moved(dx, dy))
                elif shape.is_simple_polygon():
                    dst_cell.shapes(dst).insert(shape.simple_polygon.moved(dx, dy))
                elif shape.is_polygon():
                    dst_cell.shapes(dst).insert(shape.polygon.moved(dx, dy))
                elif shape.is_path():
                    dst_cell.shapes(dst).insert(shape.path.moved(dx, dy))
            for inst in src_cell.each_inst():
                tr = inst.trans
                copy_shapes(inst.cell, dst_cell, dx + tr.disp.x, dy + tr.disp.y)

        copy_shapes(top, lo_top)
        dxf_path = os.path.join(output_dir, f"{chip.sample_name}_{mask_name}.dxf")
        o = pya.SaveLayoutOptions()
        o.format = "DXF"
        o.dxf_polygon_mode = 0
        lo.write(dxf_path, o)
        mask_exports[mask_name] = dxf_path

    report = feasibility_report(paper, optical)
    meta = {
        "chip": asdict(chip),
        "optical_diode": asdict(optical),
        "paper_diode": asdict(paper),
        "optical_scale_meta": opt_meta,
        "paper_scale_meta": pap_meta,
        "feasibility": report,
        "layers": {
            "1": "align / fiducials",
            "2": "metal Cr/Au",
            "3": "crosshairs overlay",
            "4": "chip border",
            "12": "plasma graphene etch",
            "15": "BN/Gr/BN stack outline / transfer window",
            "16": "graphene keep (SI Fig S2 comb)",
        },
        "process_flow": [
            {"step": 1, "name": "Alignment marks", "tool": "uMLA / MLA150", "layer": 1,
             "ok_at_2um": True, "detail": "400×10 µm crosshairs + triangle on Si/SiO2."},
            {"step": 2, "name": "Optional coarse metal markers", "tool": "uMLA", "layer": 2,
             "ok_at_2um": True, "detail": "Optional; SI uses post-etch Cr/Au 5/50 nm edge contacts."},
            {"step": 3, "name": "hBN / graphene / hBN dry transfer", "tool": "transfer stage", "layer": 15,
             "ok_at_2um": True, "detail": "SI: hBN 8–10 nm; Ar shielding for bubble-free stacks."},
            {"step": 4, "name": "Plasma etch SI Fig S2 comb", "tool": "uMLA (relaxed) or e-beam (paper)",
             "layer": 12, "ok_at_2um": "conditional",
             "detail": f"Paper neck {paper.neck_um*1000:.0f} nm / channel {paper.channel_um*1000:.0f} nm → e-beam + RIE. Optical min feature {optical.min_feature_um} µm."},
            {"step": 5, "name": "Vacuum edge clean / anneal", "tool": "vacuum", "layer": None,
             "ok_at_2um": True, "detail": "High vacuum (~1e-5 Torr) as in SI methods."},
            {"step": 6, "name": "Metal pads / 1D edge contacts", "tool": "uMLA (pads) / e-beam optional",
             "layer": 2, "ok_at_2um": True,
             "detail": "Cr/Au 5/50 nm (SI); 4 pads TL/BL (input) + TR/BR (output) on clean leads/tab; Si back-gate separate."},
            {"step": 7, "name": "Wire bond / package", "tool": "bonder", "layer": None,
             "ok_at_2um": True, "detail": "Input TL↔BL (antenna/R); output TR↔BR through LPF; Vg to Si."},
        ],
        "metal_contacts": metal_meta,
        "artifacts": {"gds": gds_path, "masks": mask_exports},
        "comb_polygons_um": {"optical_outer": opt_outer, "optical_hole": opt_hole},
    }

    json_path = os.path.join(output_dir, f"{chip.sample_name}_design.json")
    svg_chip = os.path.join(output_dir, f"{chip.sample_name}_chip.svg")
    svg_dev = os.path.join(output_dir, f"{chip.sample_name}_device.svg")
    _write_chip_svg(svg_chip, chip, opt_outer, opt_hole, report, metal_meta)
    _write_device_svg(svg_dev, opt_outer, opt_hole, pap_outer, pap_hole, optical, paper, report, metal_meta)
    meta["artifacts"].update({"json": json_path, "svg_chip": svg_chip, "svg_device": svg_dev})
    with open(json_path, "w") as f:
        json.dump(meta, f, indent=2)
    return meta


def _poly_svg(poly: Poly, **attrs) -> str:
    d = "M " + " L ".join(f"{x:.4f},{y:.4f}" for x, y in poly) + " Z"
    a = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in attrs.items())
    return f'<path d="{d}" {a} fill-rule="evenodd"/>'


def _write_chip_svg(path, chip: ChipParams, outer: Poly, hole: Poly, report, metal_meta: dict) -> None:
    S = chip.boundary_um
    margin = 200
    vb = f"{-S/2-margin} {-S/2-margin} {S+2*margin} {S+2*margin}"
    d_outer = "M " + " L ".join(f"{x:.3f},{y:.3f}" for x, y in outer) + " Z"
    d_hole = "M " + " L ".join(f"{x:.3f},{y:.3f}" for x, y in hole) + " Z"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="900" height="900">',
        "<style>text{font-family:ui-monospace,Menlo,Consolas,monospace;fill:#1a1a1a}</style>",
        f'<rect x="{-S/2}" y="{-S/2}" width="{S}" height="{S}" fill="#eef3f6" stroke="#222" stroke-width="8"/>',
        f'<text x="0" y="{-S/2+260}" text-anchor="middle" font-size="160">{chip.sample_name}</text>',
        f'<text x="0" y="{-S/2+420}" text-anchor="middle" font-size="70">SI Fig S2 comb · 12 teeth / 4 arms · {report["verdict"]}</text>',
    ]
    ch_off = S / 2 - 700
    for cx, cy in [(-ch_off, ch_off), (ch_off, ch_off), (-ch_off, -ch_off), (ch_off, -ch_off)]:
        L, W = chip.crosshair_length_um, chip.crosshair_width_um
        parts.append(f'<rect x="{cx-L/2}" y="{cy-W/2}" width="{L}" height="{W}" fill="#b33b1a"/>')
        parts.append(f'<rect x="{cx-W/2}" y="{cy-L/2}" width="{W}" height="{L}" fill="#b33b1a"/>')
    xs, ys = [p[0] for p in outer], [p[1] for p in outer]
    parts.append(
        f'<rect x="{min(xs)-15}" y="{min(ys)-15}" width="{max(xs)-min(xs)+30}" height="{max(ys)-min(ys)+30}" '
        f'fill="#dfece4" stroke="#2f6f4e" stroke-width="4"/>'
    )
    pads = metal_meta["pads"]
    sites = metal_meta["sites"]
    pad = chip.pad_um
    bus = chip.bus_width_um
    ov = metal_meta["overlap_um"]
    for key in ("tl", "bl", "tr", "br"):
        p = pads[key]
        parts.append(
            f'<rect x="{p["x0"]}" y="{p["yc"]-pad/2}" width="{pad}" height="{pad}" fill="#c9a227" opacity="0.95"/>'
        )
    for box in metal_meta.get("lead_boxes") or []:
        x0, y0, x1, y1 = box
        parts.append(f'<rect x="{x0}" y="{y0}" width="{x1-x0}" height="{y1-y0}" fill="#3f8faf" opacity="0.9"/>')
    parts.append(
        f'<rect x="{pads["tl"]["x1"]-bus}" y="{sites["tl"]["yc"]-max(bus,2)/2}" '
        f'width="{sites["tl"]["x_tip"] - pads["tl"]["x1"] + bus + ov + 8}" height="{max(bus,2)}" fill="#c9a227"/>'
    )
    parts.append(
        f'<rect x="{pads["bl"]["x1"]-bus}" y="{sites["bl"]["yc"]-max(bus,2)/2}" '
        f'width="{sites["bl"]["x_tip"] - pads["bl"]["x1"] + bus + ov + 8}" height="{max(bus,2)}" fill="#c9a227"/>'
    )
    for rk, pk in (("tr", "tr"), ("br", "br")):
        s, p = sites[rk], pads[pk]
        parts.append(
            f'<rect x="{s["x_inner"]-ov}" y="{s["y0"]}" '
            f'width="{p["x0"] - s["x_inner"] + ov + bus}" height="{s["y1"]-s["y0"]}" fill="#c9a227"/>'
        )
    parts.append(
        f'<path d="{d_outer} {d_hole}" fill="#2f6f8f" fill-rule="evenodd" stroke="#0f2a38" stroke-width="1.2"/>'
    )
    parts.append(
        f'<text x="0" y="{S/2-180}" text-anchor="middle" font-size="60">'
        f'4 Cr/Au contacts TL/BL/TR/BR · clean left leads · Si back-gate</text>'
    )
    parts.append("</svg>")
    Path(path).write_text("\n".join(parts))


def _write_device_svg(path, o_outer, o_hole, p_outer, p_hole, optical, paper, report, metal_meta: dict) -> None:
    xs = [p[0] for p in o_outer] + [p[0] for p in o_hole]
    ys = [p[1] for p in o_outer] + [p[1] for p in o_hole]
    sites = metal_meta["sites"]
    ov = metal_meta["overlap_um"]
    minx, maxx = min(xs) - 10, max(xs) + 10
    miny, maxy = min(ys) - 12, max(ys) + 12
    w, h = maxx - minx, maxy - miny
    scale = max(w, h) / max(
        max(x for x, _ in p_outer) - min(x for x, _ in p_outer),
        max(y for _, y in p_outer) - min(y for _, y in p_outer),
        1e-6,
    )
    py0 = maxy + 18
    pcx = 0.5 * (min(x for x, _ in p_outer) + max(x for x, _ in p_outer))
    pcy = 0.5 * (min(y for _, y in p_outer) + max(y for _, y in p_outer))

    def pscaled(pts):
        return [((x - pcx) * scale + (minx + maxx) / 2, (y - pcy) * scale + py0 + h * 0.55) for x, y in pts]

    po, ph = pscaled(p_outer), pscaled(p_hole)
    pys = [p[1] for p in po]
    total_h = max(pys) - miny + 40
    d_o = "M " + " L ".join(f"{x:.3f},{y:.3f}" for x, y in o_outer) + " Z"
    d_h = "M " + " L ".join(f"{x:.3f},{y:.3f}" for x, y in o_hole) + " Z"
    d_po = "M " + " L ".join(f"{x:.3f},{y:.3f}" for x, y in po) + " Z"
    d_ph = "M " + " L ".join(f"{x:.3f},{y:.3f}" for x, y in ph) + " Z"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{minx-5} {miny-18} {w+20} {total_h}" width="1100" height="780">',
        "<style>text{font-family:IBM Plex Mono,ui-monospace,Menlo,monospace;fill:#14212b}</style>",
        f'<rect x="{minx-5}" y="{miny-18}" width="{w+20}" height="{total_h}" fill="#eef3f6"/>',
        f'<text x="{minx}" y="{miny-8}" font-size="4.8" font-weight="700">uMLA SI Fig S2 comb — 12 teeth / 4 arms · min feature {optical.min_feature_um:.1f} µm</text>',
        f'<rect x="{sites["tl"]["x_tip"]-8}" y="{sites["tl"]["yc"]-1.2}" width="{8+ov+1.5}" height="2.4" fill="#c9a227" opacity="0.9"/>',
        f'<rect x="{sites["bl"]["x_tip"]-8}" y="{sites["bl"]["yc"]-1.2}" width="{8+ov+1.5}" height="2.4" fill="#c9a227" opacity="0.9"/>',
        f'<rect x="{sites["tr"]["x_inner"]-ov}" y="{sites["tr"]["y0"]}" width="{sites["tr"]["x_tip"]-sites["tr"]["x_inner"]+ov+4}" height="{sites["tr"]["y1"]-sites["tr"]["y0"]}" fill="#c9a227" opacity="0.9"/>',
        f'<rect x="{sites["br"]["x_inner"]-ov}" y="{sites["br"]["y0"]}" width="{sites["br"]["x_tip"]-sites["br"]["x_inner"]+ov+4}" height="{sites["br"]["y1"]-sites["br"]["y0"]}" fill="#c9a227" opacity="0.9"/>',
        f'<path d="{d_o} {d_h}" fill="#2f6f8f" fill-rule="evenodd" stroke="#0f2a38" stroke-width="0.35"/>',
        f'<text x="{minx}" y="{py0+6}" font-size="4.2" font-weight="700">Paper SI reference (Device #1: neck {paper.neck_um*1000:.0f} nm, channel {paper.channel_um*1000:.0f} nm) — e-beam</text>',
        f'<path d="{d_po} {d_ph}" fill="#6f8fa3" fill-rule="evenodd" stroke="#0f2a38" stroke-width="0.5"/>',
        f'<text x="{minx}" y="{max(pys)+12}" font-size="3.3" fill="#b33b1a">Verdict {report["verdict"]}: {report["detail"][:140]}</text>',
        "</svg>",
    ]
    Path(path).write_text("\n".join(parts))


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(argv or sys.argv[1:])
    out = argv[0] if argv else os.environ.get(
        "GD_UMLA_OUT",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "graphene_diode_umla_out"),
    )
    meta = create_diode_chip(out)
    print(json.dumps({"verdict": meta["feasibility"]["verdict"],
                      "geometry": meta["feasibility"]["geometry"],
                      "optical_scale_meta": meta["optical_scale_meta"],
                      "artifacts": meta["artifacts"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
