"""Blender background helper: inspect a saved scene, render a test, or resume after review.
Use a project copy with baked simulations and one active camera setup. No scene is saved.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_profile import add_profile, apply_profile, render_span, require_sampling, test_range
from check_flicker import verify, require_observations


def ensure(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def digest(path):
    h = sha256()
    with path.open("rb") as src:
        for data in iter(lambda: src.read(1048576), b""):
            h.update(data)
    return h.hexdigest()


def put(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def selection(test, batch, span):
    """Select only approved delivery frames, excluding any extra review handles."""
    lo,hi=span
    by_frame={r["frame"]: r for r in test+batch}
    ensure(len(by_frame)==len(test)+len(batch), "Duplicate rendered frame")
    ensure(all(i in by_frame for i in range(lo,hi+1)), "Incomplete replacement span")
    return [by_frame[i] for i in range(lo,hi+1)]


def settings(scene, portrait):
    r, c = scene.render, scene.cycles
    w = r.resolution_x * r.resolution_percentage // 100
    h = r.resolution_y * r.resolution_percentage // 100
    errors = []
    if r.engine != "CYCLES":
        errors.append("Use Cycles")
    if portrait and h <= w:
        errors.append("Expected portrait")
    if h > w and (w < 1080 or h < 1920):
        errors.append("Expected at least 1080x1920 at effective resolution")
    if abs(r.fps / r.fps_base - 30) > 1e-6 or scene.frame_step != 1:
        errors.append("Retiming required: true 30 fps, frame step 1")
    if r.use_border or r.use_simplify or r.frame_map_old != r.frame_map_new:
        errors.append("Resolve render border, simplify or time remapping on the production copy")
    if not scene.camera:
        errors.append("A 3D camera is required")
    if r.use_sequencer and scene.sequence_editor and len(getattr(scene.sequence_editor, "strips", getattr(scene.sequence_editor,"sequences",()))):
        errors.append("Use a camera scene, not a sequence edit")
    if r.image_settings.file_format not in ("PNG", "OPEN_EXR", "OPEN_EXR_MULTILAYER") or r.use_multiview:
        errors.append("Use a single-view PNG or EXR sequence")
    spec = dict(engine=r.engine, size=[w,h], fps=r.fps / r.fps_base, frame_step=scene.frame_step,
                device=c.device, file_format=r.image_settings.file_format,
                depth=r.image_settings.color_depth, denoise=c.use_denoising,
                denoiser=getattr(c, "denoiser", None), prefilter=getattr(c, "denoising_prefilter", None),
                seed=getattr(c, "seed", None), animated_seed=getattr(c, "use_animated_seed", None),
                pixel_filter=getattr(c, "pixel_filter_type", None), filter_width=getattr(c, "filter_width", None),
                shutter=getattr(r, "motion_blur_shutter", None), **require_sampling(scene),
                blur=r.use_motion_blur, transform=scene.view_settings.view_transform,
                first=scene.frame_start, last=scene.frame_end)
    if errors:
        raise ValueError(json.dumps(dict(settings=spec, errors=errors), ensure_ascii=False))
    return spec


def released(run, config):
    record = read(run/"test.json")
    review = read(run/"review.json")
    expected_id=sha256(json.dumps({"config":record["config"],"frames":record["frames"]},sort_keys=True).encode()).hexdigest()
    ensure(expected_id==record["test_id"], "Test manifest has changed")
    ensure((run/"evidence.json").is_file(),"Run prepare_review.py and inspect all three views first")
    evidence=read(run/"evidence.json")
    ensure(evidence["test_id"]==record["test_id"],"Wrong test ID")
    ensure(review.get("evidence_sha256")==digest(run/"evidence.json"),
           "Playback files or detail region changed. Repeat the review.")
    for key in ("test.json","test.mp4","check.json","views/slow.mp4","views/zoom.mp4","views/report.json"):
        ensure(evidence["digests"][key]==digest(run/key),"Changed review material: "+key)
    ensure(record["config"] == config, "Scene or render settings changed. Repeat the test.")
    ensure(review.get("test_id") == record["test_id"] and review.get("stable") is True,
           "Test not approved. Inspect normal, slow and zoom playback before batch.")
    require_observations(review)
    test = record["frames"]
    ensure(len(test)>=90 and [row["frame"] for row in test]==list(range(test[0]["frame"],test[0]["frame"]+len(test))),
           "Missing or nonconsecutive source frames")
    ensure(config["settings"]["first"]<=test[0]["frame"]<=test[-1]["frame"]<=config["settings"]["last"],
           "Out of range test")
    for row in test:
        ensure(row["name"]==f"{row['frame']:06d}.png","Unexpected source filename")
        ensure(digest(run/"frames"/row["name"]) == row["sha256"], "Retest changed frames")
    meta = read(run/"check.json")
    ensure(meta.get("errors")==[] and meta.get("decoded_frames")==len(test)
           and meta.get("average_fps")==30 and (meta.get("verified_video_s") or 0)>=3,
           "Missing or invalid CFR test")
    ensure(meta.get("size")=="x".join(map(str,config["settings"]["size"])), "Check the native test size")
    report = read(run/"views"/"report.json")
    screen = report.get("flicker")
    ensure(screen and screen.get("frames")==len(test),
           "Missing full-frame flicker scan. Prepare review views again from verified frames.")
    verify(screen,review.get("events"))
    ensure(Path(report["original_1x"]).resolve()==(run/"test.mp4").resolve()==Path(meta["file"]).resolve(),
           "Review evidence is for a different test")
    for path in (run/"test.mp4",run/"views"/"slow.mp4",run/"views"/"zoom.mp4"):
        ensure(path.is_file() and path.stat().st_size, "Missing playback file: "+path.name)
    return {row["frame"] for row in test}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage", choices=("inspect","test","batch"), default="inspect")
    p.add_argument("--run", type=Path)
    p.add_argument("--portrait", action="store_true")
    p.add_argument("--start", type=int)
    p.add_argument("--count", type=int, default=90)
    p.add_argument("--span", type=int, nargs=2, metavar=("FIRST", "LAST"),
                   help="Inclusive production frames to replace. Repeat this option for test and batch.")
    add_profile(p)
    p.add_argument("--compute", choices=("METAL","CUDA","OPTIX","HIP","ONEAPI"))
    a=p.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
    ensure(bpy.app.background and bpy.data.filepath, "Use a saved project copy in background mode")
    scene=bpy.context.scene
    apply_profile(scene,a.quality)
    spec=settings(scene,a.portrait)
    first,last=spec["first"],spec["last"]
    lo,hi=render_span(first,last,a.span)
    if a.compute:
        pref=bpy.context.preferences.addons["cycles"].preferences
        pref.compute_device_type=a.compute
        devices=pref.get_devices_for_type(a.compute)
        ensure(any(d.type==a.compute for d in devices) and scene.cycles.device=="GPU", "Check GPU configuration")
        for d in devices:
            d.use=(d.type==a.compute)
    config=dict(blend_sha256=digest(Path(bpy.data.filepath)), scene=scene.name, settings=spec,
                backend=a.compute, blender=bpy.app.version_string)
    if a.span is not None:
        config["span"]=[lo,hi]
    print(json.dumps(config,ensure_ascii=False),flush=True)
    if a.stage=="inspect":
        return
    if a.run is None:
        p.error("--run is required for rendering")
    trees=list(bpy.data.node_groups)+[getattr(scene,"node_tree",None)]
    ensure(not any(n.type=="OUTPUT_FILE" for t in trees if t for n in t.nodes),
           "Isolate compositor File Output nodes on a copy first")
    ensure(spec["file_format"]=="PNG", "For EXR use the same checks in your original color-managed pipeline.")
    ensure(spec["depth"]=="8" and not scene.render.film_transparent,
           "Use the original high-depth or alpha-compositing pipeline and review its processed frames.")
    run=a.run.resolve()
    if a.stage=="test":
        ids=test_range(first,last,a.span,a.start,a.count)
        run.mkdir(parents=True,exist_ok=False)
        (run/"frames").mkdir()
    else:
        done=released(run,config)
        ids=[i for i in range(lo,hi+1) if i not in done]
        ensure(not (run/"batch.json").exists(),"Batch already complete")
        ensure(not (run/"selection.json").exists(),"Replacement manifest already exists")
    ext=".png"
    rows=[]
    for frame in ids:
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        ensure(settings(scene,a.portrait)==spec, "Changing quality settings at frame "+str(frame))
        dest=run/"frames"/f"{frame:06d}{ext}"
        ensure(not dest.exists(),"Refusing to overwrite "+str(dest))
        scene.render.filepath=str(dest)
        start=time.monotonic()
        status=bpy.ops.render.render(write_still=True)
        elapsed=time.monotonic()-start
        ensure(settings(scene,a.portrait)==spec, "Settings changed during render at frame "+str(frame))
        ensure("FINISHED" in status and dest.is_file() and dest.stat().st_size, "Frame failed: "+str(frame))
        rows.append(dict(frame=frame,name=dest.name,sha256=digest(dest),seconds=round(elapsed,4)))
        print("frame",frame,"seconds",round(elapsed,3),flush=True)
    ensure(digest(Path(bpy.data.filepath))==config["blend_sha256"],"Project changed on disk during render")
    data=dict(config=config,frames=rows)
    if a.stage=="test":
        data["test_id"]=sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    elif a.span is not None:
        selected=selection(read(run/"test.json")["frames"],rows,a.span)
        put(run/"selection.json",dict(config=config,frames=selected))
    put(run/(a.stage+".json"),data)


if __name__=="__main__":
    main()
