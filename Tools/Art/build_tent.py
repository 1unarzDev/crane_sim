"""Build a 10x10 ft pop-up canopy tent (RoboBoat shore tent) and export Tent.obj/.mtl.

Run: blender -b --factory-startup --python /tmp/crane-art/tent/build_tent.py [-- --no-render]

Blender scene is Z-up, metres. Footprint 3.05 x 3.05 m centred on (2.51, 2.51), ground z=0.
OBJ is written with forward=Y, up=Z so the file keeps Blender's coordinates (Z up),
matching the Onshape-exported Tent.obj it replaces.
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

OUT = "/tmp/crane-art/tent"
CX, CY = 2.51, 2.51
HALF = 3.05 / 2          # canopy / footprint half-width
LEG = 0.040              # outer leg tube
LEG_IN = 0.034           # telescoping inner tube
LEG_C = HALF - LEG / 2   # leg centre offset from tent centre
EAVE = 2.20
PEAK = 3.12              # fabric peak (vent cap top reaches ~3.22)
TRUSS_TOP = 2.17
TRUSS_BOT = 1.86
VALANCE = 0.25

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
DO_RENDER = "--no-render" not in argv

# ----------------------------------------------------------------- scene reset
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def make_mat(name, rgb, rough, metal=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    m.diffuse_color = (*rgb, 1.0)
    return m


MATS = {
    "CanopyWhite": make_mat("CanopyWhite", (0.86, 0.86, 0.84), 0.75),
    "ValanceNavy": make_mat("ValanceNavy", (0.03, 0.06, 0.20), 0.75),
    "Aluminium": make_mat("Aluminium", (0.70, 0.71, 0.73), 0.30, 1.0),
    "BlackPlastic": make_mat("BlackPlastic", (0.02, 0.02, 0.02), 0.50),
    "TableWhite": make_mat("TableWhite", (0.90, 0.90, 0.88), 0.45),
    "ChairFabric": make_mat("ChairFabric", (0.04, 0.045, 0.05), 0.85),
}

# Geometry is accumulated per material into one bmesh each, then made into objects.
BMS = {k: bmesh.new() for k in MATS}
BMS["CanopyCap"] = bmesh.new()   # canopy fabric, flat-shaded (vent cap)
BMAT = {"CanopyCap": "CanopyWhite"}


def box(mat, p0, p1, w, h, up=Vector((0, 0, 1))):
    """Rectangular beam from p0 to p1, cross-section w (side) x h (along 'up')."""
    p0, p1 = Vector(p0), Vector(p1)
    d = (p1 - p0)
    ax = d.normalized()
    u = Vector(up)
    if abs(ax.dot(u.normalized())) > 0.99:
        u = Vector((1, 0, 0)) if abs(ax.x) < 0.9 else Vector((0, 1, 0))
    side = ax.cross(u).normalized()
    upv = side.cross(ax).normalized()
    bm = BMS[mat]
    vs = []
    for p in (p0, p1):
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            vs.append(bm.verts.new(p + side * (sx * w / 2) + upv * (sy * h / 2)))
    f = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    faces = [bm.faces.new([vs[i] for i in q]) for q in f]
    bmesh.ops.recalc_face_normals(bm, faces=faces)


def aabb(mat, lo, hi):
    lo, hi = Vector(lo), Vector(hi)
    c = (lo + hi) / 2
    box(mat, (c.x, c.y, lo.z), (c.x, c.y, hi.z), hi.x - lo.x, hi.y - lo.y, up=(0, 1, 0))


def tube(mat, p0, p1, r, seg=8):
    p0, p1 = Vector(p0), Vector(p1)
    ax = (p1 - p0).normalized()
    ref = Vector((0, 0, 1)) if abs(ax.z) < 0.9 else Vector((1, 0, 0))
    a = ax.cross(ref).normalized()
    b = ax.cross(a).normalized()
    bm = BMS[mat]
    rings = []
    for p in (p0, p1):
        rings.append([bm.verts.new(p + (a * math.cos(t) + b * math.sin(t)) * r)
                      for t in (2 * math.pi * i / seg for i in range(seg))])
    faces = []
    for i in range(seg):
        j = (i + 1) % seg
        faces.append(bm.faces.new((rings[0][i], rings[0][j], rings[1][j], rings[1][i])))
    faces.append(bm.faces.new(rings[0][::-1]))
    faces.append(bm.faces.new(rings[1]))
    bmesh.ops.recalc_face_normals(bm, faces=faces)


def W(x, y, z):
    return Vector((CX + x, CY + y, z))


# ------------------------------------------------------------------ legs
corners = [(sx, sy) for sx in (-1, 1) for sy in (-1, 1)]
for sx, sy in corners:
    x, y = sx * LEG_C, sy * LEG_C
    # foot plate + boss
    aabb("BlackPlastic", W(x - 0.065, y - 0.065, 0), W(x + 0.065, y + 0.065, 0.012))
    aabb("BlackPlastic", W(x - 0.028, y - 0.028, 0.012), W(x + 0.028, y + 0.028, 0.06))
    # inner (lower) telescoping tube, outer (upper) tube, black sleeve at the joint
    aabb("Aluminium", W(x - LEG_IN / 2, y - LEG_IN / 2, 0.06), W(x + LEG_IN / 2, y + LEG_IN / 2, 1.20))
    aabb("Aluminium", W(x - LEG / 2, y - LEG / 2, 1.10), W(x + LEG / 2, y + LEG / 2, TRUSS_TOP))
    aabb("BlackPlastic", W(x - 0.026, y - 0.026, 1.06), W(x + 0.026, y + 0.026, 1.14))
    # sliding bracket (truss lower pivot) and top corner bracket
    aabb("BlackPlastic", W(x - 0.03, y - 0.03, TRUSS_BOT - 0.05), W(x + 0.03, y + 0.03, TRUSS_BOT + 0.03))
    aabb("BlackPlastic", W(x - 0.033, y - 0.033, TRUSS_TOP - 0.05), W(x + 0.033, y + 0.033, EAVE - 0.01))
    # push-button pin on outer face of the upper tube
    aabb("BlackPlastic", W(x + sx * LEG / 2, y - 0.006, 1.55), W(x + sx * (LEG / 2 + 0.008), y + 0.006, 1.57))

# ------------------------------------------------------------------ side scissor truss
BAYS = 3
BAR_W, BAR_T = 0.022, 0.009   # flat bar 22 x 9 mm


def side_truss(p_a, p_b, outward):
    """X-scissor between two leg centres (2D points in tent-local xy), outward is unit 2D."""
    a, b = Vector((*p_a, 0)), Vector((*p_b, 0))
    along = (b - a)
    L = along.length
    t = along.normalized()
    o = Vector((*outward, 0))
    inset = LEG / 2 + 0.012
    start = a + t * inset
    span = L - 2 * inset
    bay = span / BAYS
    zt, zb = TRUSS_TOP - 0.02, TRUSS_BOT + 0.0
    # alternate the two bar layers slightly in/out so crossings don't coincide
    for i in range(BAYS):
        s0 = start + t * (bay * i)
        s1 = start + t * (bay * (i + 1))
        p_lo0 = W(*(s0.xy), zb); p_hi1 = W(*(s1.xy), zt)
        p_hi0 = W(*(s0.xy), zt); p_lo1 = W(*(s1.xy), zb)
        off1 = o * 0.006
        off2 = -o * 0.006
        box("Aluminium", p_lo0 + off1, p_hi1 + off1, BAR_T, BAR_W, up=(0, 0, 1))
        box("Aluminium", p_hi0 + off2, p_lo1 + off2, BAR_T, BAR_W, up=(0, 0, 1))
        # pivot bolt at the crossing
        mid = (s0 + s1) / 2
        c = W(*(mid.xy), (zt + zb) / 2)
        tube("BlackPlastic", c + o * 0.016, c - o * 0.016, 0.009, seg=8)
        # hinge nodes at bay joints (top and bottom)
        if i > 0:
            for z in (zt, zb):
                n = W(*(s0.xy), z)
                tube("BlackPlastic", n + o * 0.016, n - o * 0.016, 0.011, seg=8)
    # top rail tying the corner brackets (the canopy edge rests on it)
    box("Aluminium", W(*(start.xy), TRUSS_TOP + 0.005), W(*((start + t * span).xy), TRUSS_TOP + 0.005),
        0.016, 0.016)


lc = LEG_C
side_truss((-lc, -lc), (lc, -lc), (0, -1))
side_truss((lc, -lc), (lc, lc), (1, 0))
side_truss((lc, lc), (-lc, lc), (0, 1))
side_truss((-lc, lc), (-lc, -lc), (-1, 0))

# ------------------------------------------------------------------ roof rafters + centre pole
HUB_Z = PEAK - 0.06
for sx, sy in corners:
    c = W(sx * lc, sy * lc, EAVE - 0.02)
    hub = W(sx * 0.05, sy * 0.05, HUB_Z - 0.03)
    # straight rafter running ~3 cm under the fabric ridge
    box("Aluminium", c, hub, 0.016, 0.022)
aabb("BlackPlastic", W(-0.06, -0.06, HUB_Z - 0.05), W(0.06, 0.06, HUB_Z + 0.01))
tube("Aluminium", W(0, 0, HUB_Z - 0.55), W(0, 0, HUB_Z - 0.05), 0.014, seg=10)
aabb("BlackPlastic", W(-0.04, -0.04, HUB_Z - 0.62), W(0.04, 0.04, HUB_Z - 0.55))
# centre pole lower links to the rafters (the inner scissor ends)
for sx, sy in corners:
    rc = W(sx * lc, sy * lc, EAVE - 0.02).lerp(W(sx * 0.05, sy * 0.05, HUB_Z - 0.03), 0.62) - Vector((0, 0, 0.02))
    box("Aluminium", W(sx * 0.04, sy * 0.04, HUB_Z - 0.58), rc, 0.014, 0.018)
    aabb("BlackPlastic", rc - Vector((0.018, 0.018, 0.012)), rc + Vector((0.018, 0.018, 0.012)))

# ------------------------------------------------------------------ canopy fabric
N = 56
H = HALF + 0.01


def canopy_z(x, y):
    m = max(abs(x), abs(y))
    z = EAVE + (PEAK - EAVE) * (1 - m / H)
    d_r = abs(abs(x) - abs(y)) / math.sqrt(2)        # distance to diagonal ridge (rafter)
    d_e = H - m                                       # distance to eave (truss top rail)
    k = 1 - m / H                                     # 0 at eave, 1 at peak
    sag = 0.09 * math.tanh(d_r / 0.35) * math.tanh(d_e / 0.25) * (1 - k) ** 0.6
    return z - sag


bm = BMS["CanopyWhite"]
grid = [[bm.verts.new(W(-H + 2 * H * i / N, -H + 2 * H * j / N,
                       canopy_z(-H + 2 * H * i / N, -H + 2 * H * j / N)))
         for j in range(N + 1)] for i in range(N + 1)]
canopy_faces = []
for i in range(N):
    for j in range(N):
        a, b, c, d = grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]
        # split quads along the diagonal that follows the pyramid ridges
        if (i < N // 2) == (j < N // 2):
            canopy_faces += [bm.faces.new((a, b, c)), bm.faces.new((a, c, d))]
        else:
            canopy_faces += [bm.faces.new((a, b, d)), bm.faces.new((b, c, d))]
bm.normal_update()
for f in canopy_faces:
    if f.normal.z < 0:
        f.normal_flip()
# thickness: an underside sheet 6 mm below with reversed winding, plus a rim -> closed shell
T = 0.006
low = [[bm.verts.new(v.co - Vector((0, 0, T))) for v in row] for row in grid]
for i in range(N):
    for j in range(N):
        a, b, c, d = low[i][j], low[i + 1][j], low[i + 1][j + 1], low[i][j + 1]
        if (i < N // 2) == (j < N // 2):
            bm.faces.new((c, b, a)); bm.faces.new((d, c, a))
        else:
            bm.faces.new((d, b, a)); bm.faces.new((d, c, b))
border = ([(k, 0) for k in range(N)] + [(N, k) for k in range(N)] +
          [(N - k, N) for k in range(N)] + [(0, N - k) for k in range(N)])
for n_, (i, j) in enumerate(border):
    i2, j2 = border[(n_ + 1) % len(border)]
    bm.faces.new((grid[i][j], low[i][j], low[i2][j2], grid[i2][j2]))

# vent cap: small raised pyramid over the peak, with a short riser
VC = 0.28
cap_lo, cap_hi = PEAK - 0.06, PEAK + 0.10
bmc = BMS["CanopyCap"]
ring_lo = [bmc.verts.new(W(sx * VC, sy * VC, cap_lo)) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
ring_in = [bmc.verts.new(W(sx * (VC - 0.01), sy * (VC - 0.01), cap_lo + 0.006)) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
apex = bmc.verts.new(W(0, 0, cap_hi))
apex_in = bmc.verts.new(W(0, 0, cap_hi - 0.006))
cap_faces = []
for i in range(4):
    j = (i + 1) % 4
    cap_faces.append(bmc.faces.new((ring_lo[i], ring_lo[j], apex)))
    cap_faces.append(bmc.faces.new((ring_in[j], ring_in[i], apex_in)))
    cap_faces.append(bmc.faces.new((ring_lo[j], ring_lo[i], ring_in[i], ring_in[j])))
bmesh.ops.recalc_face_normals(bmc, faces=cap_faces)
bmc.normal_update()
if sum(f.calc_area() * f.normal.dot(f.calc_center_median() - W(0, 0, 0)) for f in cap_faces) < 0:
    for f in cap_faces:
        f.normal_flip()
for sx, sy in corners:   # riser posts under the cap
    tube("BlackPlastic", W(sx * 0.12, sy * 0.12, PEAK - 0.06), W(sx * 0.12, sy * 0.12, cap_lo + 0.03), 0.008, 6)

# ------------------------------------------------------------------ valance
VS = 40
VO = H + 0.004          # just outside the canopy edge
bmv = BMS["ValanceNavy"]
for side in range(4):
    ang = side * math.pi / 2
    rot = Matrix.Rotation(ang, 3, "Z")
    outer, inner = [], []
    for k in range(VS + 1):
        s = -(VO - 0.002) + 2 * (VO - 0.002) * k / VS
        wave = 0.006 * math.sin(s * 9.0) if 0 < k < VS else 0.0
        top_o = rot @ Vector((s, -(VO), EAVE + 0.012))
        bot_o = rot @ Vector((s, -(VO + wave), EAVE + 0.012 - VALANCE))
        top_i = rot @ Vector((s, -(VO - 0.004), EAVE + 0.012))
        bot_i = rot @ Vector((s, -(VO - 0.004 + wave), EAVE + 0.012 - VALANCE))
        outer.append((bmv.verts.new(W(*top_o)), bmv.verts.new(W(*bot_o))))
        inner.append((bmv.verts.new(W(*top_i)), bmv.verts.new(W(*bot_i))))
    vf = []
    for k in range(VS):
        o0, o1, i0, i1 = outer[k], outer[k + 1], inner[k], inner[k + 1]
        vf.append(bmv.faces.new((o0[0], o0[1], o1[1], o1[0])))     # outside
        vf.append(bmv.faces.new((i1[0], i1[1], i0[1], i0[0])))     # inside
        vf.append(bmv.faces.new((o0[1], i0[1], i1[1], o1[1])))     # hem bottom
        vf.append(bmv.faces.new((o0[0], o1[0], i1[0], i0[0])))     # top
    vf.append(bmv.faces.new((outer[0][0], inner[0][0], inner[0][1], outer[0][1])))
    vf.append(bmv.faces.new((outer[-1][1], inner[-1][1], inner[-1][0], outer[-1][0])))
    bmesh.ops.recalc_face_normals(bmv, faces=vf)

# ------------------------------------------------------------------ 6 ft folding table
TL, TW, TH = 1.83, 0.76, 0.74
tx, ty = 0.0, 0.55          # towards the back (+y) of the tent
aabb("TableWhite", W(tx - TL / 2, ty - TW / 2, TH - 0.045), W(tx + TL / 2, ty + TW / 2, TH))
aabb("Aluminium", W(tx - TL / 2 + 0.03, ty - TW / 2 + 0.03, TH - 0.07), W(tx + TL / 2 - 0.03, ty - TW / 2 + 0.05, TH - 0.045))
aabb("Aluminium", W(tx - TL / 2 + 0.03, ty + TW / 2 - 0.05, TH - 0.07), W(tx + TL / 2 - 0.03, ty + TW / 2 - 0.03, TH - 0.045))
for sxl in (-1, 1):
    lx = tx + sxl * (TL / 2 - 0.20)
    for syl in (-1, 1):
        ly = ty + syl * (TW / 2 - 0.08)
        tube("Aluminium", W(lx, ly, 0.02), W(lx, ly, TH - 0.07), 0.013, 8)
        aabb("BlackPlastic", W(lx - 0.02, ly - 0.02, 0), W(lx + 0.02, ly + 0.02, 0.025))
    tube("Aluminium", W(lx, ty - TW / 2 + 0.08, 0.12), W(lx, ty + TW / 2 - 0.08, 0.12), 0.011, 8)
    # fold brace from leg pair to the table centre rail
    tube("Aluminium", W(lx, ty, 0.12), W(tx + sxl * 0.25, ty, TH - 0.07), 0.009, 8)


# ------------------------------------------------------------------ folding chairs
def chair(px, py, yaw):
    R = Matrix.Rotation(yaw, 3, "Z")

    def P(x, y, z):
        v = R @ Vector((x, y, z))
        return W(px + v.x, py + v.y, v.z)

    sw, sd, sh = 0.44, 0.42, 0.45
    # seat (fabric slab), back panel
    box("ChairFabric", P(0, -sd / 2, sh), P(0, sd / 2, sh + 0.01), sw, 0.035, up=R @ Vector((0, 0, 1)))
    box("ChairFabric", P(0, sd / 2 + 0.02, sh + 0.22), P(0, sd / 2 + 0.05, sh + 0.42), sw, 0.03,
        up=R @ Vector((0, 1, 0)))
    for s in (-1, 1):
        x = s * (sw / 2 + 0.012)
        # rear leg/back upright (one tube, slight lean), front leg crossing to back
        tube("Aluminium", P(x, sd / 2 - 0.02, 0.012), P(x, sd / 2 + 0.06, sh + 0.45), 0.011, 8)
        tube("Aluminium", P(x, -sd / 2 - 0.02, 0.012), P(x, sd / 2 - 0.02, sh - 0.01), 0.011, 8)
        tube("Aluminium", P(x, -sd / 2, sh - 0.01), P(x, sd / 2 - 0.02, sh - 0.01), 0.010, 8)
        tube("Aluminium", P(x, -sd / 2, sh - 0.01), P(x, -sd / 2 + 0.06, 0.012), 0.011, 8)
        for yy in (sd / 2 - 0.02, -sd / 2 + 0.06):
            n = P(x, yy, 0)
            aabb("BlackPlastic", n - Vector((0.017, 0.017, 0)), n + Vector((0.017, 0.017, 0.02)))
    tube("Aluminium", P(-sw / 2, -sd / 2 + 0.03, 0.18), P(sw / 2, -sd / 2 + 0.03, 0.18), 0.009, 8)


chair(-0.45, -0.12, math.radians(180 + 8))
chair(0.50, -0.20, math.radians(180 - 15))

# ------------------------------------------------------------------ objects
tent_objs = []
for name, bmx in BMS.items():
    if not bmx.faces:
        continue
    bmesh.ops.remove_doubles(bmx, verts=bmx.verts, dist=1e-6)
    me = bpy.data.meshes.new(name)
    bmx.to_mesh(me)
    bmx.free()
    me.materials.append(MATS[BMAT.get(name, name)])
    ob = bpy.data.objects.new("Tent_" + name, me)
    scene.collection.objects.link(ob)
    tent_objs.append(ob)
for ob in tent_objs:
    for p in ob.data.polygons:
        p.use_smooth = ob.name == "Tent_CanopyWhite"

# join into one object for export
bpy.ops.object.select_all(action="DESELECT")
for ob in tent_objs:
    ob.select_set(True)
bpy.context.view_layer.objects.active = tent_objs[0]
bpy.ops.object.join()
tent = bpy.context.view_layer.objects.active
tent.name = "Tent"
tent.data.name = "Tent"

tris = sum(len(p.vertices) - 2 for p in tent.data.polygons)
print(f"TRIANGLES {tris}")

bpy.ops.object.select_all(action="DESELECT")
tent.select_set(True)
bpy.ops.wm.obj_export(
    filepath=os.path.join(OUT, "Tent.obj"),
    export_selected_objects=True,
    forward_axis="Y", up_axis="Z",
    apply_modifiers=True, export_normals=True, export_uv=False,
    export_materials=True, export_triangulated_mesh=False,
    path_mode="STRIP",
)

# Rewrite the MTL as plain Kd/Ns (+ zero Ka, small Ks). Kd is written in sRGB (display) values,
# which is how Unity's OBJ importer reads colours; Blender's own export writes linear values.
def lin2srgb(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


NS_KS = {"Aluminium": (300, 0.6), "BlackPlastic": (60, 0.15), "CanopyWhite": (10, 0.05),
         "ValanceNavy": (10, 0.05), "TableWhite": (80, 0.2), "ChairFabric": (5, 0.03)}
with open(os.path.join(OUT, "Tent.mtl"), "w") as fh:
    fh.write("# Tent materials (Kd in sRGB). Built by build_tent.py\n")
    for name, m in MATS.items():
        r, g, b, _ = m.diffuse_color
        ns, ks = NS_KS[name]
        fh.write(f"\nnewmtl {name}\nKa 0.0000 0.0000 0.0000\n"
                 f"Kd {lin2srgb(r):.4f} {lin2srgb(g):.4f} {lin2srgb(b):.4f}\n"
                 f"Ks {ks:.4f} {ks:.4f} {ks:.4f}\nNs {ns}\nd 1\nillum 2\n")

# verify bounds by parsing the written file
xs, ys, zs = [], [], []
with open(os.path.join(OUT, "Tent.obj")) as fh:
    for line in fh:
        if line.startswith("v "):
            _, a, b, c = line.split()[:4]
            xs.append(float(a)); ys.append(float(b)); zs.append(float(c))
print(f"OBJ_BOUNDS x {min(xs):.4f}..{max(xs):.4f} y {min(ys):.4f}..{max(ys):.4f} z {min(zs):.4f}..{max(zs):.4f}")

if not DO_RENDER:
    sys.exit(0)

# ------------------------------------------------------------------ preview renders
ground_me = bpy.data.meshes.new("Ground")
gbm = bmesh.new()
bmesh.ops.create_grid(gbm, x_segments=1, y_segments=1, size=40)
gbm.to_mesh(ground_me); gbm.free()
ground = bpy.data.objects.new("Ground", ground_me)
ground.location = (CX, CY, -0.001)
scene.collection.objects.link(ground)
ground_me.materials.append(make_mat("Grass", (0.20, 0.28, 0.12), 0.9))

world = bpy.data.worlds.new("Sky")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.45, 0.62, 0.85, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.8
scene.world = world

sun_d = bpy.data.lights.new("Sun", "SUN")
sun_d.energy = 4.0
sun_d.angle = math.radians(2)
sun = bpy.data.objects.new("Sun", sun_d)
sun.rotation_euler = (math.radians(40), math.radians(10), math.radians(-35))
scene.collection.objects.link(sun)

scene.render.engine = "CYCLES"
scene.cycles.samples = 64
scene.cycles.use_denoising = True
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"
    prefs.get_devices()
    for d in prefs.devices:
        d.use = True
    scene.cycles.device = "GPU"
except Exception as e:  # noqa: BLE001
    print("GPU setup failed, CPU render:", e)
scene.render.resolution_x, scene.render.resolution_y = 1280, 720
scene.view_settings.view_transform = "AgX"

cam_d = bpy.data.cameras.new("Cam")
cam = bpy.data.objects.new("Cam", cam_d)
scene.collection.objects.link(cam)
scene.camera = cam


def shoot(name, loc, target, lens=35):
    cam.location = Vector(loc)
    cam_d.lens = lens
    d = Vector(target) - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = os.path.join(OUT, f"preview_{name}.png")
    bpy.ops.render.render(write_still=True)


tgt = (CX, CY, 1.5)
a = math.radians(-55)   # front (-y) three-quarter
shoot("front34", (CX + 8 * math.cos(a), CY + 8 * math.sin(a), 1.7), tgt)
shoot("side", (CX + 8, CY, 1.7), tgt)
shoot("under", (CX - 0.9, CY - 1.1, 1.25), (CX + 0.2, CY + 0.2, 2.9), lens=16)
a = math.radians(-120)
shoot("high", (CX + 8 * math.cos(a), CY + 8 * math.sin(a), 5.5), (CX, CY, 1.3))
