import bpy, os
src='/tmp/crane-art/boat/blastoise_visual_build.blend'
bpy.ops.wm.open_mainfile(filepath=src)
for name in ('blastoise_head','left_hull_cannon','right_hull_cannon','water_pump','ball_dropper','cables','lidar_lookalike_cable'):
    o=bpy.data.objects.get(name)
    if o: bpy.data.objects.remove(o, do_unlink=True); print('removed',name)
    else: print('MISSING',name)
bpy.ops.object.select_all(action='DESELECT')
for o in bpy.data.objects:
    if o.type=='MESH': o.select_set(True)
out='/tmp/crane-art/boat2/blastoise_visual.obj'
bpy.ops.wm.obj_export(filepath=out, export_selected_objects=True, forward_axis='NEGATIVE_Z', up_axis='Y',
                      export_materials=True, export_uv=True, export_normals=True, export_triangulated_mesh=True,
                      apply_modifiers=True)
print('done')
