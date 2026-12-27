"""Track a thin line through one uncut SDR shot. Frames are 1-based, xy are
zero-based source pixels. Compare aligned videos of the same dimensions.
"""
import argparse
import json
from pathlib import Path
from fractions import Fraction
from statistics import mean, quantiles
import subprocess


def video_info(path):
    data = subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'V:0', '-show_entries',
        'stream=width,height,color_transfer,avg_frame_rate,nb_frames', '-of', 'json', str(path.resolve(strict=True))])
    streams = json.loads(data)['streams']
    if not streams or streams[0].get('color_transfer') in ('smpte2084', 'arib-std-b67'):
        raise ValueError('Expected an SDR video stream')
    stream = streams[0]
    rate = stream.get('avg_frame_rate', '0/1')
    if rate in ('0/0', 'N/A') or Fraction(rate) != 30:
        raise ValueError('Expected original 30 fps video, not slow playback')
    return (stream['width'], stream['height']), stream.get('nb_frames')


def jump_p95(values):
    jumps = [abs(b - (a+c)/2) for a, b, c in zip(values, values[1:], values[2:])]
    return quantiles(jumps, n=100, method='inclusive')[94] if len(jumps) > 1 else jumps[0]


def scan(path, args, size):
    # Work in (search direction, line direction) coordinates.
    def orient(x, y):
        return (x, y) if args.axis == 'x' else (y, x)

    u0, v0 = orient(*args.from_xy)
    u1, v1 = orient(*args.to_xy)
    pad = args.radius + 4  # Include background strips on both sides.
    left, top = min(u0, u1) - pad, min(v0, v1) - args.length//2
    x, y = orient(left, top)
    w, h = orient(abs(u1-u0) + 2*pad + 1, abs(v1-v0) + args.length)
    if min(x, y) < 0 or x+w > size[0] or y+h > size[1]:
        raise ValueError('Search or background strips extend outside the frame')
    # Convert before cropping so odd crop dimensions cannot change luma conversion.
    vf = (f'trim=start_frame={args.start-1}:end_frame={args.end},'
          f'format=gray,crop={w}:{h}:{x}:{y}:exact=1')
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-noautorotate', '-i',
           str(path.resolve()), '-map', '0:V:0', '-an', '-vf', vf, '-fps_mode',
           'passthrough', '-f', 'rawvideo', '-']
    centers, contrast, positions, sides = [], [], [], []
    sign = 1 if args.polarity == 'dark' else -1
    du, dv = orient(1, w)
    span = args.end - args.start
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        for i in range(span+1):
            pixels = proc.stdout.read(w*h)
            if len(pixels) != w*h:
                raise ValueError(f'Incomplete decode at frame {args.start+i}')
            u = u0 + (i*(u1-u0) + span//2)//span
            v = v0 + (i*(v1-v0) + span//2)//span
            base = (u-left)*du + (v-top-args.length//2)*dv

            def line(offset):
                pos = base + offset*du
                return sum(pixels[pos:pos+args.length*dv:dv]) / args.length

            k = min(range(-args.radius, args.radius+1),
                    key=lambda d: (sign*line(d), abs(d)))
            positions.append(orient(u+k, v))
            centers.append(line(k))
            sides.append([(line(k+3*d) + line(k+4*d))/2 for d in (-1, 1)])
            contrast.append(sign*(mean(sides[-1])-centers[-1]))
        if proc.wait():
            raise ValueError('Decoding failed')

    return dict(xy=positions, center=centers, delta=[b-a for a,b in zip(centers, centers[1:])],
                center_range=max(centers)-min(centers), center_jump_p95=jump_p95(centers),
                sides=sides, contrast=contrast, mean_contrast=mean(contrast),
                contrast_jump_p95=jump_p95(contrast))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('video', type=Path)
    ap.add_argument('--compare', type=Path)
    for name in ('start', 'end'):
        ap.add_argument('--'+name, type=int, required=True, help='inclusive frame')
    for name in ('from-xy', 'to-xy'):
        ap.add_argument('--'+name, type=int, nargs=2, required=True, metavar=('X', 'Y'))
    ap.add_argument('--axis', choices=('x', 'y'), default='x',
                    help='search direction, x for vertical lines, y for horizontal')
    ap.add_argument('--polarity', choices=('dark', 'bright'), default='dark')
    ap.add_argument('--radius', type=int, default=2, help='search distance in pixels')
    ap.add_argument('--length', type=int, default=8, help='pixels averaged along the line')
    a = ap.parse_args()
    if a.start < 1 or a.end-a.start < 2 or a.radius < 0 or a.length < 1:
        ap.error('Use at least three frames from frame 1 or later, radius >= 0, length >= 1')
    try:
        size, count = video_info(a.video)
        if a.compare:
            other_size, other_count = video_info(a.compare)
            if other_size != size:
                ap.error('Source dimensions differ')
            if count and other_count and count != other_count:
                ap.error('Align both clips to the same frames before comparing')
        report = dict(size=size, start=a.start, end=a.end, from_xy=a.from_xy, to_xy=a.to_xy,
                      axis=a.axis, polarity=a.polarity, radius=a.radius, length=a.length,
                      note='Gray 0-255. Sides at -4/-3 and +3/+4 px. Positive contrast '
                           'indicates the requested polarity. Check tracking and retained '
                           'contrast visually. Lower jitter alone cannot establish improvement.',
                      source=scan(a.video, a, size))
        if a.compare:
            report['compare'] = scan(a.compare, a, size)
        print(json.dumps(report))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        ap.error(str(exc))


if __name__ == '__main__':
    main()
