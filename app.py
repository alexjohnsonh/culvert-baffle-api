from flask import Flask, request, jsonify, send_file
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import tempfile
import base64
import uuid
import os
from datetime import date
from matplotlib.patches import Rectangle, FancyBboxPatch, Polygon
import re
from flask_cors import CORS

plt.rcParams['font.family'] = 'monospace'

NAVY = '#16416f'
ACCENT = '#89ccea'
PAPER_BG = '#ffffff'

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": [
    "https://ats-environmental.com",
    "https://www.ats-environmental.com"
]}})

def mm_to_m(v): 
    return float(v) / 1000.0

def parse_gradient(gradient_str):
    """Parse gradient string and handle 'greater than X%' format"""
    original_str = str(gradient_str)
    gradient_str = str(gradient_str).lower()
    
    print(f"Gradient parsing - Original: '{original_str}', Lowercase: '{gradient_str}'")
    
    if "nan" in gradient_str or gradient_str == "nan%":
        print("Detected NaN gradient, returning 0.0")
        return 0.0
    
    if "greater than" in gradient_str:
        print("Detected 'greater than' format")
        match = re.search(r'greater than\s*(\d+(?:\.\d+)?)', gradient_str)
        if match:
            value = float(match.group(1)) / 100.0
            print(f"Extracted value: {value}")
            return value
        else:
            print("Could not extract number from 'greater than' format")
    
    gradient_str = gradient_str.replace("%", "")
    try:
        value = float(gradient_str)
        if value != value:
            print("Detected NaN value, returning 0.0")
            return 0.0
        result = value / 100.0
        print(f"Standard parsing result: {result}")
        return result
    except (ValueError, TypeError) as e:
        print(f"Parsing failed with error: {e}, returning 0.0")
        return 0.0

# Format dimensions based on units (no decimals for imperial)
def format_dimension(value_mm, units, decimal_places=0):
    """
    Convert mm to appropriate display format
    value_mm: value in millimeters
    units: 'metric' or 'imperial'
    decimal_places: decimal places (default 0 for whole numbers)
    """
    if units == "imperial":
        inches = value_mm / 25.4
        return f'{inches:.{decimal_places}f}"'
    return f'{int(round(value_mm))}mm'

# Format length (meters to feet, no decimals)
def format_length(value_m, units, decimal_places=0):
    """
    Convert meters to appropriate display format
    value_m: value in meters
    units: 'metric' or 'imperial'
    """
    if units == "imperial":
        feet = value_m * 3.281
        return f"{feet:.{decimal_places}f}'"
    return f"{value_m:g}m"

def generate_drawing(data, filename):
    # ---- Get units preference (default to metric) ----
    units = data.get("units", "metric").lower()
    print(f"Drawing units: {units}")

    # ---- Region (baffle end-cut style) ----
    # No explicit region field is sent today - the business rule is metric => NZ,
    # imperial => USA, so infer it from units. An explicit "region"/"Region" field
    # (if ever added upstream) overrides that inference.
    region_input = data.get("region", data.get("Region"))
    if region_input is not None:
        region_str = str(region_input).lower()
        is_nz = any(k in region_str for k in ["nz", "new zealand"])
    else:
        is_nz = (units == "metric")
        region_str = f"inferred from units={units}"
    print(f"Region: {region_str} (NZ 45deg mitred: {is_nz})")

    # ---- Culvert ID (optional label) ----
    culvert_id = str(data.get("culvertId", data.get("Culvert ID", data.get("culvert_id", "")))).strip()

    # ---- inputs & defaults ----
    # Parse length - strip both metric and imperial units
    length_str = str(data.get("culvertLength", data.get("Culvert Length", data.get("length", 10))))
    length_str = length_str.replace(" m", "").replace("'", "").replace("m", "").strip()
    length_m = float(length_str)
    print(f"Parsed length: {length_m}m")
    
    # Parse diameter - strip both metric and imperial units
    diameter_str = str(data.get("diameter", "1200 mm"))
    diameter_str = diameter_str.replace(" mm", "").replace('"', "").replace("mm", "").strip()
    diameter_mm = float(diameter_str)
    diameter_m = mm_to_m(diameter_mm)
    print(f"Parsed diameter: {diameter_mm}mm = {diameter_m}m")
    
    # CHECK FOR SMALL CULVERTS - Flag but continue drawing (without baffles)
    is_small_culvert = diameter_mm <= 599
    if is_small_culvert:
        print(f"Culvert diameter {diameter_mm}mm is too small - drawing without baffles and adding warning overlay")
        baffle_h_m = 0.15
        baffle_len_m = 0.6
        spacing_m = 0.8
    else:
        baffle_h_str = str(data.get("baffleHeight", "150 mm"))
        baffle_h_str = baffle_h_str.replace(" mm", "").replace('"', "").replace("mm", "").replace("N/A - Culvert too small", "150").strip()
        baffle_h_mm = float(baffle_h_str)
        baffle_h_m = mm_to_m(baffle_h_mm)
        print(f"Parsed baffle height: {baffle_h_mm}mm = {baffle_h_m}m")
        
        baffle_len_str = str(data.get("baffleLength", "600 mm"))
        baffle_len_str = baffle_len_str.replace(" mm", "").replace('"', "").replace("mm", "").replace("N/A - Culvert too small", "600").strip()
        baffle_len_mm = float(baffle_len_str)
        baffle_len_m = mm_to_m(baffle_len_mm)
        print(f"Parsed baffle length: {baffle_len_mm}mm = {baffle_len_m}m")
        
        spacing_str = str(data.get("spacing", "800 mm"))
        spacing_str = spacing_str.replace(" mm", "").replace('"', "").replace("mm", "").replace("N/A - Culvert too small", "800").strip()
        spacing_mm = float(spacing_str)
        spacing_m = mm_to_m(spacing_mm)
        print(f"Parsed spacing: {spacing_mm}mm = {spacing_m}m")
    
    gradient_str = str(data.get("gradient", "0%"))
    gradient = parse_gradient(gradient_str)
    
    shape_str = str(data.get("shape", "round")).lower()
    if shape_str == "flat":
        shape = "box"
    else:
        shape = "round"
    
    installation = str(data.get("installation", "")).lower()
    
    print(f"Installation value received: '{installation}'")
    
    box_w_m = diameter_m
    box_h_m = diameter_m
    
    if any(keyword in installation for keyword in ["offset", "alternating", "meander", "20% shorter"]):
        placement = "offset"
        print("Setting placement to OFFSET")
        if shape == "round":
            lateral_offset_m = 0.05
        else:
            lateral_offset_m = 0.0
    elif any(keyword in installation for keyword in ["centered", "centred", "full width", "full-width"]) or installation == "":
        placement = "centered"
        print("Setting placement to CENTERED")
        lateral_offset_m = 0.0
        if shape == "box":
            baffle_len_m = box_h_m
    else:
        placement = "centered"
        print(f"Defaulting to CENTERED - unknown installation value: '{installation}'")
        lateral_offset_m = 0.0
        if shape == "box":
            baffle_len_m = box_h_m

    length_m = max(0.5, length_m)
    spacing_m = max(0.05, spacing_m)
    baffle_h_m = max(0.0, baffle_h_m)
    baffle_len_m = max(0.0, baffle_len_m)

    n_baffles = int(length_m // spacing_m)
    x_positions = [i * spacing_m for i in range(1, n_baffles + 1) if i * spacing_m <= length_m]
    
    # If small culvert, clear baffle positions so no baffles are drawn
    if is_small_culvert:
        x_positions = []

    # ---- Fixed sample for long culverts with many closely-spaced baffles ----
    # Draw only the first SHOW_COUNT baffles at true scale rather than cramming
    # dozens in (which stops looking to-scale); the pipe walls and the "E" length
    # dimension still reflect the true full culvert. The standalone "BREAK /
    # TRUNCATED VIEW" panel explains the convention.
    SHOW_COUNT = 6
    baffle_count_total = len(x_positions)
    is_truncated = baffle_count_total > SHOW_COUNT
    shown_positions = x_positions[:SHOW_COUNT]
    shown_set = set(shown_positions)

    # ---- Drafting-sheet layout: title band, longitudinal+plan on the left, ----
    # ---- parameters / cross-section / title block stacked on the right ----
    fig = plt.figure(figsize=(15.5, 10.8))
    fig.patch.set_facecolor(PAPER_BG)
    fig.patch.set_edgecolor(NAVY)
    fig.patch.set_linewidth(3)

    ax_long = fig.add_axes([0.035, 0.505, 0.55, 0.34]); ax_long.set_facecolor(PAPER_BG)
    ax_plan = fig.add_axes([0.035, 0.185, 0.55, 0.30]); ax_plan.set_facecolor(PAPER_BG)
    ax_legend = fig.add_axes([0.035, 0.045, 0.55, 0.12]); ax_legend.set_facecolor(PAPER_BG)
    ax_cross = fig.add_axes([0.625, 0.205, 0.34, 0.46]); ax_cross.set_facecolor(PAPER_BG)
    ax_params = fig.add_axes([0.625, 0.685, 0.34, 0.20]); ax_params.set_facecolor(PAPER_BG)
    ax_titleblock = fig.add_axes([0.625, 0.045, 0.34, 0.14]); ax_titleblock.set_facecolor(PAPER_BG)

    # TITLE
    if shape == "round":
        title = f"CULVERT {format_length(length_m, units)} | Ø{format_dimension(diameter_m*1000, units, 0)} | GRADIENT {round(gradient*100,1)}%"
    else:
        title = f"CULVERT {format_length(length_m, units)} | {format_dimension(box_w_m*1000, units, 0)}×{format_dimension(box_h_m*1000, units, 0)} | GRADIENT {round(gradient*100,1)}%"

    if culvert_id:
        title = f"{title} | {culvert_id}"

    fig.text(0.5, 0.955, title, ha='center', va='center', fontsize=19, fontweight='bold', color=NAVY)
    title_divider = plt.Line2D([0.035, 0.965], [0.905, 0.905], transform=fig.transFigure, color=NAVY, linewidth=1)
    fig.add_artist(title_divider)

    # ===== PARAMETERS BOX (top right) =====
    def dim_sp(v_mm):
        s = format_dimension(v_mm, units)
        return s[:-2] + ' mm' if s.endswith('mm') else s

    def len_sp(v_m):
        s = format_length(v_m, units)
        return s[:-1] + ' m' if s.endswith('m') else s

    param_rows = [
        ("A", "Spacing", dim_sp(spacing_m*1000)),
        ("B", "Baffle height", dim_sp(baffle_h_m*1000)),
        ("C", "Baffle length", dim_sp(baffle_len_m*1000)),
        ("D", "Diameter" if shape == "round" else "Width", dim_sp(diameter_m*1000)),
        ("E", "Culvert length", len_sp(length_m)),
    ]
    param_text = "\n".join(f"$\\mathbf{{{letter}}}$ {name} - {value}" for letter, name, value in param_rows)

    ax_params.set_xlim(0, 1); ax_params.set_ylim(0, 1); ax_params.axis('off')
    ax_params.add_patch(Rectangle((0, 0), 1, 1, fill=False, edgecolor=NAVY, linewidth=1.5, transform=ax_params.transAxes))
    ax_params.text(0.07, 0.87, "PARAMETERS", fontsize=12, fontweight='bold', color=NAVY, va='top', ha='left')
    ax_params.plot([0.07, 0.93], [0.73, 0.73], color=NAVY, linewidth=1)
    ax_params.text(0.07, 0.62, param_text, fontsize=10, color=NAVY, va='top', ha='left', linespacing=1.6)

    # ===== TITLE BLOCK (bottom right) =====
    ax_titleblock.set_xlim(0, 1); ax_titleblock.set_ylim(0, 1); ax_titleblock.axis('off')
    ax_titleblock.add_patch(Rectangle((0, 0), 1, 1, fill=False, edgecolor=NAVY, linewidth=1.5, transform=ax_titleblock.transAxes))
    ax_titleblock.text(0.07, 0.88, "CULVERT BAFFLE LAYOUT", fontsize=11, fontweight='bold', color=NAVY, va='top', ha='left')
    ax_titleblock.plot([0, 1], [0.76, 0.76], color=NAVY, linewidth=1)
    ax_titleblock.plot([0, 1], [0.38, 0.38], color=NAVY, linewidth=1)
    ax_titleblock.plot([0.5, 0.5], [0, 0.76], color=NAVY, linewidth=1)
    ax_titleblock.text(0.07, 0.64, "ATS ENVIRONMENTAL", fontsize=9.5, color=NAVY, va='top', ha='left')
    ax_titleblock.text(0.53, 0.64, "ADMIN@ATS-\nENVIRONMENTAL.COM", fontsize=9.5, color=NAVY, va='top', ha='left', linespacing=1.6)
    ax_titleblock.text(0.07, 0.26, "NOT TO SCALE", fontsize=9.5, color=NAVY, va='top', ha='left')
    ax_titleblock.text(0.53, 0.26, date.today().strftime("%d %b %Y").upper(), fontsize=9.5, color=NAVY, va='top', ha='left')

    # ===== LONGITUDINAL VIEW =====
    # Title aligned with the "PARAMETERS" header row, not floating above the axes
    params_box_bottom, params_box_height = 0.685, 0.20
    header_row_y = params_box_bottom + 0.87 * params_box_height
    long_centre_x = 0.035 + 0.55 / 2.0
    fig.text(long_centre_x, header_row_y, "LONGITUDINAL VIEW", ha='center', va='top',
             fontweight='bold', fontsize=12, color=NAVY)
    
    if shape == "round":
        radius = diameter_m / 2.0
        x_curve = np.linspace(0, length_m, 100)
        y_top = -x_curve * gradient + radius
        y_bottom = -x_curve * gradient - radius
        
        ax_long.plot(x_curve, y_top, color='#16416f', linewidth=2)
        ax_long.plot(x_curve, y_bottom, color='#16416f', linewidth=2)

        for x in shown_positions:
            y_bottom_at_x = -x * gradient - radius
            baffle_top = y_bottom_at_x + baffle_h_m
            ax_long.plot([x, x], [y_bottom_at_x, baffle_top], color='#16416f', linewidth=3)

        culvert_height = diameter_m
        
    else:
        height = box_h_m
        x_line = np.array([0, length_m])
        y_top = -x_line * gradient + height/2
        y_bottom = -x_line * gradient - height/2
        
        ax_long.plot(x_line, y_top, color='#16416f', linewidth=2)
        ax_long.plot(x_line, y_bottom, color='#16416f', linewidth=2)

        for x in shown_positions:
            y_bottom_at_x = -x * gradient - height/2
            baffle_top = y_bottom_at_x + baffle_h_m
            ax_long.plot([x, x], [y_bottom_at_x, baffle_top], color='#16416f', linewidth=3)

        culvert_height = box_h_m

    # SPACING DIMENSION - arrow with "A" label
    if len(x_positions) >= 2:
        x1, x2 = x_positions[0], x_positions[1]
        if shape == "round":
            y_dim = -((x1 + x2)/2) * gradient + diameter_m/4
        else:
            y_dim = -((x1 + x2)/2) * gradient + box_h_m/4
        
        ax_long.annotate('', xy=(x1, y_dim), xytext=(x2, y_dim),
                        arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
        ax_long.text((x1+x2)/2, y_dim+0.08, "A", 
                    ha='center', va='bottom', fontsize=11, fontweight='bold', color='#16416f')

    # BAFFLE HEIGHT DIMENSION - arrow with "B" label
    if x_positions:
        x_ref = x_positions[-1]
        if shape == "round":
            y_bottom_ref = -x_ref * gradient - diameter_m/2 - 0.05
        else:
            y_bottom_ref = -x_ref * gradient - box_h_m/2 - 0.05
        
        y_top_ref = y_bottom_ref + baffle_h_m + 0.1
        x_dim = x_ref + 0.3
        
        ax_long.annotate('', xy=(x_dim, y_bottom_ref), xytext=(x_dim, y_top_ref),
                        arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
        
        ax_long.text(x_dim+0.15, (y_bottom_ref + y_top_ref)/2, "B", 
                    ha='left', va='center', fontsize=11, fontweight='bold', color='#16416f')

    y_min = -length_m * gradient - culvert_height/2 - 0.4
    y_max = culvert_height/2 + 0.5
    ax_long.set_xlim(-1.0, length_m + 1.5)
    ax_long.set_ylim(y_min - 0.3, y_max + 0.3)
    ax_long.axis('off')

    # ===== PLAN VIEW =====
    ax_plan.set_title("PLAN VIEW", fontweight='bold', fontsize=12, pad=15, color='#16416f')
    
    if shape == "round":
        radius = diameter_m / 2.0
        ax_plan.plot([0, length_m], [radius, radius], color='#16416f', linewidth=2)
        ax_plan.plot([0, length_m], [-radius, -radius], color='#16416f', linewidth=2)
        culvert_width = diameter_m
    else:
        width = box_w_m
        height = box_h_m
        ax_plan.plot([0, length_m], [height/2, height/2], color='#16416f', linewidth=2)
        ax_plan.plot([0, length_m], [-height/2, -height/2], color='#16416f', linewidth=2)
        culvert_width = box_h_m

    # PLACEMENT TEXT
    if placement == "offset":
        if shape == "round":
            if units == "imperial":
                placement_text = "OFFSET BAFFLES (2\")"
            else:
                placement_text = "OFFSET BAFFLES (50mm)"
        else:
            placement_text = "ALTERNATING OFFSET BAFFLES"
    else:
        placement_text = "CENTRED BAFFLES"

    if is_truncated:
        placement_text += f" ({baffle_count_total} TOTAL, {SHOW_COUNT} SHOWN)"

    ax_plan.text(length_m/2, culvert_width/2 + 0.3, placement_text,
                ha='center', va='center', fontsize=11, fontweight='bold', color='#16416f',
                bbox=dict(boxstyle="round,pad=0.3", facecolor="white", edgecolor="#89ccea"))

    cross_section_x = None
    cross_section_y_start = None
    cross_section_y_end = None

    for i, x in enumerate(x_positions):
        if placement == "offset" and shape == "box":
            if i % 2 == 0:
                y_start = -culvert_width/2
                y_end = y_start + baffle_len_m
            else:
                y_end = culvert_width/2
                y_start = y_end - baffle_len_m
        elif placement == "centered":
            if shape == "box":
                y_start = -culvert_width/2
                y_end = culvert_width/2
            else:
                y_center = lateral_offset_m
                y_start = y_center - baffle_len_m/2
                y_end = y_center + baffle_len_m/2
        else:
            y_center = lateral_offset_m
            y_start = y_center - baffle_len_m/2
            y_end = y_center + baffle_len_m/2

        if x in shown_set:
            ax_plan.plot([x, x], [y_start, y_end], color='#16416f', linewidth=3)

        # Remember the first baffle's transverse footprint for the cross-section view
        if cross_section_x is None:
            cross_section_x = x
            cross_section_y_start = y_start
            cross_section_y_end = y_end

    # BAFFLE LENGTH - arrow with "C" label
    if x_positions and (placement != "centered" or shape == "round"):
        x_ref = x_positions[0]
        if placement == "offset" and shape == "box":
            y_center = -culvert_width/2 + baffle_len_m/2
            y1_ref = -culvert_width/2
            y2_ref = -culvert_width/2 + baffle_len_m
        else:
            y_center = lateral_offset_m
            y1_ref = y_center - baffle_len_m/2
            y2_ref = y_center + baffle_len_m/2
        
        x_dim = x_ref + 0.15
        ax_plan.annotate('', xy=(x_dim, y1_ref), xytext=(x_dim, y2_ref),
                        arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
        ax_plan.text(x_dim+0.1, y_center, "C", 
                    ha='left', va='center', fontsize=11, fontweight='bold', color='#16416f')

    # DIAMETER - arrow with "D" label
    if shape == "round":
        x_diam = -0.3
        y_top_diam = radius
        y_bottom_diam = -radius
        
        ax_plan.annotate('', xy=(x_diam, y_bottom_diam), xytext=(x_diam, y_top_diam),
                        arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
        ax_plan.text(x_diam-0.1, 0, "D",
                    ha='right', va='center', fontsize=11, fontweight='bold', rotation=90, color='#16416f')

    # LENGTH - arrow with "E" label
    y_length_dim = -culvert_width/2 - 0.3
    ax_plan.annotate('', xy=(0, y_length_dim), xytext=(length_m, y_length_dim),
                    arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
    ax_plan.text(length_m/2, y_length_dim-0.1, "E", 
                ha='center', va='top', fontsize=11, fontweight='bold', color='#16416f')

    ax_plan.set_xlim(-1.0, length_m + 1.0)  # No extra space needed
    ax_plan.set_ylim(-culvert_width/2 - 0.8, culvert_width/2 + 1.2)
    ax_plan.axis('off')

    # ===== BREAK / TRUNCATED VIEW (standalone legend, always shown) =====
    ax_legend.set_xlim(0, 10); ax_legend.set_ylim(0, 3); ax_legend.axis('off')
    ax_legend.text(5, 2.9, "BREAK / TRUNCATED VIEW", ha='center', va='top',
                   fontweight='bold', fontsize=12, color=NAVY)
    ax_legend.text(5, 2.4, "SECTION SHORTENED - BAFFLE SPACING CONTINUES UNIFORMLY",
                   ha='center', va='top', fontsize=8.5, color=NAVY)

    icon_y_top, icon_y_bot, gap_c = 1.15, 0.35, 5.0
    ax_legend.plot([1.2, gap_c - 0.35], [icon_y_top, icon_y_top], color=NAVY, linewidth=2)
    ax_legend.plot([1.2, gap_c - 0.35], [icon_y_bot, icon_y_bot], color=NAVY, linewidth=2)
    ax_legend.plot([gap_c + 0.35, 8.8], [icon_y_top, icon_y_top], color=NAVY, linewidth=2)
    ax_legend.plot([gap_c + 0.35, 8.8], [icon_y_bot, icon_y_bot], color=NAVY, linewidth=2)

    zz_span = icon_y_top - icon_y_bot
    zz_pad = zz_span * 0.15
    zz_hw = 0.22
    zz_ys = [icon_y_bot - zz_pad, icon_y_bot + zz_span * 0.28, icon_y_bot + zz_span * 0.5,
             icon_y_bot + zz_span * 0.72, icon_y_top + zz_pad]
    zz_xs = [gap_c, gap_c - zz_hw, gap_c + zz_hw, gap_c - zz_hw, gap_c]
    ax_legend.plot(zz_xs, zz_ys, color=NAVY, linewidth=2, solid_capstyle='round')

    # ===== CROSS-SECTION VIEW (end-on, at first baffle) =====
    if shape == "round":
        radius = diameter_m / 2.0
        invert_y = -radius
        outline = plt.Circle((0, 0), radius, fill=False, edgecolor=NAVY, linewidth=2, zorder=2)
        ax_cross.add_patch(outline)
        half_extent = radius
    else:
        invert_y = -box_h_m / 2.0
        outline = Rectangle((-box_w_m/2, -box_h_m/2), box_w_m, box_h_m,
                            fill=False, edgecolor=NAVY, linewidth=2, zorder=2)
        ax_cross.add_patch(outline)
        half_extent = box_w_m / 2.0

    # Dashed crosshair centrelines (drafting convention)
    ax_cross.plot([-half_extent - 0.3, half_extent + 0.3], [0, 0],
                  linestyle=(0, (5, 4)), color=ACCENT, linewidth=1.2, alpha=0.3, zorder=0)
    ax_cross.plot([0, 0], [invert_y - 0.3, -invert_y + 0.4],
                  linestyle=(0, (5, 4)), color=ACCENT, linewidth=1.2, alpha=0.3, zorder=0)

    if cross_section_x is not None:
        base_width = cross_section_y_end - cross_section_y_start
        base_centre = (cross_section_y_start + cross_section_y_end) / 2.0

        if shape == "round":
            R = radius
            R_off = max(0.001, R - baffle_h_m)
            theta_half = (base_width / 2.0) / R
            theta_centre = base_centre / R
            theta_lo, theta_hi = theta_centre - theta_half, theta_centre + theta_half

            outer_theta = np.linspace(theta_lo, theta_hi, 40)
            outer_pts = list(zip(R * np.sin(outer_theta), -R * np.cos(outer_theta)))

            if is_nz:
                # NZ: the main body is the SAME constant-offset curve as USA (follows the
                # pipe wall at exactly baffle_h_m the whole way) - only the last bit of each
                # end tapers, mitred at 45 deg (horizontal run == vertical rise == baffle_h_m),
                # closing down to the true wall exactly at the specified base width.
                reduced_half = max(0.0, base_width / 2.0 - baffle_h_m)
                theta_reduced = reduced_half / R
                theta_lo_in, theta_hi_in = theta_centre - theta_reduced, theta_centre + theta_reduced
                inner_theta = np.linspace(theta_hi_in, theta_lo_in, 40)
                inner_pts = list(zip(R_off * np.sin(inner_theta), -R_off * np.cos(inner_theta)))
            else:
                # USA: 90 deg square ends - concentric offset arc, same angular span
                inner_theta = np.linspace(theta_hi, theta_lo, 40)
                inner_pts = list(zip(R_off * np.sin(inner_theta), -R_off * np.cos(inner_theta)))

            baffle_patch = Polygon(outer_pts + inner_pts, closed=True,
                                    facecolor=PAPER_BG, edgecolor=NAVY, linewidth=1.5,
                                    hatch='///', zorder=1)
        else:
            baffle_patch = Rectangle((cross_section_y_start, invert_y),
                                     base_width, baffle_h_m,
                                     facecolor=PAPER_BG, edgecolor=NAVY, linewidth=1.5,
                                     hatch='///', zorder=1)

        ax_cross.add_patch(baffle_patch)

        # BAFFLE HEIGHT DIMENSION - arrow with "B" label
        x_dim = half_extent + 0.3
        ax_cross.annotate('', xy=(x_dim, invert_y), xytext=(x_dim, invert_y + baffle_h_m),
                          arrowprops=dict(arrowstyle='<->', color=ACCENT, lw=2))
        ax_cross.text(x_dim + 0.1, invert_y + baffle_h_m/2, "B",
                     ha='left', va='center', fontsize=11, fontweight='bold', color=NAVY)

        # BAFFLE LENGTH (base footprint) DIMENSION - arrow with "C" label
        y_dim = invert_y - 0.3
        ax_cross.annotate('', xy=(cross_section_y_start, y_dim), xytext=(cross_section_y_end, y_dim),
                          arrowprops=dict(arrowstyle='<->', color=ACCENT, lw=2))
        ax_cross.text(base_centre, y_dim - 0.1, "C",
                     ha='center', va='top', fontsize=11, fontweight='bold', color=NAVY)

    ax_cross.set_xlim(-half_extent - 0.9, half_extent + 0.9)
    ax_cross.set_ylim(invert_y - 0.6, -invert_y + 0.4)
    ax_cross.set_aspect('equal')
    ax_cross.axis('off')

    cross_title = "CROSS-SECTION VIEW"
    if shape == "round":
        cross_title += " - 45° ENDS" if is_nz else " - 90° ENDS"
    ax_cross.set_title(cross_title, fontweight='bold', fontsize=12, pad=15, color=NAVY)

    # WARNING for small culverts
    if is_small_culvert:
        warning_diameter = format_dimension(diameter_mm, units, 1)
        fig.text(0.30, 0.45,
                'CULVERT TOO SMALL FOR BAFFLES \n\n'
                f'Diameter: {warning_diameter}\n\n'
                'Culverts 599mm (23.6") or under require alternative solutions.\n'
                'Please contact us directly for fish passage options.',
                ha='center', va='center', fontsize=15, fontweight='bold',
                color=NAVY,
                bbox=dict(boxstyle="round,pad=1.5", facecolor=ACCENT,
                         edgecolor=NAVY, linewidth=4, alpha=0.9),
                transform=fig.transFigure, zorder=100)

    plt.savefig(filename, dpi=200, facecolor=fig.get_facecolor())
    plt.close(fig)


@app.route("/download/<filename>")
def download_file(filename):
    """Serve files for download"""
    if os.path.exists(filename) and filename.endswith('.png'):
        return send_file(filename, as_attachment=True, download_name='culvert_schematic.png')
    else:
        return "File not found", 404


@app.route("/flexibaffle_drawings", methods=["POST"])
def flexibaffle_drawings():
    try:
        print(f"Content-Type: {request.content_type}")
        print(f"Request data: {request.get_data()}")
        
        payload = None
        
        try:
            payload = request.get_json()
        except:
            pass
            
        if not payload:
            try:
                payload = request.get_json(force=True)
            except:
                pass
        
        if not payload:
            try:
                import json
                raw_data = request.get_data(as_text=True)
                print(f"Raw data as text: {raw_data}")
                payload = json.loads(raw_data)
            except Exception as e:
                print(f"Manual JSON parsing failed: {e}")
        
        if not payload:
            return jsonify({"error": "No valid JSON payload received"}), 400
            
        print(f"Successfully parsed payload: {payload}")

        file_id = str(uuid.uuid4())
        permanent_filename = f"{file_id}.png"
        
        generate_drawing(payload, permanent_filename)
        
        with open(permanent_filename, 'rb') as img_file:
            img_b64 = base64.b64encode(img_file.read()).decode("utf-8")

        download_url = f"https://culvert-baffle-api.onrender.com/download/{permanent_filename}"
        
        print("Image generated successfully")
        return jsonify({
            "download_url": download_url,
            "image_base64": img_b64,
            "status": "success"
        })
        
    except Exception as e:
        print(f"Error: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Server error: {str(e)}"}), 500


if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
