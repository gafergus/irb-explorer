"""Render the IRB Explorer 6-stage workflow diagram (v0.3).

Produces docs/workflow_v0_3.png — a hand-laid-out clone of IMG_6081.png
that reflects the v0.3 additions: Study/multi-doc intake, 7 review
types, document-requirements matrix at Stage 4, RNI terminology at
Stage 6.

Re-run after any workflow change:

    .venv/bin/python scripts/render_workflow.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# ── Canvas ─────────────────────────────────────────────────────────────
W, H = 1500, 2600
BG = (255, 255, 255)

# ── Palette (matches original aesthetic) ───────────────────────────────
BLUE = (61, 111, 224)        # start / "Study Created"
GRAY = (242, 242, 242)        # neutral process box
GRAY_DK = (210, 210, 210)     # diamond decision
RED = (199, 59, 59)           # negative outcomes
GREEN = (58, 171, 92)         # positive outcomes
ORANGE = (224, 165, 61)       # contingent
EDGE = (60, 60, 60)
TEXT = (28, 28, 28)
TEXT_WHITE = (255, 255, 255)
SECTION = (110, 110, 110)
DIVIDER = (220, 220, 220)

# ── Fonts ──────────────────────────────────────────────────────────────
FONT_PATH = "/System/Library/Fonts/Helvetica.ttc"
FONT_PATH_B = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_PATH_B if bold else FONT_PATH, size)


F_TITLE = font(28, bold=True)
F_SECTION = font(18, bold=True)
F_BOX = font(16, bold=True)
F_BOX_SM = font(13)
F_SUB = font(11)
F_EDGE = font(12, bold=True)

# ── Helpers ────────────────────────────────────────────────────────────


def text_size(draw: ImageDraw.ImageDraw, s: str, f) -> tuple[int, int]:
    l, t, r, b = draw.textbbox((0, 0), s, font=f)
    return int(r - l), int(b - t)


def wrap_lines(lines: list[tuple[str, ImageFont.FreeTypeFont]]) -> int:
    """Total height of a stack of (text, font) lines with 4px gap."""
    return sum(line_h(f) for _, f in lines) + 4 * (len(lines) - 1)


def line_h(f) -> int:
    return int(f.size * 1.15)


def draw_box(
    draw,
    cx: int,
    cy: int,
    w: int,
    h: int,
    fill,
    text_lines: list[tuple[str, ImageFont.FreeTypeFont, tuple[int, int, int]]],
    radius: int = 10,
    border: tuple[int, int, int] | None = None,
):
    x0, y0 = cx - w // 2, cy - h // 2
    x1, y1 = cx + w // 2, cy + h // 2
    draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius,
        fill=fill,
        outline=border if border else None,
        width=2 if border else 0,
    )
    total_h = sum(line_h(f) for _, f, _ in text_lines) + 3 * (len(text_lines) - 1)
    y = cy - total_h // 2
    for s, f, color in text_lines:
        tw, _ = text_size(draw, s, f)
        draw.text((cx - tw // 2, y), s, font=f, fill=color)
        y += line_h(f) + 3


def draw_diamond(
    draw, cx: int, cy: int, w: int, h: int, fill, text: str, font_, text_color=TEXT
):
    pts = [(cx, cy - h // 2), (cx + w // 2, cy), (cx, cy + h // 2), (cx - w // 2, cy)]
    draw.polygon(pts, fill=fill, outline=EDGE)
    # multi-line center
    lines = text.split("\n")
    total_h = len(lines) * line_h(font_) + 3 * (len(lines) - 1)
    y = cy - total_h // 2
    for ln in lines:
        tw, _ = text_size(draw, ln, font_)
        draw.text((cx - tw // 2, y), ln, font=font_, fill=text_color)
        y += line_h(font_) + 3


def arrow(draw, x1: int, y1: int, x2: int, y2: int, label: str | None = None,
          label_offset: tuple[int, int] = (8, -8), color=EDGE, width: int = 2):
    draw.line([(x1, y1), (x2, y2)], fill=color, width=width)
    # arrowhead
    import math
    angle = math.atan2(y2 - y1, x2 - x1)
    ah = 11
    aw = 7
    p1 = (x2, y2)
    p2 = (
        x2 - ah * math.cos(angle) + aw * math.sin(angle),
        y2 - ah * math.sin(angle) - aw * math.cos(angle),
    )
    p3 = (
        x2 - ah * math.cos(angle) - aw * math.sin(angle),
        y2 - ah * math.sin(angle) + aw * math.cos(angle),
    )
    draw.polygon([p1, p2, p3], fill=color)
    if label:
        mx, my = (x1 + x2) // 2, (y1 + y2) // 2
        draw.text(
            (mx + label_offset[0], my + label_offset[1]),
            label,
            font=F_EDGE,
            fill=color,
        )


def elbow(draw, x1, y1, x2, y2, label: str | None = None, vertical_first: bool = True,
          label_pos: str = "mid", color=EDGE):
    """Right-angle connector. vertical_first=True → go vertically then horizontally."""
    if vertical_first:
        mid = (x1, y2)
        draw.line([(x1, y1), mid], fill=color, width=2)
        arrow(draw, mid[0], mid[1], x2, y2, label=label, color=color)
    else:
        mid = (x2, y1)
        draw.line([(x1, y1), mid], fill=color, width=2)
        arrow(draw, mid[0], mid[1], x2, y2, label=label, color=color)


def section_header(draw, y: int, label: str):
    # left margin label + horizontal divider
    draw.line([(40, y), (W - 40, y)], fill=DIVIDER, width=1)
    draw.text((50, y + 8), label, font=F_SECTION, fill=SECTION)


# ── Main render ────────────────────────────────────────────────────────


def render() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # Title
    title = "IRB Explorer — 6-Stage Workflow (v0.3)"
    tw, _ = text_size(d, title, F_TITLE)
    d.text(((W - tw) // 2, 24), title, font=F_TITLE, fill=TEXT)
    sub = "Study  >  Submissions  >  Documents   ·   7 review types   ·   RNI terminology"
    sw, _ = text_size(d, sub, F_SUB)
    d.text(((W - sw) // 2, 60), sub, font=F_SUB, fill=SECTION)

    cx = W // 2

    # ── Stage 1 ─────────────────────────────────────────────────────
    s1_y = 110
    section_header(d, s1_y, "1 — INTAKE")
    y = s1_y + 60

    # Study Created (blue start box)
    draw_box(
        d, cx, y, 320, 56, BLUE,
        [("Study Created (Draft)", F_BOX, TEXT_WHITE)],
    )
    s1_a_bottom = y + 28
    y += 90

    # Documents Attached (with subtitle list, wider)
    draw_box(
        d, cx, y, 760, 110, GRAY,
        [
            ("Documents Attached  (1..N)", F_BOX, TEXT),
            ("Complete App · Protocol · Consent · HIPAA Auth", F_BOX_SM, TEXT),
            ("IB/Drug Label · IFU · 510(k)/PMA · IND/IDE Letter", F_BOX_SM, TEXT),
            ("Pharmacy Manual · Lab Manual · Survey · Recruitment", F_BOX_SM, TEXT),
        ],
    )
    arrow(d, cx, s1_a_bottom + 6, cx, y - 55)
    s1_b_top = y - 55
    s1_b_bottom = y + 55
    y += 110

    # Submit for Review
    draw_box(d, cx, y, 280, 50, GRAY, [("Submit for Review", F_BOX, TEXT)])
    arrow(d, cx, s1_b_bottom + 6, cx, y - 25)
    s1_c_bottom = y + 25
    y += 80

    # Administrative Pre-Screen
    draw_box(
        d, cx, y, 360, 60, GRAY,
        [("Administrative Pre-Screen", F_BOX, TEXT),
         ("Completeness & formatting", F_SUB, TEXT)],
    )
    arrow(d, cx, s1_c_bottom + 6, cx, y - 30)
    s1_d_bottom = y + 30
    y += 90

    # Complete? diamond
    diamond_cx, diamond_cy = cx, y
    draw_diamond(d, diamond_cx, diamond_cy, 160, 90, GRAY_DK, "Complete?", F_BOX)
    arrow(d, cx, s1_d_bottom + 6, cx, y - 45)

    # Return to Investigator (red, right branch)
    rti_cx = cx + 380
    draw_box(
        d, rti_cx, y, 240, 50, RED,
        [("Return to Investigator", F_BOX, TEXT_WHITE)],
    )
    arrow(d, diamond_cx + 80, y, rti_cx - 120, y, label="No",
          label_offset=(-15, -22))

    s1_end_y = y + 45

    # ── Stage 2 ─────────────────────────────────────────────────────
    s2_y = s1_end_y + 50
    section_header(d, s2_y, "2 — JURISDICTIONAL DETERMINATIONS")
    y = s2_y + 70

    # Yes label down from Complete?
    arrow(d, cx, diamond_cy + 45, cx, y - 50, label="Yes",
          label_offset=(10, -10))

    # Gate A
    gA_cx, gA_cy = cx, y
    draw_diamond(d, gA_cx, gA_cy, 220, 100, GRAY_DK,
                 "Gate A\nIs it Research?", F_BOX)

    # Not Research (red)
    nr_cx = cx + 380
    draw_box(d, nr_cx, gA_cy, 240, 56, RED,
             [("Not Research", F_BOX, TEXT_WHITE),
              ("letter issued", F_SUB, TEXT_WHITE)])
    arrow(d, gA_cx + 110, gA_cy, nr_cx - 120, gA_cy, label="No",
          label_offset=(-15, -22))
    y += 160

    # Gate B
    gB_cx, gB_cy = cx, y
    arrow(d, gA_cx, gA_cy + 50, gB_cx, gB_cy - 50, label="Yes",
          label_offset=(10, -10))
    draw_diamond(d, gB_cx, gB_cy, 220, 100, GRAY_DK,
                 "Gate B\nHuman Subjects?", F_BOX)

    # NHSR (red)
    nhsr_cx = cx + 380
    draw_box(d, nhsr_cx, gB_cy, 240, 56, RED,
             [("NHSR Determination", F_BOX, TEXT_WHITE),
              ("letter issued", F_SUB, TEXT_WHITE)])
    arrow(d, gB_cx + 110, gB_cy, nhsr_cx - 120, gB_cy, label="No",
          label_offset=(-15, -22))
    y += 160

    # Gate C
    gC_cx, gC_cy = cx, y
    arrow(d, gB_cx, gB_cy + 50, gC_cx, gC_cy - 50, label="Yes",
          label_offset=(10, -10))
    draw_diamond(d, gC_cx, gC_cy, 220, 100, GRAY_DK,
                 "Gate C\nInstitution Engaged?", F_BOX)

    # Not Engaged (red)
    ne_cx = cx + 380
    draw_box(d, ne_cx, gC_cy, 240, 56, RED,
             [("Not Engaged", F_BOX, TEXT_WHITE),
              ("letter issued", F_SUB, TEXT_WHITE)])
    arrow(d, gC_cx + 110, gC_cy, ne_cx - 120, gC_cy, label="No",
          label_offset=(-15, -22))

    s2_end_y = gC_cy + 50

    # ── Stage 3 ─────────────────────────────────────────────────────
    s3_y = s2_end_y + 40
    section_header(d, s3_y, "3 — TRIAGE & CLASSIFICATION")
    y = s3_y + 70

    # Yes from Gate C
    arrow(d, cx, gC_cy + 50, cx, y - 30, label="Yes",
          label_offset=(10, -10))

    # Determine Review Type (light blue tone)
    drt_y = y
    draw_box(
        d, cx, drt_y, 380, 56, (220, 230, 245),
        [("Determine Review Type  (7 types)", F_BOX, TEXT)],
        border=BLUE,
    )
    drt_bottom = drt_y + 28

    # 3 pathway columns aligned with Section 4 review columns.
    # Each column groups its subtypes (Exempt: none, Expedited: 3, Convened: 3).
    col_w = 380
    col_gap = 30
    col_total_w = 3 * col_w + 2 * col_gap
    col_x0 = cx - col_total_w // 2 + col_w // 2
    col_centers: list[int] = [col_x0 + i * (col_w + col_gap) for i in range(3)]

    pathway_y = drt_y + 130
    pathway_h = 130

    pathways = [
        ("Exempt", []),
        ("Expedited", ["Other", "Drug", "Device"]),
        ("Convened", ["Other", "Drug", "Device"]),
    ]

    for i, (label, subtypes) in enumerate(pathways):
        px = col_centers[i]
        # Outer pathway box
        x0, y0 = px - col_w // 2, pathway_y - pathway_h // 2
        x1, y1 = px + col_w // 2, pathway_y + pathway_h // 2
        d.rounded_rectangle(
            [x0, y0, x1, y1], radius=10, fill=GRAY,
            outline=(180, 180, 180), width=2,
        )
        # Pathway label, top-centered inside the box
        lw, lh = text_size(d, label, F_BOX)
        d.text((px - lw // 2, y0 + 16), label, font=F_BOX, fill=TEXT)
        # Subtype mini-pills, or "—" placeholder for Exempt
        if not subtypes:
            sw, sh = text_size(d, "(no subtype)", F_SUB)
            d.text((px - sw // 2, y0 + 70), "(no subtype)", font=F_SUB, fill=SECTION)
        else:
            sp_w = 96
            sp_h = 30
            sp_gap = 12
            sp_total_w = len(subtypes) * sp_w + (len(subtypes) - 1) * sp_gap
            sp_x0 = px - sp_total_w // 2 + sp_w // 2
            sp_y = y0 + 80
            for j, sub in enumerate(subtypes):
                sp_cx = sp_x0 + j * (sp_w + sp_gap)
                d.rounded_rectangle(
                    [sp_cx - sp_w // 2, sp_y - sp_h // 2,
                     sp_cx + sp_w // 2, sp_y + sp_h // 2],
                    radius=6, fill=(255, 255, 255), outline=(170, 170, 170), width=1,
                )
                sw, sh = text_size(d, sub, F_BOX_SM)
                d.text((sp_cx - sw // 2, sp_y - sh // 2 - 1),
                       sub, font=F_BOX_SM, fill=TEXT)

    # Fan-out: drt box → 3 pathway columns. Single horizontal bar at midpoint.
    fanout_y = drt_bottom + (pathway_y - pathway_h // 2 - drt_bottom) // 2
    d.line([(cx, drt_bottom), (cx, fanout_y)], fill=EDGE, width=2)
    d.line([(col_centers[0], fanout_y), (col_centers[-1], fanout_y)],
           fill=EDGE, width=2)
    for px in col_centers:
        arrow(d, px, fanout_y, px, pathway_y - pathway_h // 2 - 2)

    s3_end_y = pathway_y + pathway_h // 2

    # ── Stage 4 ─────────────────────────────────────────────────────
    s4_y = s3_end_y + 50
    section_header(d, s4_y, "4 — REVIEW")
    y = s4_y + 90

    col_h = 140

    cols = [
        ("Exempt Review", "staff determination", ""),
        ("Expedited Review", "Chair / designated member", "subtype: Other · Drug · Device"),
        ("Convened Review", "convened meeting", "subtype: Other · Drug · Device"),
    ]
    for i, (title_, sub_, subtype_) in enumerate(cols):
        cxc = col_centers[i]
        lines = [
            (title_, F_BOX, TEXT),
            (sub_, F_SUB, TEXT),
        ]
        if subtype_:
            lines.append((subtype_, F_SUB, TEXT))
        lines.extend([
            ("", F_SUB, TEXT),
            ("required-docs check vs", F_SUB, SECTION),
            ("corpus/document_requirements.yaml", F_SUB, SECTION),
        ])
        draw_box(d, cxc, y, col_w, col_h, GRAY, lines)

    # Clean 1:1 vertical arrows from each Section 3 pathway → Section 4 review col.
    for cxc in col_centers:
        arrow(d, cxc, s3_end_y + 2, cxc, y - col_h // 2 - 2)

    s4_end_y = y + col_h // 2

    # ── Stage 5 ─────────────────────────────────────────────────────
    s5_y = s4_end_y + 50
    section_header(d, s5_y, "5 — DETERMINATION")
    y = s5_y + 90

    # Decision? diamond
    dec_cx, dec_cy = cx, y
    draw_diamond(d, dec_cx, dec_cy, 170, 100, GRAY_DK, "Decision?", F_BOX)

    # arrows from each col → decision
    for cxc in col_centers:
        d.line([(cxc, s4_end_y), (cxc, dec_cy - 75)], fill=EDGE, width=2)
        d.line([(cxc, dec_cy - 75), (dec_cx, dec_cy - 75)], fill=EDGE, width=2)
    arrow(d, dec_cx, dec_cy - 75, dec_cx, dec_cy - 50)

    y += 150

    # Three outcomes side by side
    out_w, out_h = 300, 60
    out_gap = 80
    out_total_w = 3 * out_w + 2 * out_gap
    out_x0 = cx - out_total_w // 2 + out_w // 2

    apr_cx = out_x0
    con_cx = out_x0 + out_w + out_gap
    def_cx = out_x0 + 2 * (out_w + out_gap)

    draw_box(d, apr_cx, y, out_w, out_h, GREEN,
             [("Approval Issued", F_BOX, TEXT_WHITE)])
    draw_box(d, con_cx, y, out_w, out_h, ORANGE,
             [("Contingent Approval", F_BOX, TEXT_WHITE)])
    draw_box(d, def_cx, y, out_w, out_h, RED,
             [("Returned to PI", F_BOX, TEXT_WHITE),
              ("Deferred / Disapproved", F_SUB, TEXT_WHITE)])

    # decision → each outcome
    elbow_y = dec_cy + 70
    d.line([(dec_cx, dec_cy + 50), (dec_cx, elbow_y)], fill=EDGE, width=2)
    d.line([(apr_cx, elbow_y), (def_cx, elbow_y)], fill=EDGE, width=2)
    arrow(d, apr_cx, elbow_y, apr_cx, y - out_h // 2, label="Approved",
          label_offset=(-90, -25))
    arrow(d, con_cx, elbow_y, con_cx, y - out_h // 2, label="Contingent",
          label_offset=(-35, -25))
    arrow(d, def_cx, elbow_y, def_cx, y - out_h // 2, label="Deferred / Disapproved",
          label_offset=(-105, -25))

    out_bottom = y + out_h // 2
    y += 130

    # PI Submits Revisions (loop from Contingent)
    rev_cx, rev_cy = con_cx, y
    draw_box(d, rev_cx, rev_cy, 320, 60, GRAY,
             [("PI Submits Revisions", F_BOX, TEXT),
              ("Response to stipulations", F_SUB, TEXT)])
    arrow(d, con_cx, out_bottom + 6, rev_cx, rev_cy - 30)
    y += 100

    # Adequate? diamond
    adq_cx, adq_cy = con_cx, y
    draw_diamond(d, adq_cx, adq_cy, 150, 90, GRAY_DK, "Adequate?", F_BOX)
    arrow(d, rev_cx, rev_cy + 30, adq_cx, adq_cy - 45)

    # No → loop back up to PI Submits Revisions
    no_x = adq_cx - 250
    d.line([(adq_cx - 75, adq_cy), (no_x, adq_cy)], fill=EDGE, width=2)
    d.line([(no_x, adq_cy), (no_x, rev_cy - 30)], fill=EDGE, width=2)
    arrow(d, no_x, rev_cy - 30, rev_cx - 160, rev_cy - 30, label="No",
          label_offset=(-15, -22))

    # Yes → down to Approval Issued (loop back left)
    yes_x = adq_cx
    yes_y = adq_cy + 60
    d.line([(adq_cx, adq_cy + 45), (yes_x, yes_y)], fill=EDGE, width=2)
    d.line([(yes_x, yes_y), (apr_cx, yes_y)], fill=EDGE, width=2)
    arrow(d, apr_cx, yes_y, apr_cx, out_bottom + 6, label="Yes",
          label_offset=(8, -20), color=GREEN)
    # actually that arrow goes up from yes_y back to Approval Issued's bottom
    # — drawing arrow from yes_y up to out_bottom is reversed; do it cleanly
    # by drawing a line then arrowhead at the Approval Issued bottom edge
    # (already done above with arrow() from apr_cx, yes_y → apr_cx, out_bottom + 6)

    s5_end_y = adq_cy + 45

    # ── Stage 6 ─────────────────────────────────────────────────────
    s6_y = s5_end_y + 80
    section_header(d, s6_y, "6 — POST-APPROVAL OVERSIGHT")
    y = s6_y + 80

    # Study Approved (green)
    sa_cx, sa_cy = cx, y
    draw_box(d, sa_cx, sa_cy, 340, 60, GREEN,
             [("Study Approved", F_BOX, TEXT_WHITE),
              ("approval letter sent to PI", F_SUB, TEXT_WHITE)])

    # arrow from Approval Issued down to Study Approved
    d.line([(apr_cx, out_bottom + 6), (apr_cx, sa_cy - 50)], fill=EDGE, width=2)
    d.line([(apr_cx, sa_cy - 50), (sa_cx, sa_cy - 50)], fill=EDGE, width=2)
    arrow(d, sa_cx, sa_cy - 50, sa_cx, sa_cy - 30)

    y += 110

    # Post-approval ongoing events (light green border)
    draw_box(
        d, cx, y, 660, 70, (235, 248, 240),
        [
            ("Continuing Review  ·  Amendments  ·  Reportable New Information (RNI)", F_BOX, TEXT),
            ("each event creates a child Submission under the parent Study", F_SUB, SECTION),
        ],
        border=GREEN,
    )
    arrow(d, sa_cx, sa_cy + 30, cx, y - 35)

    # Footer
    footer = "Source: docs/workflow_v0_3.mmd  ·  Spec: docs/superpowers/specs/2026-05-19-study-as-input-design.md"
    fw, _ = text_size(d, footer, F_SUB)
    d.text(((W - fw) // 2, H - 36), footer, font=F_SUB, fill=SECTION)

    return img


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "docs" / "workflow_v0_3.png"
    img = render()
    img.save(out, "PNG", optimize=True)
    print(f"wrote {out}  ({img.size[0]}x{img.size[1]})")


if __name__ == "__main__":
    main()
