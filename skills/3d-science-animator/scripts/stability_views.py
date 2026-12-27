"""Prepare silent 0.25x review copies of a 30 fps CFR test. Play the original at 1x."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from check_flicker import scan


FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n"]
REVIEW_RATE = Fraction(15, 2)


def probe(path):
    fields = "width,height,codec_name,pix_fmt,avg_frame_rate,nb_read_frames,duration"
    data = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "V:0", "-count_frames",
        "-show_entries", "stream=" + fields, "-of", "json", str(path),
    ])
    streams = json.loads(data)["streams"]
    if not streams:
        raise ValueError(f"No video track in {path}")
    stream = streams[0]
    stream["frames"] = int(stream.pop("nb_read_frames"))
    return stream


def render(source, output, crop, info):
    # Input -r timestamps each decoded frame once. No temporal filtering or resampling.
    graph = (f"[0:V:0]split[full][detail];[detail]crop={crop},"
             "scale=2*iw:2*ih:flags=neighbor[close]")
    command = FFMPEG + ["-r", str(REVIEW_RATE), "-i", str(source), "-filter_complex", graph]
    for label, name in (("[full]", "slow.mp4"), ("[close]", "zoom.mp4")):
        # The + prefix rejects implicit pixel format conversion.
        command += ["-map", label, "-an", "-fps_mode", "passthrough",
                    "-c:v", "libx264", "-preset", "veryfast", "-qp", "0",
                    "-pix_fmt", "+" + info["pix_fmt"], str(output / name)]
    subprocess.run(command, check=True)


def measure(source, crop=None):
    # Only the measurements use 8-bit limited-range samples.
    filters = f"crop={crop}," if crop else ""
    filters += "scale=iw:ih:out_range=tv,format=yuv420p,signalstats,metadata=mode=print:file=-"
    data = subprocess.check_output(FFMPEG + [
        "-i", str(source), "-map", "0:V:0", "-an", "-vf", filters, "-f", "null", "-"
    ], text=True)
    frames = []
    for line in data.splitlines():
        if line.startswith("frame:"):
            frames.append({})
        elif line.startswith("lavfi.signalstats."):
            key, value = line.split("=", 1)
            frames[-1][key.split(".")[-1]] = float(value)
    return frames


def diagnostics(source, crop, count):
    full = measure(source)
    detail = measure(source, crop)
    if len(full) != count or len(detail) != count:
        raise ValueError("Diagnostic frame count mismatch")
    # YDIF is the mean absolute luma difference from the preceding frame.
    change = [frame["YDIF"] for frame in detail[1:]]
    center = median(change)
    deviation = median(abs(value - center) for value in change)
    limit = max(3.0, min(16.0, center + 6 * deviation))
    events = []
    for i, frame in enumerate(full):
        reasons = []
        if frame["YMAX"] <= 21:
            reasons.append("near_black")
        if i:
            if all(frame[key] == 0 for key in ("YDIF", "UDIF", "VDIF")):
                reasons.append("possible_duplicate")
            if abs(frame["YAVG"] - full[i - 1]["YAVG"]) >= 6:
                reasons.append("brightness_jump")
            if detail[i]["YDIF"] >= limit:
                reasons.append("crop_change")
        if reasons:
            events.append(dict(frame_index=i, input_s=round(i / 30, 6),
                               review_s=round(i / float(REVIEW_RATE), 6), reasons=reasons,
                               mean_luma=frame["YAVG"], crop_mean_abs_delta=detail[i]["YDIF"]))
    return dict(note="Advisory only. Zero-based frames. Motion, cuts and holds may trigger "
                     "flags. Missing flags do not establish stability. Review all three views.",
                units="8-bit limited range", crop_change_threshold=round(limit, 4), events=events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path, help="New directory for slow.mp4, zoom.mp4 and report.json")
    parser.add_argument("--crop", required=True, metavar="W:H:X:Y",
                        help="Even dimensions and offsets in source pixels from the top left")
    parser.add_argument("--skip-diagnostics", action="store_true")
    args = parser.parse_args()
    source = args.input.resolve()
    output = args.output.absolute()
    if not source.is_file():
        parser.error("Input must be a local file")
    if output.exists() or output.is_symlink():
        parser.error("Output already exists. Choose a new directory")
    try:
        w, h, x, y = map(int, args.crop.split(":"))
    except ValueError:
        parser.error("Expected four integers W:H:X:Y")
    # Do not retime a VFR input into an apparently stable slow-motion copy.
    subprocess.run([sys.executable,str(Path(__file__).with_name("check_cut.py")),
                    str(source),"--stability-test"],stdout=subprocess.DEVNULL,check=True)
    info = probe(source)
    if Fraction(info["avg_frame_rate"]) != 30 or info["frames"] < 90:
        parser.error("Expected a 30 fps CFR input of at least 90 frames")
    if (any(v % 2 for v in (w, h, x, y)) or min(w, h) <= 0 or min(x, y) < 0
            or x + w > info["width"] or y + h > info["height"]):
        parser.error("Crop must be positive in size, even, and within the source frame")
    crop = f"{w}:{h}:{x}:{y}"
    output.mkdir(parents=True)
    render(source, output, crop, info)
    report = dict(original_1x=str(source), input=info, crop_whxy=crop, views={})
    for name, size in (("slow.mp4", (info["width"], info["height"])), ("zoom.mp4", (2*w, 2*h))):
        view = probe(output / name)
        if (view["frames"] != info["frames"] or Fraction(view["avg_frame_rate"]) != REVIEW_RATE
                or (view["width"], view["height"]) != size or view["pix_fmt"] != info["pix_fmt"]):
            raise ValueError(f"{name} has unexpected frame count, rate, size or pixel format")
        report["views"][name] = view
    if not args.skip_diagnostics:
        report["diagnostics"] = diagnostics(source, crop, info["frames"])
        report["flicker"] = scan(source, info["width"], info["height"], info["frames"])
    with (output / "report.json").open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(output / "report.json")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ZeroDivisionError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
