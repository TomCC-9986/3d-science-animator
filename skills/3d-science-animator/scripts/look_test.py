"""Run with Blender in a separate background process. Never save the input file."""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_profile import add_profile, apply_profile, require_sampling


def arguments():
    parser = argparse.ArgumentParser(description="Render one-variable look comparisons in a fresh folder.")
    parser.add_argument("--out", required=True)
    parser.add_argument("--frame", type=int)
    parser.add_argument("--percent", type=int)
    parser.add_argument("--samples", type=int)
    add_profile(parser)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--lamp", help="Unparented, unconstrained area-light object")
    choice.add_argument("--material", help="Material with a single Principled shader and unlinked Roughness")
    choice.add_argument("--bevel", nargs="+", help="Mesh object names with one Bevel modifier each")
    parser.add_argument("--target", nargs=3, type=float, metavar=("X", "Y", "Z"))
    parser.add_argument("--degrees", nargs="+", type=float)
    parser.add_argument("--roughness", nargs="+", type=float)
    opt = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
    if (opt.percent is not None and opt.percent < 100) or (opt.samples is not None and opt.samples < 1):
        parser.error("Use at least 100 percent and a positive sample count.")
    if opt.lamp and not opt.target:
        parser.error("Supply --target X Y Z in Blender scene coordinates.")
    if (opt.target or opt.degrees) and not opt.lamp:
        parser.error("--target/--degrees require --lamp.")
    if opt.roughness and not opt.material:
        parser.error("--roughness requires --material.")
    return opt


def variations(scene, opt):
    if opt.lamp:
        light = scene.objects[opt.lamp]
        if light.type != 'LIGHT' or light.data.type != 'AREA' or light.parent or light.constraints or light.animation_data:
            raise ValueError("Use an unrigged, unanimated area light, or adjust its existing controller manually.")
        center = Vector(opt.target)
        offset = light.location.copy() - center
        if not all(math.isfinite(v) for v in center) or math.hypot(offset.x, offset.y) < 1e-7:
            raise ValueError("Choose a finite target away from the light's vertical axis.")
        light.rotation_mode = 'QUATERNION'
        for deg in opt.degrees or [-55, 0, 55]:
            if not math.isfinite(deg):
                raise ValueError("Invalid light angle")
            light.location = center + Matrix.Rotation(math.radians(deg), 3, 'Z') @ offset
            light.rotation_quaternion = (center-light.location).to_track_quat('-Z','Y')
            yield {"lamp": light.name, "azimuth_offset_deg": deg, "xyz": list(light.location),
                   "target": list(center), "distance": (light.location-center).length}
    elif opt.material:
        mat = bpy.data.materials[opt.material]
        if not mat.node_tree or not any(slot.material==mat for ob in scene.objects for slot in ob.material_slots):
            raise ValueError("Choose a material used by the active scene.")
        nodes = [n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED']
        if len(nodes)!=1 or nodes[0].inputs['Roughness'].is_linked or mat.node_tree.animation_data:
            raise ValueError("Roughness is linked, animated or ambiguous. Use the material's controller.")
        socket = nodes[0].inputs['Roughness']
        for ratio in opt.roughness or [.2,.45,.8]:
            if not 0 <= ratio <= 1:
                raise ValueError("Roughness must be in [0,1].")
            socket.default_value = ratio
            yield {"material": mat.name, "roughness": ratio}
    else:
        modifiers = []
        for name in opt.bevel:
            items=[m for m in scene.objects[name].modifiers if m.type=='BEVEL']
            if len(items)!=1:
                raise ValueError("Expected one existing bevel on "+name)
            modifiers.append(items[0])
        for enabled in (False, True):
            for m in modifiers:
                m.show_render=enabled
            yield {"objects":opt.bevel,"bevel":enabled,"widths_scene_units":[m.width for m in modifiers]}


def main():
    if not bpy.app.background:
        raise RuntimeError("Use a separate background process on a project copy.")
    opt=arguments()
    scene=bpy.context.scene
    if opt.frame is not None:
        scene.frame_set(opt.frame)
    if scene.camera is None:
        raise ValueError("Active scene needs a camera.")
    # An empty Video Sequencer can exist even in a newly saved 3D scene.
    # Compare camera renders and leave the edit unchanged on disk.
    scene.render.use_sequencer=False
    # Do not let a compositor output node write any file from the source.
    for group in bpy.data.node_groups:
        if any(n.type=='OUTPUT_FILE' for n in group.nodes):
            raise ValueError("Disable File Output nodes on a copy before comparing.")
    if getattr(scene,'node_tree',None) and any(n.type=='OUTPUT_FILE' for n in scene.node_tree.nodes):
        raise ValueError("Disable File Output nodes on a copy before comparing.")
    dst=Path(opt.out).expanduser().resolve()
    if dst.exists():
        raise FileExistsError("Use a new directory: "+str(dst))
    r=scene.render
    if r.engine!="CYCLES" or r.use_simplify or r.use_border:
        raise ValueError("Use a full Cycles render without simplification or border.")
    c=scene.cycles
    opt.quality=apply_profile(scene,opt.quality)
    pct=max(100,r.resolution_percentage)
    count=c.samples
    if opt.percent is not None and opt.percent<pct:
        raise ValueError("Keep the project resolution for a comparison.")
    if opt.quality=="scene" and opt.samples is not None and opt.samples!=count:
        raise ValueError("Use --quality scene without a sample override.")
    if opt.samples is not None and opt.samples<count:
        raise ValueError(f"Keep at least {count} samples for this comparison. Use preview.py for drafts.")
    r.resolution_percentage=opt.percent or pct
    c.samples=opt.samples or count
    sampling=require_sampling(scene)
    if r.resolution_percentage!=(opt.percent or pct) or c.samples!=(opt.samples or count):
        raise ValueError("Quality setting outside Blender range.")
    w=r.resolution_x*r.resolution_percentage//100
    h=r.resolution_y*r.resolution_percentage//100
    if h>w and (w<1080 or h<1920):
        raise ValueError("Set at least 1080x1920 for portrait on the project copy.")
    scene.render.image_settings.file_format='PNG'
    scene.render.use_file_extension=True
    scene.render.use_multiview=False
    rows=[]
    for i,row in enumerate(variations(scene,opt),1):
        if i==1:
            dst.mkdir(parents=True,exist_ok=False)
        path=dst/f"{i:02}.png"
        scene.render.filepath=str(path)
        bpy.context.view_layer.update()
        if require_sampling(scene)!=sampling:
            raise ValueError("Sampling changed before comparison render.")
        result=bpy.ops.render.render(write_still=True)
        if require_sampling(scene)!=sampling:
            raise ValueError("Sampling changed during comparison render.")
        if 'FINISHED' not in result or not path.is_file():
            raise RuntimeError(f"Render failed: {path}")
        rows.append({"image":path.name, **row})
    data={"scene":scene.name,"frame":scene.frame_current,"camera":scene.camera.name,"options":rows,
          "size":[w,h],"samples":c.samples,"percent":r.resolution_percentage,"engine":r.engine,
          "quality":opt.quality,"adaptive":c.use_adaptive_sampling,"min_samples":c.adaptive_min_samples,
          "threshold":c.adaptive_threshold,"layer_samples":{l.name:l.samples for l in scene.view_layers if l.use}}
    (dst/'comparison.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding="utf-8")
    print("Saved",len(rows),"comparisons in",dst)


if __name__=="__main__":
    main()
