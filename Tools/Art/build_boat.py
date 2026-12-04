"""Blastoise visual model for the Unity HDRP sim (public GPL repo).

BOAT_BLEND=/path/to/roboboat_blastoise.blend blender -b --factory-startup --python /tmp/crane-art/boat/build_boat.py

Reads the textured CAD-packet .blend (read only), removes the two vendor sensor meshes (non-redistributable)
and replaces them with look-alikes modelled here from primitives, decimates only the dense team parts,
box-projects real-scale UVs onto the carbon hulls, flattens materials to simple Principled values and
writes blastoise_visual.obj/.mtl (+ carbon_twill_albedo.png) in Unity's axis convention (-Z forward, Y up).
"""
import bpy, bmesh, math, os, json
from mathutils import Vector, Matrix

SRC = os.environ["BOAT_BLEND"]   # the CAD packet's textured .blend (4_blender_textured/roboboat_blastoise.blend)
OUT = "/tmp/crane-art/boat"
OBJ = os.path.join(OUT, "blastoise_visual.obj")
MTL = os.path.join(OUT, "blastoise_visual.mtl")
TEX = "carbon_twill_albedo.png"

bpy.ops.wm.open_mainfile(filepath=SRC)
scn = bpy.context.scene
root = bpy.data.objects["Blastoise"]
assert root.matrix_world == Matrix(), "root not at identity; export would not be in the root frame"


def tris(o):
    me = o.data
    me.calc_loop_triangles()
    return len(me.loop_triangles)


before = {o.name: tris(o) for o in bpy.data.objects if o.type == 'MESH'}

# ---------------------------------------------------------------- 1. vendor sensors out
cam_frame = bpy.data.objects["camera_frame"].matrix_world.copy()
lid_frame = bpy.data.objects["lidar_frame"].matrix_world.copy()
for n in ("front_camera", "lidar"):
    me = bpy.data.objects[n].data
    bpy.data.objects.remove(bpy.data.objects[n])
    if me.users == 0:
        bpy.data.meshes.remove(me)
for m in list(bpy.data.materials):
    if m.name.startswith(("BL_ZED_", "BL_VLP16_")) or m.name == "Material":
        bpy.data.materials.remove(m)

# ---------------------------------------------------------------- materials (flat Principled, mirrored to MTL)
# name: (linear base colour, roughness, metallic, MTL Ks (sRGB-ish), MTL Ns)
MATS = {
    "BL_Hull_CarbonTwill": ((0.020, 0.020, 0.022), 0.08, 0.0, 0.50, 450),
    "BL_Frame_PolishedAl": ((0.91, 0.92, 0.93), 0.11, 1.0, 0.90, 800),
    "BL_EBox_GreyPolymer": ((0.40, 0.405, 0.41), 0.55, 0.0, 0.10, 40),
    "BL_T200_Body": ((0.03, 0.03, 0.032), 0.38, 0.0, 0.20, 120),
    "BL_T200_Prop_Blue": ((0.0, 0.11, 0.62), 0.22, 0.0, 0.35, 250),
    "BL_Pump_Body": ((0.03, 0.03, 0.03), 0.45, 0.0, 0.15, 90),
    "BL_Dropper_Print": ((0.13, 0.13, 0.135), 0.60, 0.0, 0.08, 30),
    "BL_Head_Mast": ((0.035, 0.035, 0.037), 0.42, 0.0, 0.25, 110),
    "BL_Print_BlackPETG": ((0.018, 0.018, 0.02), 0.55, 0.0, 0.10, 40),
    "BL_Print_GreyPETG": ((0.08, 0.085, 0.09), 0.50, 0.0, 0.10, 50),
    "BL_Stainless": ((0.62, 0.62, 0.60), 0.22, 1.0, 0.80, 500),
    "BL_Cable": ((0.012, 0.012, 0.013), 0.45, 0.0, 0.15, 90),
    # look-alike sensors (new)
    "LA_Cam_AnodisedGrey": ((0.045, 0.047, 0.052), 0.35, 1.0, 0.35, 180),
    "LA_Cam_Glass": ((0.004, 0.004, 0.005), 0.04, 0.0, 0.90, 900),
    "LA_Cam_Lens": ((0.0, 0.0, 0.0), 0.02, 0.0, 1.00, 1000),
    "LA_Lidar_BrushedAl": ((0.78, 0.79, 0.80), 0.28, 1.0, 0.70, 300),
    "LA_Lidar_Window": ((0.006, 0.005, 0.008), 0.05, 0.0, 0.90, 900),
}


def flat_material(name):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    o = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(b.outputs[0], o.inputs[0])
    col, r, met, _, _ = MATS[name]
    b.inputs["Base Color"].default_value = (*col, 1)
    b.inputs["Roughness"].default_value = r
    b.inputs["Metallic"].default_value = met
    m.diffuse_color = (*col, 1)
    return m


for n in MATS:
    flat_material(n)
M = bpy.data.materials

# ---------------------------------------------------------------- 2. look-alike sensors (from primitives)
col = root.users_collection[0]


def new_obj(name, bm, mats):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for mn in mats:
        me.materials.append(M[mn])
    o = bpy.data.objects.new(name, me)
    col.objects.link(o)
    o.parent = root
    return o


def add_box(bm, size, center, mat=0):
    r = bmesh.ops.create_cube(bm, size=1.0)
    vs = r["verts"]
    bmesh.ops.scale(bm, vec=size, verts=vs)
    bmesh.ops.translate(bm, vec=center, verts=vs)
    for f in {f for v in vs for f in v.link_faces}:
        f.material_index = mat
    return vs


def add_cyl(bm, r, depth, center, axis='Z', seg=48, mat=0, r2=None):
    res = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=seg,
                                radius1=r, radius2=r if r2 is None else r2, depth=depth)
    vs = res["verts"]
    if axis == 'X':
        bmesh.ops.rotate(bm, verts=vs, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, 'Y'))
    bmesh.ops.translate(bm, vec=center, verts=vs)
    for f in {f for v in vs for f in v.link_faces}:
        f.material_index = mat
    return vs


# --- ZED 2i look-alike. Real ZED 2i: 175.25 W x 30.25 H x 43.10 D mm (matches the placeholder bbox in the packet:
#     x .379-.422 (43 deep), z .2474-.2776 (30 tall)). Same placement as the placeholder/vendor model: base on the
#     camera_frame height, front face 10 mm behind the frame origin, long axis along body Y.
W, D, H = 0.175, 0.043, 0.030
cf = cam_frame.translation
front_x = cf.x - 0.010
body_c = Vector((front_x - D / 2, cf.y, cf.z + 0.0014 + H / 2))
bm = bmesh.new()
add_box(bm, (D, W, H), body_c, 0)
bmesh.ops.bevel(bm, geom=list(bm.edges), offset=0.0055, segments=5, profile=0.5, affect='EDGES', clamp_overlap=True)
# rounder ends: extra bevel already gives 5.5 mm radii all round
# glossy dark glass strip on the front face
gs = add_box(bm, (0.0008, 0.150, 0.020), (front_x + 0.0003, cf.y, body_c.z), 1)
# two lenses 120 mm apart: black bezel ring + glossy lens
for s in (-1, 1):
    y = cf.y + s * 0.060
    add_cyl(bm, 0.0085, 0.0012, (front_x + 0.0010, y, body_c.z), axis='X', seg=40, mat=2)
    add_cyl(bm, 0.0062, 0.0008, (front_x + 0.0019, y, body_c.z), axis='X', seg=40, mat=1)
zed = new_obj("cam_lookalike", bm, ["LA_Cam_AnodisedGrey", "LA_Cam_Glass", "LA_Cam_Lens"])

# pass 2: the packet has no camera mount (the camera floated 10 cm above the cross bar, 7.6 cm ahead of the post).
# Simple aluminium bracket: a 3 mm plate from the sensor post's front face (x 0.3025, 25 mm tube) to under the
# camera, plus a riser plate on the post face. Separate object so it can be dropped if the real mount differs.
POST_FRONT, POST_HALF = 0.3025, 0.0127
cam_bottom = body_c.z - H / 2
bm = bmesh.new()
x0, x1 = POST_FRONT, front_x - 0.006
add_box(bm, (x1 - x0, 0.030, 0.003), ((x0 + x1) / 2, cf.y, cam_bottom - 0.0015), 0)      # shelf under the camera
add_box(bm, (0.003, 0.030, 0.040), (POST_FRONT + 0.0015, cf.y, cam_bottom - 0.020), 0)   # riser clamped to post
add_box(bm, (0.012, 0.0045, 0.030), (POST_FRONT + 0.009, cf.y - 0.0128, cam_bottom - 0.018), 0)  # gussets
add_box(bm, (0.012, 0.0045, 0.030), (POST_FRONT + 0.009, cf.y + 0.0128, cam_bottom - 0.018), 0)
add_cyl(bm, 0.004, 0.003, (front_x - D / 2, cf.y, cam_bottom - 0.0045), seg=24, mat=0)    # 1/4-20 screw head
bracket = new_obj("cam_bracket", bm, ["BL_Frame_PolishedAl"])

# --- VLP-16 Puck look-alike: Ø103 x 72 mm, centred on lidar_frame (frame = optical centre, as in the URDF /
#     placeholder: base z = frame - 36 mm). Bottom cap 18 mm, window band 35 mm, top cap 19 mm with 3 shallow fins.
lf = lid_frame.translation
R, HT = 0.0515, 0.072
z0 = lf.z - HT / 2
bm = bmesh.new()
add_cyl(bm, R, 0.0185, (lf.x, lf.y, z0 + 0.0185 / 2), seg=64, mat=0)                     # bottom cap
add_cyl(bm, R - 0.0008, 0.035, (lf.x, lf.y, z0 + 0.0185 + 0.035 / 2), seg=64, mat=1)    # window band
zt = z0 + 0.0185 + 0.035
add_cyl(bm, R - 0.0025, 0.0175, (lf.x, lf.y, zt + 0.0175 / 2), seg=64, mat=0)           # top cap core
for i in range(3):                                                                       # fins (2 mm proud, 2.5 mm thick)
    add_cyl(bm, R, 0.0025, (lf.x, lf.y, zt + 0.0035 + i * 0.0050), seg=64, mat=0)
add_cyl(bm, R - 0.0060, 0.0010, (lf.x, lf.y, zt + 0.0175 + 0.0005), seg=64, mat=0)      # top face lip (top = base + 72 mm)
lid = new_obj("lidar_lookalike", bm, ["LA_Lidar_BrushedAl", "LA_Lidar_Window"])

# small cable out of the base, aft, then down to the existing post cable run
cu = bpy.data.curves.new("lidar_cable_curve", 'CURVE')
cu.dimensions = '3D'
cu.bevel_depth = 0.0028
cu.bevel_resolution = 3
cu.resolution_u = 6
sp = cu.splines.new('BEZIER')
pts = [(lf.x - R + 0.004, lf.y, z0 + 0.008), (lf.x - R - 0.010, lf.y, z0 + 0.006),
       (lf.x - R - 0.016, lf.y, z0 - 0.006), (0.2335, 0.0045, 0.3421)]
sp.bezier_points.add(len(pts) - 1)
for bp, p in zip(sp.bezier_points, pts):
    bp.co = p
    bp.handle_left_type = bp.handle_right_type = 'AUTO'
cab = bpy.data.objects.new("lidar_lookalike_cable", cu)
col.objects.link(cab)
cab.parent = root
cu.materials.append(M["BL_Cable"])
bpy.context.view_layer.objects.active = cab
for o in bpy.context.selected_objects:
    o.select_set(False)
cab.select_set(True)
bpy.ops.object.convert(target='MESH')
cab = bpy.data.objects["lidar_lookalike_cable"]

for o in (zed, lid, cab, bracket):
    o.data.shade_smooth()
    o.data.set_sharp_from_angle(angle=math.radians(35))

# ---------------------------------------------------------------- 3. decimate dense parts
RATIO = {
    "left_hull_guards": 0.30, "right_hull_guards": 0.30,
    "left_hull_mounts": 0.25, "right_hull_mounts": 0.25,
    "front_left_thruster": 0.22, "front_right_thruster": 0.22,
    "rear_left_thruster": 0.22, "rear_right_thruster": 0.22,
    "ee_box": 0.40, "water_pump": 0.50,
}
for n, r in RATIO.items():
    o = bpy.data.objects[n]
    md = o.modifiers.new("dec", 'DECIMATE')
    md.decimate_type = 'COLLAPSE'
    md.ratio = r
    md.use_collapse_triangulate = True
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier=md.name)
    o.data.shade_smooth()
    o.data.set_sharp_from_angle(angle=math.radians(30))

# ---------------------------------------------------------------- apply transforms + flatten materials
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
for o in meshes:
    o.data.transform(o.matrix_world)   # into the root frame (root is identity)
    o.parent = None
    o.matrix_world = Matrix()
    for i, m in enumerate(o.data.materials):
        if m.name not in MATS:
            raise SystemExit(f"unmapped material {m.name} on {o.name}")
RENAME = {"left_hull.003": "left_hull", "right_hull.005": "right_hull", "cross_bar.001": "cross_bar"}
for o in meshes:
    if o.name in RENAME:
        o.name = o.data.name = RENAME[o.name]
for o in [o for o in bpy.data.objects if o.type == 'EMPTY']:
    bpy.data.objects.remove(o)

# ---------------------------------------------------------------- 4. hull UVs: box projection, 8 tows x 7 mm per tile
TILE = 8 * 0.007
for n in ("left_hull", "right_hull"):
    o = bpy.data.objects[n]
    bm = bmesh.new()
    bm.from_mesh(o.data)
    uv = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        a = max(range(3), key=lambda i: abs(f.normal[i]))
        u_i, v_i = [(1, 2), (0, 2), (0, 1)][a]
        for lp in f.loops:
            c = lp.vert.co
            lp[uv].uv = (c[u_i] / TILE, c[v_i] / TILE)
    bm.to_mesh(o.data)
    bm.free()

# carbon albedo EXR (linear) -> sRGB PNG at 1024 (one tile = 56 mm, 8 tows)
src = os.path.join(os.path.dirname(SRC), "textures", "carbon_twill_albedo.exr")
img = bpy.data.images.load(src, check_existing=True)
img.scale(1024, 1024)
# the EXR averages 0.11 linear (mid grey); scale to a dark charcoal (~0.027 linear mean) keeping the weave contrast
import numpy as np
px = np.array(img.pixels[:], dtype=np.float32).reshape(-1, 4)
px[:, :3] *= 0.25
img.pixels[:] = px.ravel()
HULL_MEAN = float(px[:, :3].mean())
scn.view_settings.view_transform = 'Standard'
scn.view_settings.look = 'None'
scn.render.image_settings.file_format = 'PNG'
scn.render.image_settings.color_mode = 'RGB'
scn.render.image_settings.color_depth = '8'
img.save_render(os.path.join(OUT, TEX), scene=scn)

after = {o.name: tris(o) for o in meshes}
before = {RENAME.get(k, k): v for k, v in before.items()}

# ---------------------------------------------------------------- 5. export
for o in list(bpy.data.objects):
    o.select_set(o.type == 'MESH')
bpy.ops.wm.obj_export(filepath=OBJ, export_selected_objects=True, forward_axis='NEGATIVE_Z', up_axis='Y',
                      global_scale=1.0, apply_modifiers=True, export_uv=True, export_normals=True,
                      export_materials=True, export_triangulated_mesh=True, export_object_groups=False,
                      export_material_groups=False, path_mode='STRIP', export_pbr_extensions=False)


# MTL: rewrite from the table (exporter derives Ks/Ns differently); Kd in display (sRGB) space
def srgb(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


used = []
with open(OBJ) as f:
    for line in f:
        if line.startswith("usemtl "):
            nm = line.split(None, 1)[1].strip()
            if nm not in used:
                used.append(nm)
with open(MTL, "w") as f:
    f.write("# Blastoise visual materials (approximate; Kd sRGB). Hull: carbon twill tile = 56 mm (8 x 7 mm tows)\n")
    for nm in used:
        c, r, met, ks, ns = MATS[nm]
        kd = [srgb(x) for x in (c if nm != "BL_Hull_CarbonTwill" else (HULL_MEAN,) * 3)]
        if met > 0.5:   # metals: coloured specular, weaker diffuse
            ksv = [ks * x for x in kd]
            kd = [0.55 * x for x in kd]
        else:
            ksv = [ks] * 3
        f.write(f"\nnewmtl {nm}\nKa 0 0 0\nKd {kd[0]:.4f} {kd[1]:.4f} {kd[2]:.4f}\n"
                f"Ks {ksv[0]:.4f} {ksv[1]:.4f} {ksv[2]:.4f}\nNs {ns:.1f}\nd 1.0\nillum 2\n")
        if nm == "BL_Hull_CarbonTwill":   # Kd = texture mean so untextured viewers still show dark charcoal
            pass
        if nm == "BL_Hull_CarbonTwill":
            f.write(f"map_Kd {TEX}\n")

json.dump({"before": before, "after": after, "ratios": RATIO}, open(os.path.join(OUT, "tri_counts.json"), "w"), indent=1)
print("TRIS before", sum(before.values()), "after", sum(after.values()))
for n in sorted(set(before) | set(after)):
    print(f"  {n:26s} {before.get(n, '-'):>7} -> {after.get(n, '-'):>7}")
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "blastoise_visual_build.blend"))
