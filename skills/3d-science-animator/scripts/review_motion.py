"""Export consecutive frames, optionally cropping to a moving detail. Requires FFmpeg."""
import argparse
from pathlib import Path
import re
import subprocess

def main():
    p = argparse.ArgumentParser(description='取九个连续帧，检查细线、接触面和重复结构。')
    p.add_argument('video',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--start',type=float,required=True,help='起点秒数')
    p.add_argument('--crop',help='宽:高:左:顶，单位像素，省略时看全幅')
    p.add_argument('--width',type=int,default=320,help='每格输出宽度')
    a = p.parse_args()
    if not a.video.is_file() or a.start < 0 or not 64 <= a.width <= 2048:
        p.error('检查视频路径、时间与缩略图宽度。')
    if a.out.suffix.lower() != '.png':
        p.error('输出文件请用 PNG。')
    if a.crop and not re.fullmatch(r'[1-9]\d*:[1-9]\d*:\d+:\d+',a.crop):
        p.error('裁切区示例 500:350:340:704')
    vf = ([f'crop={a.crop}'] if a.crop else []) + [f'scale={a.width}:-2:flags=lanczos', 'tile=3x3:padding=4:margin=4']
    a.out.parent.mkdir(exist_ok=True,parents=True)
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-ss',str(a.start),
        '-i',str(a.video),'-an','-vf',','.join(vf),'-frames:v','1',str(a.out)],check=True)
    if not a.out.is_file() or not a.out.stat().st_size:
        p.error('取帧失败，检查时间是否超出片长。')
    print(a.out)
if __name__ == '__main__':
    main()
