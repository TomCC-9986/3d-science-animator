"""Make a 30 fps test from a cycles_guard PNG sequence and prepare three review views."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from check_flicker import pending
from render_profile import check_sampling


def digest(path):
    h=sha256()
    with path.open("rb") as f:
        for data in iter(lambda:f.read(1048576),b""):
            h.update(data)
    return h.hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("--crop",required=True,help="W:H:X:Y, even pixel values")
    a=parser.parse_args()
    run=a.run.resolve()
    here=Path(__file__).resolve().parent
    test=json.loads((run/"test.json").read_text(encoding="utf-8"))
    settings=test["config"]["settings"]
    check_sampling(settings)
    frames=test["frames"]
    if len(frames)<90 or settings["fps"]!=30 or settings["file_format"]!="PNG":
        parser.error("Use a 90+ frame native 30 fps PNG test. EXR needs the actual color-managed pipeline.")
    if settings["depth"]!="8":
        parser.error("Review high-depth masters using the original pipeline.")
    w,h=settings["size"]
    cw,ch,x,y=map(int,a.crop.split(":"))
    if min(cw,ch)<2 or min(x,y)<0 or x+cw>w or y+ch>h or any(i%2 for i in (cw,ch,x,y)):
        parser.error("Invalid detail region")
    first=frames[0]["frame"]
    for index,row in enumerate(frames,first):
        name=f"{index:06d}.png"
        if (row["frame"]!=index or row["name"]!=name or
                digest(run/"frames"/name)!=row["sha256"]):
            parser.error("Missing or modified source: "+name)
    video=run/"test.mp4"
    if any((run/f).exists() for f in ("test.mp4","check.json","views","evidence.json","review.json")):
        parser.error("Refusing to overwrite review data. Move the previous review files first.")
    subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-n","-framerate","30",
                    "-start_number",str(first),"-start_number_range","1","-i",str(run/"frames"/"%06d.png"),
                    "-frames:v",str(len(frames)),"-an","-c:v","libx264","-preset","veryfast",
                    "-vf","scale=iw:ih:out_color_matrix=bt709","-colorspace","bt709",
                    "-pix_fmt","yuv444p","-qp","0",str(video)],check=True)
    check=[sys.executable,str(here/"check_cut.py"),str(video),"--stability-test","--size",f"{w}x{h}"]
    if h>w:
        check.append("--portrait")
    data=subprocess.check_output(check)
    if json.loads(data)["decoded_frames"]!=len(frames):
        parser.error("Test encoding changed frame count")
    (run/"check.json").write_bytes(data)
    subprocess.run([sys.executable,str(here/"stability_views.py"),str(video),str(run/"views"),"--crop",a.crop],check=True)
    artifacts=("test.json","test.mp4","check.json","views/slow.mp4","views/zoom.mp4","views/report.json")
    evidence={"test_id":test["test_id"],"digests":{n:digest(run/n) for n in artifacts}}
    with (run/"evidence.json").open("x",encoding="utf-8") as f:
        json.dump(evidence,f,indent=2)
    report=json.loads((run/"views/report.json").read_text(encoding="utf-8"))
    review=dict(test_id=test["test_id"],evidence_sha256=digest(run/"evidence.json"),
                normal="",slow="",zoom="",detail="",events=pending(report["flicker"]),stable=False)
    with (run/"review.json").open("x",encoding="utf-8") as f:
        json.dump(review,f,indent=2)
    print("Review test.mp4, views/slow.mp4 and views/zoom.mp4. Record tracked detail even with zero alerts.")


if __name__=="__main__":
    main()
