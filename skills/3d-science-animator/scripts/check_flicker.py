"""Screen every frame of a local 30 fps SDR cut. A scan alone never approves a video."""
import argparse
from collections import deque
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys


def digest(path):
    h = sha256()
    with path.open('rb') as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(part)
    return h.hexdigest()


def pulses(frames, cols, rows, width, height):
    """Find short excursions and repeated reversals. Do not suppress events at cuts."""
    window = deque(maxlen=7)
    levels = deque(maxlen=7)
    hits = []
    recent = deque()
    reversals = {}
    count = 0

    def flag(frame, cause, delta, cell=None, repetitions=0):
        x, y = (None, None) if cell is None else (cell % cols, cell // cols)
        event = dict(frame=frame, seconds=round((frame-1)/30, 4), cause=cause,
                     contrast=round(delta, 2))
        if cell is not None:
            event['xy'] = [round((x+.5)*width/cols), round((y+.5)*height/rows)]
        if repetitions:
            event['reversals_in_15_frames']=repetitions
        hits.append(event)

    for count, current in enumerate(frames, 1):
        if len(current) != cols*rows:
            raise ValueError("Partial decoded frame")
        window.append(current)
        levels.append(sum(current)/len(current))
        if max(current) < 7 or min(current) > 248:
            flag(count, 'black_or_white', 255)
        if count == 2 and abs(levels[1]-levels[0]) >= 12:
            flag(1, 'first_frame_step', abs(levels[1]-levels[0]))
        if count < 3:
            continue
        for length in range(1, min(6, len(levels)-1)):
            middle = list(levels)[-length-1:-1]
            left, right = levels[-length-2], levels[-1]
            change = max(min(middle)-max(left,right), min(left,right)-max(middle))
            if change >= 5:
                flag(count-length, 'global_pulse', change)
        # Spatial support prevents a single pixel, a thin moving edge or a
        # subtitle stroke from acting like a simultaneous flash over a patch.
        a,b,c = window[-3],window[-2],window[-1]
        def near_return(idx):
            # Moving contours often cross a tile once while the surrounding
            # region continues moving. Check whether the area returns as well.
            y,x=divmod(idx,cols)
            diffs=[abs(c[j*cols+k]-a[j*cols+k])
                   for j in range(max(0,y-2),min(rows,y+3))
                   for k in range(max(0,x-2),min(cols,x+3))]
            return sum(d<=10 for d in diffs) >= .59*len(diffs)
        transient, repeat = {}, {}
        while recent and recent[0][0] <= count-15:
            _,idx = recent.popleft()
            reversals[idx] -= 1
        repeated = []
        if count >= 5:
            p,q = window[-5],window[-4]
        for i in range(len(c)):
            d = c[i]-b[i]
            if -7 < d < 7:
                continue
            e = b[i]-a[i]
            if d*e >= 0:
                continue
            m = min(abs(d),abs(e))
            if m > 24:
                recent.append((count,i))
                reversals[i] = reversals.get(i,0)+1
                if reversals[i] >= 5:
                    repeated.append((reversals[i],m,i))
            if m >= 21 and abs(c[i]-a[i]) <= max(5,m//3):
                transient[i] = m if d > 0 else -m
            if count >= 5 and m >= 7:
                f,g = a[i]-q[i],q[i]-p[i]
                if f*e < 0 and g*f < 0 and min(abs(f),abs(g)) >= 7:
                    v = min(m,abs(f),abs(g))
                    repeat[i] = v if d > 0 else -v
        for table,reason in ((transient,'local_pulse'),(repeat,'local_alternation')):
            found = []
            for i,v in table.items():
                if i%cols == cols-1 or i+cols+1 >= len(c):
                    continue
                same = [v,table.get(i+1,0),table.get(i+cols,0),table.get(i+cols+1,0)]
                if (min(same)>0 or max(same)<0) and near_return(i):
                    found.append((min(map(abs,same)),i))
            if found:
                strongest,cell = max(found)
                flag(count-1,reason,strongest,cell)
        if repeated:
            n,delta,cell=max(repeated)
            flag(count-1,'repeated_reversal',delta,cell,n)
        if len(levels)>=5:
            values=list(levels)[-5:]
            ds=[y-x for x,y in zip(values, values[1:])]
            if min(map(abs,ds))>=2 and all(x*y<0 for x,y in zip(ds,ds[1:])):
                flag(count-1,'global_alternation',min(map(abs,ds)))
    if count >= 2 and abs(levels[-1]-levels[-2]) >= 12:
        flag(count,'last_frame_step',abs(levels[-1]-levels[-2]))
    groups = []
    for h in sorted(hits,key=lambda v:v['frame']):
        i = h['frame']
        if not groups or i > groups[-1]['last'] + 2 or i >= groups[-1]['first']+20:
            groups.append(dict(first=i,last=i,peaks={}))
        group=groups[-1]
        group['last']=i
        prior=group['peaks'].get(h['cause'])
        if prior is None or ((prior.get('reversals_in_15_frames',0),prior['contrast'])
                             < (h.get('reversals_in_15_frames',0),h['contrast'])):
            group['peaks'][h['cause']]=h
    for group in groups:
        group['id']=str(group['first'])+'-'+str(group['last'])
    return dict(frames=count,grid=[cols,rows],events=groups,
                note='1-based frames at 30 fps. xy in source pixels. Review each interval plus surrounding frames. '
                     'Motion, holds and cuts may trigger flags. Tile luminance cannot rule out fine texture or color flicker.')


def scan(source,width,height,count):
    step=max(1, max(width,height)/80)
    cols,rows=max(1,round(width/step)),max(1,round(height/step))
    cmd=['ffmpeg','-nostdin','-v','error','-xerror','-noautorotate','-i',str(source),
         '-map','0:V:0','-an','-vf',f'scale={cols}:{rows}:flags=area,format=gray',
         '-fps_mode','passthrough','-f','rawvideo','-']
    with subprocess.Popen(cmd,stdout=subprocess.PIPE) as proc:
        try:
            result=pulses(iter(lambda:proc.stdout.read(cols*rows),b''),cols,rows,width,height)
        finally:
            proc.stdout.close()
        if proc.wait() or result['frames']!=count or not count:
            raise ValueError('Incomplete scan or source frame count mismatch')
    return result


def pending(report):
    return {item['id']:dict(verdict='pending', observation='') for item in report['events']}


def verify(report,review):
    if not isinstance(review,dict) or set(review)!=set(pending(report)):
        raise ValueError('Missing or stale flicker review')
    for key,row in review.items():
        if (not isinstance(row,dict) or row.get('verdict')!='expected'
                or not isinstance(row.get('observation'),str) or not row['observation'].strip()):
            raise ValueError('Unresolved flash candidate at '+key+'; review or repair before proceeding.')


def require_observations(review):
    for key in ('normal', 'slow', 'zoom', 'detail'):
        if not isinstance(review.get(key), str) or not review[key].strip():
            raise ValueError('Missing visual observation for '+key)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('video',type=Path)
    ap.add_argument('directory',type=Path)
    ap.add_argument('--verify',action='store_true')
    a=ap.parse_args()
    src=a.video.resolve(strict=True)
    folder=a.directory
    report_path,review_path=folder/'scan.json',folder/'review.json'
    if a.verify:
        check=json.loads(report_path.read_text(encoding='utf8'))
        review=json.loads(review_path.read_text(encoding='utf8'))
        if (digest(src)!=check['video_sha256'] or digest(report_path)!=review['scan_sha256']
                or review.get('stable') is not True):
            raise ValueError('Video or report changed, or visual review pending')
        verify(check,review.get('events'))
        require_observations(review)
        print('Review record verified for',src.name)
        return
    if folder.exists():
        ap.error("Use a fresh directory for each encode")
    cut=json.loads(subprocess.check_output([sys.executable,str(Path(__file__).with_name("check_cut.py")),str(src)]))
    w,h=map(int,cut['size'].split('x'))
    before=digest(src)
    result=scan(src,w,h,cut['decoded_frames'])
    if digest(src)!=before:
        raise ValueError('Video changed during scan')
    result.update(video=src.name,video_sha256=before)
    folder.mkdir(parents=True)
    report_path.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8')
    review=dict(scan_sha256=digest(report_path),normal='',slow='',zoom='',detail='',events=pending(result),stable=False)
    review_path.write_text(json.dumps(review,indent=2,ensure_ascii=False),encoding='utf8')
    print(result['frames'],'frames,',len(result['events']),'intervals for review.',report_path)
    print('Review pending. Play the actual cut and inspect the risk areas before --verify.')


if __name__=='__main__':
    try:
        main()
    except (ValueError,KeyError,OSError,subprocess.CalledProcessError) as e:
        sys.exit(str(e))
