# RoboBoat speed-challenge LED sign on a float buoy.
# Usage: blender -b --factory-startup --python build_ledsign.py -- [--pass N] [--render] [--out DIR]
# Modelled Z-up in Blender with the screen facing Blender -Y; the OBJ is written by our own
# exporter as Y-up with the screen facing +Z: OBJ(x, y, z) = Blender(x, z, -y). Origin = waterline
# at the buoy's centre.
import bpy, bmesh, math, sys, os
from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def arg(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default
FINAL = 4
PASS = int(arg("--pass", str(FINAL)))
RENDER = "--render" in argv
OUT = arg("--out", os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------- materials (sRGB Kd, roughness, metallic, Ns)
MATS = {
    "Float_HDPE_White":   ((0.90, 0.90, 0.87), 0.55, 0.0, 60),
    "Float_HDPE_Orange":  ((0.98, 0.33, 0.05), 0.50, 0.0, 70),
    "Stand_Aluminium":    ((0.70, 0.72, 0.74), 0.35, 1.0, 250),
    "Housing_Black":      ((0.055, 0.058, 0.062), 0.45, 0.0, 120),
    "Bezel_Black":        ((0.025, 0.025, 0.027), 0.60, 0.0, 60),
    "LED_Screen":         ((0.92, 0.92, 0.92), 0.30, 0.0, 300),
    "Steel_Fastener":     ((0.62, 0.63, 0.64), 0.30, 1.0, 300),
    "Rubber_Black":       ((0.03, 0.03, 0.03), 0.85, 0.0, 10),
    "Solar_Cell":         ((0.05, 0.08, 0.16), 0.15, 0.0, 600),
    "Enclosure_Grey":     ((0.36, 0.38, 0.39), 0.50, 0.0, 80),
    "Stand_Graphite":     ((0.16, 0.17, 0.18), 0.40, 0.6, 160),
    "Ballast_Steel":      ((0.20, 0.21, 0.22), 0.55, 1.0, 120),
    "Decal_Reflective":   ((0.85, 0.86, 0.88), 0.25, 0.0, 300),
}
def srgb2lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

def make_materials():
    out = {}
    for name, (kd, rough, metal, ns) in MATS.items():
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (*[srgb2lin(c) for c in kd], 1)
        b.inputs["Roughness"].default_value = rough
        b.inputs["Metallic"].default_value = metal
        out[name] = m
    return out

# ---------------------------------------------------------------- geometry helpers (bmesh)
def finish(name, bm, mat, smooth_angle=35.0, extra_mats=()):
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    for mn in (mat,) + tuple(extra_mats):
        me.materials.append(bpy.data.materials[mn])
    ob = bpy.data.objects.new(name, me)
    ob["smooth_angle"] = smooth_angle
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(smooth_angle))
    bpy.context.scene.collection.objects.link(ob)
    return ob

def lathe(bm, profile, segs, mat_index=0, z_off=0.0):
    """profile: list of (r, z) bottom->top; r == 0 makes a pole."""
    rings = []
    for r, z in profile:
        if r < 1e-9:
            rings.append([bm.verts.new((0, 0, z + z_off))])
        else:
            rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / segs),
                                        r * math.sin(2 * math.pi * i / segs), z + z_off)) for i in range(segs)])
    faces = []
    for a, b in zip(rings, rings[1:]):
        if len(a) == 1 and len(b) == 1:
            continue
        for i in range(segs):
            j = (i + 1) % segs
            if len(a) == 1:
                faces.append(bm.faces.new((a[0], b[i], b[j])))
            elif len(b) == 1:
                faces.append(bm.faces.new((a[i], b[0], a[j])))
            else:
                faces.append(bm.faces.new((a[i], a[j], b[j], b[i])))
    for f in faces:
        f.material_index = mat_index
    return faces

def tube(bm, p0, p1, r, segs=12, r1=None, mat_index=0):
    p0, p1 = Vector(p0), Vector(p1)
    d = p1 - p0
    L = d.length
    rot = d.normalized().to_track_quat("Z", "Y").to_matrix().to_4x4()
    M = Matrix.Translation((p0 + p1) / 2) @ rot
    res = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs,
                                radius1=r, radius2=r if r1 is None else r1, depth=L, matrix=M)
    for v in res["verts"]:
        for f in v.link_faces:
            f.material_index = mat_index

def box(bm, center, size, bevel=0.0, segs=2, mat_index=0, rot=None):
    t = bmesh.new()
    bmesh.ops.create_cube(t, size=1.0)
    bmesh.ops.scale(t, vec=size, verts=t.verts)
    if bevel > 0:
        bmesh.ops.bevel(t, geom=list(t.edges), offset=bevel, offset_type="OFFSET", profile_type="SUPERELLIPSE",
                        segments=segs, profile=0.5, affect="EDGES", clamp_overlap=True)
    if rot is not None:
        bmesh.ops.rotate(t, verts=t.verts, cent=(0, 0, 0), matrix=rot)
    bmesh.ops.translate(t, vec=center, verts=t.verts)
    for f in t.faces:
        f.material_index = mat_index
    merge(bm, t)

def merge(bm, t):
    me = bpy.data.meshes.new("_tmp"); t.to_mesh(me); t.free()
    bm.from_mesh(me); bpy.data.meshes.remove(me)

def prism(bm, poly, axis, a0, a1, mat_index=0):
    """Extrude a convex 2D polygon. axis 'x': poly in (y,z); 'y': poly in (x,z); 'z': poly in (x,y)."""
    def P(u, v, a):
        return {"x": (a, u, v), "y": (u, a, v), "z": (u, v, a)}[axis]
    lo = [bm.verts.new(P(u, v, a0)) for u, v in poly]
    hi = [bm.verts.new(P(u, v, a1)) for u, v in poly]
    fs = [bm.faces.new(lo[::-1]), bm.faces.new(hi)]
    n = len(poly)
    for i in range(n):
        j = (i + 1) % n
        fs.append(bm.faces.new((lo[i], lo[j], hi[j], hi[i])))
    for f in fs:
        f.material_index = mat_index

def torus(bm, center, R, r, segs=16, rsegs=6, axis="y", mat_index=0):
    rings = []
    for i in range(segs):
        a = 2 * math.pi * i / segs
        ring = []
        for k in range(rsegs):
            b = 2 * math.pi * k / rsegs
            rr = R + r * math.cos(b)
            u, w, h = rr * math.cos(a), r * math.sin(b), rr * math.sin(a)
            p = {"y": (u, w, h), "x": (w, u, h)}[axis]
            ring.append(bm.verts.new(Vector(center) + Vector(p)))
        rings.append(ring)
    for i in range(segs):
        a, b = rings[i], rings[(i + 1) % segs]
        for k in range(rsegs):
            l = (k + 1) % rsegs
            bm.faces.new((a[k], b[k], b[l], a[l])).material_index = mat_index

def rounded_rect(w, h, rc, n=4):
    pts = []
    for cx, cy, a0 in ((w/2-rc, h/2-rc, 0), (-w/2+rc, h/2-rc, 90), (-w/2+rc, -h/2+rc, 180), (w/2-rc, -h/2+rc, 270)):
        for k in range(n + 1):
            a = math.radians(a0 + 90 * k / n)
            pts.append((cx + rc * math.cos(a), cy + rc * math.sin(a)))
    return pts

def frame(bm, outer, inner, y0, y1, mat_index=0):
    """Rectangular tube along Y: outer/inner are equal-length CCW polygons in (x,z)."""
    def ring(poly, y):
        return [bm.verts.new((u, y, v)) for u, v in poly]
    o0, o1, i0, i1 = ring(outer, y0), ring(outer, y1), ring(inner, y0), ring(inner, y1)
    n = len(outer)
    fs = []
    for k in range(n):
        j = (k + 1) % n
        fs.append(bm.faces.new((o0[k], o0[j], o1[j], o1[k])))   # outer wall
        fs.append(bm.faces.new((i0[j], i0[k], i1[k], i1[j])))   # inner wall
        fs.append(bm.faces.new((o0[j], o0[k], i0[k], i0[j])))   # face y0
        fs.append(bm.faces.new((o1[k], o1[j], i1[j], i1[k])))   # face y1
    for f in fs:
        f.material_index = mat_index

def inner_matching(outer_w, outer_h, inner_w, inner_h, rc_o, rc_i, n):
    return rounded_rect(outer_w, outer_h, rc_o, n), rounded_rect(inner_w, inner_h, rc_i, n)

# ---------------------------------------------------------------- design passes
PASSES = {
    1: dict(name="pass1: single mast on round float"),
    2: dict(name="pass2: orange float with fender, 4-leg frustum, visor",
            float_lower=[(0.20, -0.17), (0.27, -0.155), (0.32, -0.11), (0.345, -0.05), (0.35, -0.01)],
            float_upper=[(0.35, 0.045), (0.33, 0.09), (0.29, 0.14), (0.25, 0.17), (0.215, 0.185)],
            rail=(0.017, 0.35, 0.028),
            bands=[[(0.336, 0.08), (0.315, 0.11)]],
            deck_plate_r=0.17, leg_base=(0.13, 0.10), leg_top=(0.14, 0.03), brace_f=0.45,
            visor_overhang=0.07, cheek_h=0.10, battery=(0.16, 0.11, 0.09), ballast=(-0.17, -0.42, 0.08)),
    3: dict(name="pass3: flatter float, splayed graphite A-frames, flush hood",
            float_lower=[(0.19, -0.15), (0.27, -0.14), (0.325, -0.10), (0.35, -0.05), (0.356, -0.012)],
            float_upper=[(0.356, 0.03), (0.345, 0.06), (0.32, 0.10), (0.285, 0.135), (0.25, 0.155), (0.22, 0.163)],
            rail=(0.009, 0.354, 0.019),
            bands=[[(0.343, 0.068), (0.326, 0.094)]],
            deck_plate_r=0.18, leg_base=(0.19, 0.12), leg_top=(0.13, 0.03), brace_f=0.42, side_braces=False,
            leg_r=0.019, stand_mat="Stand_Graphite", housing_rc=0.014,
            visor_overhang=0.06, visor_droop=0.006, cheek_h=0.09, cheek_flush=True,
            battery=(0.20, 0.14, 0.07), ballast=(-0.15, -0.40, 0.08)),
}
PASSES[4] = dict(PASSES[3], name="pass4: clean A-frames without braces, smaller hood, low battery box",
                 braces=False, leg_r=0.021, visor_overhang=0.045, visor_droop=0.004, cheek_h=0.07,
                 battery=(0.18, 0.12, 0.06))

def build(p):
    objs = []
    # ---- sign housing (common): 0.62 x 0.44 x 0.10, top at 0.90
    HW, HH, HD = 0.62, 0.44, 0.10
    SW, SH = 0.55, 0.37
    HZ = 0.90 - HH / 2           # housing centre height
    RECESS = 0.008
    # housing shell = rounded tube around the screen
    bm = bmesh.new()
    rc = p.get("housing_rc", 0.03)
    o, i = rounded_rect(HW, HH, rc, 4), rounded_rect(SW, SH, 0.004, 4)
    o = [(u, v + HZ) for u, v in o]; i = [(u, v + HZ) for u, v in i]
    shell = HD if PASS == 1 else HD - 2 * PASSES[PASS].get("bezel_t", 0.006)
    frame(bm, o, i, -shell / 2, shell / 2)
    objs.append(finish("housing", bm, "Housing_Black", 40))
    # screen: thin box spanning both faces, recessed behind the bezel lip
    bm = bmesh.new()
    box(bm, (0, 0, HZ), (SW + 0.002, HD - 2 * RECESS, SH + 0.002))
    objs.append(finish("screen", bm, "LED_Screen", 10))

    if PASS == 1:
        # float: rounded drum
        bm = bmesh.new()
        prof = [(0, -0.19), (0.16, -0.19), (0.25, -0.17), (0.31, -0.12), (0.34, -0.05), (0.345, 0.03),
                (0.335, 0.11), (0.30, 0.17), (0.24, 0.205), (0.20, 0.21), (0, 0.21)]
        lathe(bm, prof, 32)
        objs.append(finish("float", bm, "Float_HDPE_White", 40))
        bm = bmesh.new()
        lathe(bm, [(0.330, 0.05), (0.3485, 0.05), (0.3485, 0.10), (0.330, 0.10)], 32)
        objs.append(finish("float_band", bm, "Float_HDPE_Orange", 60))
        # stand: flange + mast + yoke plate
        bm = bmesh.new()
        tube(bm, (0, 0, 0.205), (0, 0, 0.222), 0.08, 24)
        tube(bm, (0, 0, 0.22), (0, 0, HZ - HH / 2 - 0.01), 0.03, 16)
        box(bm, (0, 0, HZ - HH / 2 - 0.006), (0.30, 0.06, 0.012))
        objs.append(finish("stand", bm, p.get("stand_mat", "Stand_Aluminium"), 40))
        bm = bmesh.new()
        for k in range(6):
            a = 2 * math.pi * k / 6
            tube(bm, (0.06 * math.cos(a), 0.06 * math.sin(a), 0.221), (0.06 * math.cos(a), 0.06 * math.sin(a), 0.229), 0.008, 6)
        torus(bm, (0, 0, 0.90 + 0.035), 0.025, 0.006, 16, 6, "y")
        objs.append(finish("fasteners", bm, "Steel_Fastener", 40))
    else:
        objs += build_v2(p, HW, HH, shell, SW, SH, HZ)
    return objs

def offset_profile(prof, d):
    """Offset a (r, z) polyline outward (to the right of the bottom->top direction) by d."""
    out = []
    for k, (r, z) in enumerate(prof):
        a = prof[max(k - 1, 0)]; b = prof[min(k + 1, len(prof) - 1)]
        tr, tz = b[0] - a[0], b[1] - a[1]
        L = math.hypot(tr, tz)
        out.append((r + d * tz / L, z - d * tr / L))
    return out

def band_from(prof, d, t=0.003):
    """Closed lathe profile of a thin band proud of the polyline prof by t (sunk d inside)."""
    inner = offset_profile(prof, -d)
    outer = offset_profile(prof, t)
    return inner[:1] + outer + inner[::-1]

def build_v2(p, HW, HH, HD, SW, SH, HZ):
    objs = []
    SEG = p.get("seg", 40)
    # ---- float: rotomoulded marker float, rub rail at the waterline
    lower = p["float_lower"]; upper = p["float_upper"]
    bm = bmesh.new()
    lathe(bm, [(0, lower[0][1])] + lower + upper + [(0, upper[-1][1])], SEG)
    objs.append(finish("float", bm, p.get("float_mat", "Float_HDPE_Orange"), 32))
    # rub rail / fender ring
    rz, rr, rt = p["rail"]          # centre height, radius at the hull, half-thickness
    bm = bmesh.new()
    prof = [(rr - 0.01, rz - rt)]
    for k in range(9):
        a = -math.pi / 2 + math.pi * k / 8
        prof.append((rr + rt * 0.9 * math.cos(a), rz + rt * math.sin(a)))
    prof.append((rr - 0.01, rz + rt))
    lathe(bm, prof, SEG)
    objs.append(finish("float_fender", bm, "Rubber_Black", 50))
    # reflective band(s) on the upper hull
    for k, seg in enumerate(p.get("bands", [])):
        bm = bmesh.new()
        lathe(bm, band_from(seg, 0.004), SEG)
        objs.append(finish("float_band" if k == 0 else "float_band%d" % k, bm, p.get("band_mat", "Decal_Reflective"), 30))
    deck = upper[-1][1]
    # ---- stand: deck plate + four-leg frustum + top cradle
    bm = bmesh.new()
    pr = p["deck_plate_r"]
    tube(bm, (0, 0, deck - 0.004), (0, 0, deck + 0.008), pr, SEG)
    bx, by = p["leg_base"]; tx, ty = p["leg_top"]
    ztop = HZ - HH / 2 - p.get("cradle_t", 0.012)
    lr = p.get("leg_r", 0.018)
    for sx in (-1, 1):
        for sy in (-1, 1):
            tube(bm, (sx * bx, sy * by, deck + 0.006), (sx * tx, sy * ty, ztop + 0.004), lr, 10)
            # foot bracket
            box(bm, (sx * bx, sy * by, deck + 0.014), (0.05, 0.05, 0.012))
    # mid brace ring
    f = p.get("brace_f", 0.35)
    zb = deck + (ztop - deck) * f
    bxm, bym = bx + (tx - bx) * f, by + (ty - by) * f
    braces = [((-bxm, -bym), (bxm, -bym)), ((-bxm, bym), (bxm, bym))]
    if p.get("side_braces", True):
        braces += [((-bxm, -bym), (-bxm, bym)), ((bxm, -bym), (bxm, bym))]
    for (x0, y0), (x1, y1) in (braces if p.get("braces", True) else []):
        tube(bm, (x0, y0, zb), (x1, y1, zb), lr * 0.7, 8)
    # cradle under the housing
    cw = p.get("cradle_w", 0.40)
    box(bm, (0, 0, ztop + p.get("cradle_t", 0.012) / 2), (cw, HD * 0.8, p.get("cradle_t", 0.012)), bevel=0.003, segs=1)
    objs.append(finish("stand", bm, p.get("stand_mat", "Stand_Aluminium"), 40))
    # ---- visor hood spanning both faces + side cheeks
    bm = bmesh.new()
    ov = p["visor_overhang"]; vt = 0.004; vw = HW + (0.0 if p.get("cheek_flush") else 0.016)
    ztop_h = HZ + HH / 2
    droop = p.get("visor_droop", 0.012)
    prism(bm, [(-HD / 2 - ov, ztop_h - droop), (-HD / 2, ztop_h), (HD / 2, ztop_h), (HD / 2 + ov, ztop_h - droop),
               (HD / 2 + ov, ztop_h - droop + vt), (HD / 2, ztop_h + vt), (-HD / 2, ztop_h + vt), (-HD / 2 - ov, ztop_h - droop + vt)][::-1],
          "x", -vw / 2, vw / 2)
    ch = p["cheek_h"]
    for sx in (-1, 1):
        if p.get("cheek_flush"):
            x0 = sx * (HW / 2 - 0.005); x1 = sx * HW / 2
        else:
            x0 = sx * (HW / 2 + 0.002); x1 = sx * (HW / 2 + 0.006)
        for sy in (-1, 1):
            poly = [(sy * HD / 2, ztop_h), (sy * (HD / 2 + ov), ztop_h - droop), (sy * HD / 2, ztop_h - ch)]
            if sy > 0:
                poly = poly[::-1]
            prism(bm, poly, "x", min(x0, x1), max(x0, x1))
    objs.append(finish("visor", bm, "Housing_Black", 30))
    # ---- bezels (front and back lips)
    bm = bmesh.new()
    bt = p.get("bezel_t", 0.006)
    rcb = max(p.get("housing_rc", 0.03) - 0.006, 0.006)
    o, i = rounded_rect(HW - 0.012, HH - 0.012, rcb, 4), rounded_rect(SW, SH, 0.004, 4)
    o = [(u, v + HZ) for u, v in o]; i = [(u, v + HZ) for u, v in i]
    frame(bm, o, i, -HD / 2 - bt, -HD / 2 + 0.001)
    frame(bm, o, i, HD / 2 - 0.001, HD / 2 + bt)
    objs.append(finish("bezel", bm, "Bezel_Black", 40))
    # ---- details: battery box, fasteners, lifting eye, ballast
    if p.get("battery"):
        bm = bmesh.new()
        bw, bd, bh = p["battery"]
        box(bm, (0, 0, deck + 0.008 + bh / 2), (bw, bd, bh), bevel=0.008, segs=2)
        objs.append(finish("battery_box", bm, "Enclosure_Grey", 35))
    bm = bmesh.new()
    for k in range(8):
        a = 2 * math.pi * (k + 0.5) / 8
        rb = pr - 0.02
        tube(bm, (rb * math.cos(a), rb * math.sin(a), deck + 0.007), (rb * math.cos(a), rb * math.sin(a), deck + 0.014), 0.007, 6)
    for sx in (-1, 1):  # cradle bolts into the housing
        for sy in (-1, 1):
            tube(bm, (sx * cw * 0.4, sy * HD * 0.25, ztop - 0.006), (sx * cw * 0.4, sy * HD * 0.25, ztop + 0.0005), 0.006, 6)
    ey = ztop_h + vt
    tube(bm, (0, 0, ey - 0.001), (0, 0, ey + 0.012), 0.016, 12)
    torus(bm, (0, 0, ey + 0.012 + 0.024), 0.022, 0.0055, 16, 6, "x")
    objs.append(finish("fasteners", bm, "Steel_Fastener", 40))
    if p.get("ballast"):
        z0, z1, r = p["ballast"]
        bm = bmesh.new()
        tube(bm, (0, 0, lower[0][1] + 0.005), (0, 0, z1 + 0.02), 0.025, 12)
        tube(bm, (0, 0, z1), (0, 0, z1 + 0.07), r, 20)
        objs.append(finish("ballast", bm, "Ballast_Steel", 40))
    return objs

# ---------------------------------------------------------------- export
def export_obj(objs, path):
    dg = bpy.context.evaluated_depsgraph_get()
    mtl_path = os.path.splitext(path)[0] + ".mtl"
    used = []
    lines = ["# RoboBoat speed-challenge LED sign buoy. Metres, Y up, origin = waterline at buoy centre, screen faces +Z.",
             "mtllib " + os.path.basename(mtl_path)]
    vo = no = 0
    tris = 0
    stats = {}
    for ob in objs:
        ev = ob.evaluated_get(dg)
        me = bpy.data.meshes.new_from_object(ev)
        me.transform(ob.matrix_world)
        me.shade_smooth()
        me.set_sharp_from_angle(angle=math.radians(ob.get("smooth_angle", 35.0)))
        me.calc_loop_triangles()
        lines.append("o " + ob.name)
        for v in me.vertices:
            x, y, z = v.co
            lines.append("v %.5f %.5f %.5f" % (x, z, -y))
        cn = me.corner_normals
        nidx = {}
        nlist = []
        for k in range(len(me.loops)):
            x, y, z = cn[k].vector
            key = (round(x, 4), round(z, 4), round(-y, 4))
            if key not in nidx:
                nidx[key] = len(nlist); nlist.append(key)
            nidx[k] = nidx[key]
        for n in nlist:
            lines.append("vn %.4f %.4f %.4f" % n)
        bymat = {}
        for t in me.loop_triangles:
            bymat.setdefault(t.material_index, []).append(t)
        for mi, ts in sorted(bymat.items()):
            mname = me.materials[mi].name
            if mname not in used:
                used.append(mname)
            lines.append("usemtl " + mname)
            for t in ts:
                lines.append("f " + " ".join("%d//%d" % (me.loops[l].vertex_index + 1 + vo, nidx[l] + 1 + no) for l in t.loops))
            tris += len(ts)
        stats[ob.name] = len(me.loop_triangles)
        vo += len(me.vertices); no += len(nlist)
        bpy.data.meshes.remove(me)
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    with open(mtl_path, "w") as f:
        for name in used:
            kd, rough, metal, ns = MATS[name]
            f.write("newmtl %s\nKa 0 0 0\nKd %.4f %.4f %.4f\nKs %.3f %.3f %.3f\nNs %d\nd 1\nillum 2\n\n"
                    % (name, *kd, *([0.5 if metal else 0.04] * 3), ns))
    return tris, stats

# ---------------------------------------------------------------- preview scene
def preview(objs, tag):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    try:
        prefs.compute_device_type = "OPTIX"; prefs.get_devices()
        for d in prefs.devices: d.use = True
        sc.cycles.device = "GPU"
    except Exception:
        pass
    sc.cycles.samples = 160
    sc.cycles.use_denoising = True
    sc.render.resolution_x, sc.render.resolution_y = 1280, 720
    sc.view_settings.view_transform = "Standard"; sc.view_settings.exposure = -0.7
    # LED dots material for the preview only
    scr = bpy.data.objects["screen"]
    m = bpy.data.materials.new("LED_Preview_Red"); m.use_nodes = True
    nt = m.node_tree; N = nt.nodes; L = nt.links
    N.clear()
    out = N.new("ShaderNodeOutputMaterial")
    tc = N.new("ShaderNodeTexCoord")
    sep = N.new("ShaderNodeSeparateXYZ"); L.new(tc.outputs["Object"], sep.inputs[0])
    pitch = 0.55 / 48
    def cell(sock):
        mul = N.new("ShaderNodeMath"); mul.operation = "MULTIPLY"; mul.inputs[1].default_value = 1 / pitch
        L.new(sock, mul.inputs[0])
        fr = N.new("ShaderNodeMath"); fr.operation = "FRACT"; L.new(mul.outputs[0], fr.inputs[0])
        sub = N.new("ShaderNodeMath"); sub.operation = "SUBTRACT"; sub.inputs[1].default_value = 0.5
        L.new(fr.outputs[0], sub.inputs[0]); return sub.outputs[0]
    cx, cz = cell(sep.outputs["X"]), cell(sep.outputs["Z"])
    comb = N.new("ShaderNodeCombineXYZ"); L.new(cx, comb.inputs[0]); L.new(cz, comb.inputs[2])
    ln = N.new("ShaderNodeVectorMath"); ln.operation = "LENGTH"; L.new(comb.outputs[0], ln.inputs[0])
    lt = N.new("ShaderNodeMath"); lt.operation = "LESS_THAN"; lt.inputs[1].default_value = 0.33
    L.new(ln.outputs["Value"], lt.inputs[0])
    em = N.new("ShaderNodeEmission"); em.inputs["Color"].default_value = (1.0, 0.02, 0.01, 1); em.inputs["Strength"].default_value = 5
    base = N.new("ShaderNodeBsdfPrincipled"); base.inputs["Base Color"].default_value = (0.01, 0.01, 0.01, 1); base.inputs["Roughness"].default_value = 0.5
    mix = N.new("ShaderNodeMixShader"); L.new(lt.outputs[0], mix.inputs[0]); L.new(base.outputs[0], mix.inputs[1]); L.new(em.outputs[0], mix.inputs[2])
    L.new(mix.outputs[0], out.inputs[0])
    scr.data.materials[0] = m
    # water: a volume of tinted glass-like water whose top is z = 0
    bm = bmesh.new(); box(bm, (0, 0, -1.5), (4000, 4000, 3)); wme = bpy.data.meshes.new("water"); bm.to_mesh(wme); bm.free()
    w = bpy.data.objects.new("water", wme); sc.collection.objects.link(w)
    wm = bpy.data.materials.new("water"); wm.use_nodes = True
    wb = wm.node_tree.nodes["Principled BSDF"]
    wb.inputs["Base Color"].default_value = (0.8, 0.95, 1.0, 1)
    wb.inputs["Roughness"].default_value = 0.03
    wb.inputs["IOR"].default_value = 1.333
    wb.inputs["Transmission Weight"].default_value = 1.0
    va = wm.node_tree.nodes.new("ShaderNodeVolumeAbsorption")
    va.inputs["Color"].default_value = (0.05, 0.35, 0.45, 1); va.inputs["Density"].default_value = 2.5
    wm.node_tree.links.new(va.outputs[0], wm.node_tree.nodes["Material Output"].inputs["Volume"])
    sc_ = wm.node_tree.nodes.new("ShaderNodeVolumeScatter")
    w.data.materials.append(wm)
    # sky + sun
    world = bpy.data.worlds.new("sky"); sc.world = world; world.use_nodes = True
    sky = world.node_tree.nodes.new("ShaderNodeTexSky")
    try:
        sky.sky_type = "MULTIPLE_SCATTERING"
    except Exception:
        pass
    sky.sun_elevation = math.radians(40); sky.sun_rotation = math.radians(-60)
    try: sky.sun_disc = False
    except Exception: pass
    bg = world.node_tree.nodes["Background"]; bg.inputs["Strength"].default_value = 0.35
    world.node_tree.links.new(sky.outputs[0], bg.inputs[0])
    sun = bpy.data.lights.new("sun", "SUN"); sun.energy = 4.0; sun.angle = math.radians(1.5)
    so = bpy.data.objects.new("sun", sun); sc.collection.objects.link(so)
    so.rotation_euler = (math.radians(50), 0, math.radians(-150))
    cam = bpy.data.cameras.new("cam"); co = bpy.data.objects.new("cam", cam); sc.collection.objects.link(co); sc.camera = co
    views = {
        "front34": ((4 * math.sin(math.radians(35)), -4 * math.cos(math.radians(35)), 1.0), (0, 0, 0.42), 50),
        "side":    ((4.0, 0.0, 1.0), (0, 0, 0.42), 50),
        "back":    ((-4 * math.sin(math.radians(30)), 4 * math.cos(math.radians(30)), 1.0), (0, 0, 0.42), 50),
        "close":   ((1.6 * math.sin(math.radians(28)), -1.6 * math.cos(math.radians(28)), 1.05), (0, 0, 0.58), 40),
        "far20m":  ((20 * math.sin(math.radians(20)), -20 * math.cos(math.radians(20)), 1.5), (0, 0, 0.4), 50),
    }
    for name, (pos, tgt, lens) in views.items():
        co.location = pos; cam.lens = lens
        co.rotation_euler = (Vector(tgt) - Vector(pos)).to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = os.path.join(OUT, "preview_%s%s.png" % (tag, name))
        bpy.ops.render.render(write_still=True)

# ---------------------------------------------------------------- main
for ob in list(bpy.data.objects):
    bpy.data.objects.remove(ob)
make_materials()
objs = build(PASSES[PASS])
tris, stats = export_obj(objs, os.path.join(OUT, "led_sign_buoy.obj" if PASS == FINAL else "led_sign_buoy_pass%d.obj" % PASS))
print("PASS", PASS, "TRIS", tris, stats)
if RENDER:
    preview(objs, "" if PASS == FINAL else "p%d_" % PASS)
