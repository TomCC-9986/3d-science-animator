"""Check local video decoding, resolution and 30 fps CFR with FFmpeg and FFprobe.
This cannot verify original render resolution, sampling, unique source frames or visual stability.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
from fractions import Fraction

FPS=30


def number(s):
    try:
        v=float(s)
        return v if math.isfinite(v) else None
    except (TypeError,ValueError):
        return None


def check_frames(file,vid,errors):
    frames=json.loads(subprocess.check_output([
        'ffprobe','-v','error','-select_streams',str(vid['index']),
        '-show_entries','frame=pts,duration,pkt_duration,width,height','-of','json',file
    ])).get('frames',[])
    count=len(frames)
    if not count or any('pts' not in f for f in frames):
        errors.append('Missing decoded frames or presentation timestamps')
        return count,None
    if any((f['width'],f['height'])!=(vid['width'],vid['height']) for f in frames):
        errors.append('Decoded resolution changes or differs from stream dimensions')
    tick=Fraction(vid['time_base'])
    step=1/(FPS*tick)
    first=previous=frames[0]['pts']
    for i,frame in enumerate(frames):
        pts=frame['pts']
        span=frame.get('duration',frame.get('pkt_duration'))
        # Allow only timestamp quantization, e.g. alternating 33/34 ms in Matroska.
        if ((i and (pts<=previous or abs(pts-previous-step)>=1))
                or abs(pts-first-i*step)>=1 or (span is not None and abs(span-step)>=1)):
            errors.append(f'Nonuniform 30 fps timing at decoded frame {i+1}')
            return count,None
        previous=pts
    lengths=[]
    if span is not None:
        lengths.append((previous-first+span)*tick)
    if 'duration_ts' in vid:
        lengths.append(vid['duration_ts']*tick)
    return count,min(lengths,default=None)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--duration",type=float,help="Expected seconds, requiring exactly seconds × 30 decoded frames")
    p.add_argument("--fps",type=float,default=FPS,choices=[FPS],help="Required constant frame rate (default 30)")
    p.add_argument("--size",help="Example: 1920x1080")
    p.add_argument("--portrait",action="store_true",help="Require a vertical video. All vertical videos must be at least 1080x1920.")
    p.add_argument("--stability-test",action="store_true",help="Require at least 3 seconds and 90 consecutive decoded frames. Visual review is still required.")
    p.add_argument("--audio",choices=['required','optional','silent'],default='optional')
    p.add_argument("--tolerance",type=float,help="Metadata duration tolerance only (default 0.12 or two frames)")
    a=p.parse_args()
    if not a.file.is_file():
        p.error("Input must be an existing local video.")
    if not all(shutil.which(x) for x in ['ffprobe','ffmpeg']):
        p.error("FFprobe and FFmpeg must both be available.")
    if any(x is not None and (not math.isfinite(x) or x<=0) for x in (a.duration,a.fps)):
        p.error("Duration and fps must be positive.")
    if a.tolerance is not None and (not math.isfinite(a.tolerance) or a.tolerance<0):
        p.error("Tolerance must be nonnegative.")
    if a.duration is not None:
        expected=Fraction(str(a.duration))*FPS
        if expected.denominator!=1:
            p.error("Duration must correspond to a whole number of frames at 30 fps.")
    file=str(a.file.resolve())
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format',
                                             '-of','json',file]))
    vid=next((st for st in info['streams'] if st['codec_type']=='video' and
              not st.get('disposition',{}).get('attached_pic')),None)
    if not vid:
        p.error("No video track.")
    audio=[st for st in info['streams'] if st['codec_type']=='audio']
    try:
        fps=Fraction(vid.get('avg_frame_rate','0/1'))
    except (ZeroDivisionError,ValueError):
        fps=0
    tol=a.tolerance if a.tolerance is not None else max(.12,2/fps if fps>0 else 0)
    size=f"{vid['width']}x{vid['height']}"
    container=number(info.get('format',{}).get('duration'))
    duration=number(vid.get('duration'))
    length=duration if duration is not None else container
    errors=[];notes=[]
    if a.audio=='required' and not audio:
        errors.append('Missing audio stream')
    if a.audio=='silent' and audio:
        errors.append('Audio stream present in requested trackless file')
    if a.size and size!=a.size.lower():
        errors.append('Wrong resolution')
    portrait=vid['height']>vid['width']
    if portrait and (vid['width']<1080 or vid['height']<1920):
        errors.append('Portrait resolution must be at least 1080x1920')
    rotations=[vid.get('tags',{}).get('rotate',0)]+[d.get('rotation',0) for d in vid.get('side_data_list',[])]
    if a.portrait and (not portrait or any(float(r)%180 for r in rotations)):
        errors.append('Expected native portrait orientation')
    if fps!=FPS:
        errors.append('Expected exactly 30 fps average')
    count,verified=check_frames(file,vid,errors)
    if a.stability_test and (count<90 or verified is None or verified<3):
        errors.append('Stability test requires at least 90 consecutive frames and 3 verified video seconds')
    if a.duration is not None:
        if count!=expected:
            errors.append(f'Expected exactly {expected} decoded frames')
        if length is None or abs(length-a.duration)>tol:
            errors.append('Unexpected video duration')
        if container is not None and abs(container-a.duration)>tol:
            errors.append('Unexpected container duration')
    if audio:
        at=number(audio[0].get('duration'))
        if duration is not None and at is not None and abs(duration-at)>tol:
            notes.append('Different audio/video durations. Inspect first and last cue.')
    res=subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',file,
                        '-map',f"0:{vid['index']}",'-map','0:a?','-f','null','-'])
    if res.returncode:
        errors.append('Decode failed')
    print(json.dumps(dict(file=file,size=size,average_fps=float(fps),video_s=duration,container_s=container,
                          decoded_frames=count,verified_video_s=float(verified) if verified is not None else None,
                          audio_tracks=len(audio),warnings=notes,errors=errors),ensure_ascii=False,indent=2))
    return 1 if errors else 0


if __name__=='__main__':
    try:
        sys.exit(main())
    except (subprocess.CalledProcessError,OSError,ValueError) as exc:
        sys.exit(str(exc))
