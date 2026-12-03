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
from matplotlib.transforms import blended_transform_factory
import re
from flask_cors import CORS

plt.rcParams['font.family'] = 'monospace'

NAVY = '#16416f'
ACCENT = '#89ccea'
PAPER_BG = '#ffffff'

# Plan view switches to a typical middle section above this many baffles
MAX_PLAN_BAFFLES = 12
PLAN_SECTION_BAFFLES = 8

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
    # Business rule: 45 deg mitred ends are the DEFAULT everywhere; USA and Canada are
    # the only exceptions and get 90 deg square ends instead. `region` is mapped
    # straight to the raw Country field from the form, so this just checks for a
    # USA/Canada match rather than trying to name every other country explicitly.
    # is_nz here means "use the 45 deg cut", not literally "is this New Zealand".
    region_input = data.get("region", data.get("Region"))
    if region_input is not None:
        region_str = str(region_input).lower()
        is_north_america = any(k in region_str for k in ["usa", "u.s.a", "united states", "canada"])
        is_nz = not is_north_america
    else:
        # No explicit region/country provided - best-effort guess from units.
        # Imperial strongly implies USA; without country info, default to 45 deg.
        is_nz = (units != "imperial")
        region_str = f"inferred from units={units} (no region/country field sent)"
    print(f"Region: {region_str} (45deg mitred: {is_nz})")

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

    # ---- Drafting-sheet layout: title band, longitudinal+plan on the left, ----
    # ---- parameters / cross-section / title block stacked on the right ----
    fig = plt.figure(figsize=(15.5, 10.8))
    fig.patch.set_facecolor(PAPER_BG)
    fig.patch.set_edgecolor(NAVY)
    fig.patch.set_linewidth(3)

    ax_long = fig.add_axes([0.035, 0.495, 0.55, 0.35]); ax_long.set_facecolor(PAPER_BG)
    ax_plan = fig.add_axes([0.035, 0.045, 0.55, 0.375]); ax_plan.set_facecolor(PAPER_BG)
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

    # Centred between the top page border (1.0) and the divider line (0.905)
    fig.text(0.5, (1.0 + 0.905) / 2.0, title, ha='center', va='center', fontsize=19, fontweight='bold', color=NAVY)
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
    # Row bands: 0.76-1.0 (header), 0.38-0.76, 0-0.38 - text centred vertically in each
    ax_titleblock.text(0.07, 0.88, "CULVERT BAFFLE LAYOUT", fontsize=11, fontweight='bold', color=NAVY, va='center', ha='left')
    ax_titleblock.plot([0, 1], [0.76, 0.76], color=NAVY, linewidth=1)
    ax_titleblock.plot([0, 1], [0.38, 0.38], color=NAVY, linewidth=1)
    ax_titleblock.plot([0.5, 0.5], [0, 0.76], color=NAVY, linewidth=1)
    ax_titleblock.text(0.07, 0.57, "ATS ENVIRONMENTAL", fontsize=9.5, color=NAVY, va='center', ha='left')
    ax_titleblock.text(0.53, 0.57, "ADMIN@ATS-\nENVIRONMENTAL.COM", fontsize=9.5, color=NAVY, va='center', ha='left', linespacing=1.6)
    ax_titleblock.text(0.07, 0.19, "NOT TO SCALE", fontsize=9.5, color=NAVY, va='center', ha='left')
    ax_titleblock.text(0.53, 0.19, date.today().strftime("%d %b %Y").upper(), fontsize=9.5, color=NAVY, va='center', ha='left')

    # ===== TYPICAL SECTION (shared by longitudinal + plan views) =====
    # Long culverts pack the baffles too tightly to read, so the plan and longitudinal views switch to a
    # typical middle section (PLAN_SECTION_BAFFLES baffles) with break lines at each end.
    # The start index is kept even so the alternating-offset pattern matches the full run.
    plan_section = len(x_positions) > MAX_PLAN_BAFFLES
    if plan_section:
        n_show = PLAN_SECTION_BAFFLES
        s_idx = max(0, (len(x_positions) - n_show) // 2)
        s_idx -= s_idx % 2
        plan_items = list(enumerate(x_positions))[s_idx:s_idx + n_show]
        plan_x0 = plan_items[0][1] - spacing_m / 2.0
        plan_x1 = plan_items[-1][1] + spacing_m / 2.0
    else:
        plan_items = list(enumerate(x_positions))
        plan_x0, plan_x1 = 0.0, length_m
    plan_w = plan_x1 - plan_x0
    plan_mid = (plan_x0 + plan_x1) / 2.0

    # ===== LONGITUDINAL VIEW =====
    
    if shape == "round":
        radius = diameter_m / 2.0
        x_curve = np.linspace(plan_x0, plan_x1, 100)
        y_top = -x_curve * gradient + radius
        y_bottom = -x_curve * gradient - radius
        
        ax_long.plot(x_curve, y_top, color='#16416f', linewidth=2)
        ax_long.plot(x_curve, y_bottom, color='#16416f', linewidth=2)
        
        for _, x in plan_items:
            y_bottom_at_x = -x * gradient - radius
            baffle_top = y_bottom_at_x + baffle_h_m
            ax_long.plot([x, x], [y_bottom_at_x, baffle_top], color='#16416f', linewidth=3)
            
        culvert_height = diameter_m
        
    else:
        height = box_h_m
        x_line = np.array([plan_x0, plan_x1])
        y_top = -x_line * gradient + height/2
        y_bottom = -x_line * gradient - height/2
        
        ax_long.plot(x_line, y_top, color='#16416f', linewidth=2)
        ax_long.plot(x_line, y_bottom, color='#16416f', linewidth=2)
        
        for _, x in plan_items:
            y_bottom_at_x = -x * gradient - height/2
            baffle_top = y_bottom_at_x + baffle_h_m
            ax_long.plot([x, x], [y_bottom_at_x, baffle_top], color='#16416f', linewidth=3)
            
        culvert_height = box_h_m

    if plan_section:
        # Break symbols across the culvert at both cut ends (follow the gradient)
        zig = 0.025 * plan_w
        for xb in (plan_x0, plan_x1):
            yc = -xb * gradient
            y_lo, y_hi = yc - culvert_height/2 - 0.12, yc + culvert_height/2 + 0.12
            ax_long.plot([xb, xb, xb - zig, xb + zig, xb, xb],
                         [y_lo, yc - 0.12, yc - 0.04, yc + 0.04, yc + 0.12, y_hi],
                         color='#16416f', linewidth=1.2)

    # SPACING DIMENSION - arrow with "A" label
    if len(plan_items) >= 2:
        x1, x2 = plan_items[0][1], plan_items[1][1]
        if shape == "round":
            y_dim = -((x1 + x2)/2) * gradient + diameter_m/4
        else:
            y_dim = -((x1 + x2)/2) * gradient + box_h_m/4
        
        ax_long.annotate('', xy=(x1, y_dim), xytext=(x2, y_dim),
                        arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
        ax_long.text((x1+x2)/2, y_dim+0.08, "A", 
                    ha='center', va='bottom', fontsize=11, fontweight='bold', color='#16416f')

    # BAFFLE HEIGHT DIMENSION - arrow with "B" label
    if plan_items:
        x_ref = plan_items[-1][1]
        if shape == "round":
            y_bottom_ref = -x_ref * gradient - diameter_m/2 - 0.05
        else:
            y_bottom_ref = -x_ref * gradient - box_h_m/2 - 0.05
        
        y_top_ref = y_bottom_ref + baffle_h_m + 0.1
        # In section mode sit B just outside the right-hand break line so they don't clash
        x_dim = (plan_x1 + 0.025 * plan_w + 0.15) if plan_section else (x_ref + 0.3)
        
        ax_long.annotate('', xy=(x_dim, y_bottom_ref), xytext=(x_dim, y_top_ref),
                        arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
        
        ax_long.text(x_dim+0.15, (y_bottom_ref + y_top_ref)/2, "B", 
                    ha='left', va='center', fontsize=11, fontweight='bold', color='#16416f')

    # Title aligned with the "PARAMETERS" header row; "TYPICAL SECTION" subtitle below it
    params_box_bottom, params_box_height = 0.685, 0.20
    header_row_y = params_box_bottom + 0.87 * params_box_height
    long_centre_x = 0.035 + 0.55 / 2.0
    fig.text(long_centre_x, header_row_y, "LONGITUDINAL VIEW", ha='center', va='top',
             fontweight='bold', fontsize=12, color=NAVY)
    if plan_section:
        fig.text(long_centre_x, header_row_y - 0.028, "TYPICAL SECTION", ha='center', va='top',
                 fontsize=10, color=NAVY)

    y_min = -plan_x1 * gradient - culvert_height/2 - 0.4
    y_max = -plan_x0 * gradient + culvert_height/2 + 0.5
    if plan_section:
        long_pad = max(0.5, 0.08 * plan_w)
        ax_long.set_xlim(plan_x0 - long_pad, plan_x1 + long_pad + 0.5)
    else:
        ax_long.set_xlim(-1.0, length_m + 1.5)
    ax_long.set_ylim(y_min - 0.3, y_max + 0.3)
    ax_long.axis('off')

    # ===== PLAN VIEW =====

    if shape == "round":
        radius = diameter_m / 2.0
        culvert_width = diameter_m
    else:
        culvert_width = box_h_m
    ax_plan.plot([plan_x0, plan_x1], [culvert_width/2, culvert_width/2], color='#16416f', linewidth=2)
    ax_plan.plot([plan_x0, plan_x1], [-culvert_width/2, -culvert_width/2], color='#16416f', linewidth=2)

    if plan_section:
        # Drafting break symbols across the culvert at both cut ends
        zig = 0.025 * plan_w
        y_lo, y_hi = -culvert_width/2 - 0.12, culvert_width/2 + 0.12
        for xb in (plan_x0, plan_x1):
            ys = [y_lo, -0.12, -0.04, 0.04, 0.12, y_hi]
            xs = [xb, xb, xb - zig, xb + zig, xb, xb]
            ax_plan.plot(xs, ys, color='#16416f', linewidth=1.2)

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
    
    ax_plan.text(plan_mid, culvert_width/2 + 0.3, placement_text,
                ha='center', va='center', fontsize=11, fontweight='bold', color='#16416f',
                bbox=dict(boxstyle="round,pad=0.3", facecolor="white", edgecolor="#89ccea"))
    # View title a fixed distance (in points) above the placement label
    ax_plan.annotate("PLAN VIEW - TYPICAL SECTION" if plan_section else "PLAN VIEW",
                     xy=(plan_mid, culvert_width/2 + 0.3), xytext=(0, 26), textcoords='offset points',
                     ha='center', va='bottom', fontweight='bold', fontsize=12, color=NAVY,
                     annotation_clip=False)

    cross_section_x = None
    cross_section_y_start = None
    cross_section_y_end = None

    for i, x in plan_items:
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

        ax_plan.plot([x, x], [y_start, y_end], color='#16416f', linewidth=3)

        # Remember the first baffle's transverse footprint for the cross-section view
        if cross_section_x is None:
            cross_section_x = x
            cross_section_y_start = y_start
            cross_section_y_end = y_end

    # BAFFLE LENGTH - arrow with "C" label
    if plan_items and (placement != "centered" or shape == "round"):
        x_ref = plan_items[0][1]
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
        x_diam = plan_x0 - 0.3
        y_top_diam = radius
        y_bottom_diam = -radius
        
        ax_plan.annotate('', xy=(x_diam, y_bottom_diam), xytext=(x_diam, y_top_diam),
                        arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
        ax_plan.text(x_diam-0.1, 0, "D",
                    ha='right', va='center', fontsize=11, fontweight='bold', rotation=90, color='#16416f')

    # LENGTH - arrow with "E" label
    y_length_dim = -culvert_width/2 - 0.3
    if plan_section:
        # Section only: dimension the spacing here and note the full run instead of E
        if len(plan_items) >= 2:
            xa1, xa2 = plan_items[0][1], plan_items[1][1]
            y_a = culvert_width/2 + 0.12
            ax_plan.annotate('', xy=(xa1, y_a), xytext=(xa2, y_a),
                             arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
            ax_plan.text((xa1 + xa2)/2, y_a + 0.05, "A",
                         ha='center', va='bottom', fontsize=11, fontweight='bold', color='#16416f')
        # Bottom stack is pinned to figure heights (not data units) so it never collides
        # with the drawing, whatever the culvert size:
        #   note baseline = title-block bottom (0.045), E label above it, arrow above that.
        fx = blended_transform_factory(ax_plan.transData, fig.transFigure)
        y_note, y_elabel, y_arrow = 0.045, 0.068, 0.094
        ax_plan.annotate('', xy=(plan_x0, y_arrow), xytext=(plan_x1, y_arrow),
                         xycoords=fx, textcoords=fx,
                         arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
        gap = 0.03 * plan_w
        brk_h = 0.007
        ax_plan.plot([plan_mid - gap, plan_mid + gap], [y_arrow, y_arrow], transform=fx,
                     color=PAPER_BG, linewidth=4, solid_capstyle='butt', zorder=3, clip_on=False)
        ax_plan.plot([plan_mid - gap, plan_mid - gap/3, plan_mid + gap/3, plan_mid + gap],
                     [y_arrow, y_arrow + brk_h, y_arrow - brk_h, y_arrow], transform=fx,
                     color='#89ccea', linewidth=2, zorder=4, clip_on=False)
        ax_plan.text(plan_mid, y_elabel, f"E = {len_sp(length_m)} OVERALL", transform=fx,
                     ha='center', va='baseline', fontsize=11, fontweight='bold', color=NAVY)
        ax_plan.text(plan_mid, y_note, f"{len(plan_items)} OF {len(x_positions)} BAFFLES SHOWN",
                     transform=fx, ha='center', va='baseline', fontsize=9, color=NAVY)
    else:
        ax_plan.annotate('', xy=(0, y_length_dim), xytext=(length_m, y_length_dim),
                        arrowprops=dict(arrowstyle='<->', color='#89ccea', lw=2))
        ax_plan.text(length_m/2, y_length_dim-0.1, "E",
                    ha='center', va='top', fontsize=11, fontweight='bold', color='#16416f')

    pad_x = 1.0 if not plan_section else max(0.5, 0.08 * plan_w)
    ax_plan.set_xlim(plan_x0 - pad_x, plan_x1 + pad_x)
    if plan_section:
        # Scale y so the culvert's bottom wall sits at figure y = 0.125, just above the
        # pinned E arrow (axes spans figure y 0.045 -> 0.42, i.e. bottom wall at 20%).
        y_top = culvert_width/2 + 1.2
        y_span = (culvert_width + 1.2) / 0.8
        ax_plan.set_ylim(y_top - y_span, y_top)
    else:
        ax_plan.set_ylim(-culvert_width/2 - 0.8, culvert_width/2 + 1.2)
    ax_plan.axis('off')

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
