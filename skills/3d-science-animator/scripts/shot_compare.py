"""把结构基准图与白模做成离线对照页。可选加材质试渲。仅支持 PNG 和 JPEG。"""
import argparse
import base64
from html import escape
from pathlib import Path
import re
from string import Template


PAGE = Template("""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>$shot · 结构对照</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f6f6f0;color:#173b33;font:16px/1.55 system-ui,sans-serif;accent-color:#165747}
main{width:min(94vw,1680px);margin:3vh auto;overflow-wrap:anywhere}
h1{font-size:clamp(21px,3vw,30px);margin:0}
header,nav,label:not([hidden]){display:flex;flex-wrap:wrap;align-items:center;gap:10px}
header{justify-content:space-between;border-bottom:1px solid #cbd3ca;padding-bottom:12px}
nav{gap:12px 22px;margin-top:14px}
select{font:inherit;color:inherit;background:white;border:1px solid #adbbb4;border-radius:6px;padding:7px}
input,select,label{cursor:pointer}
input[type=checkbox]{width:18px;height:18px;margin:0}
input[type=range]{width:min(48vw,260px)}
output{min-width:4ch;font-variant-numeric:tabular-nums}
p,small{color:#4e645c;font-size:14px}
p{margin:8px 0 18px}
section{display:grid;grid-template-columns:repeat($count,minmax(0,1fr));gap:16px;margin:auto;
        max-width:calc(${height}vh * $w / $h + ${gaps}px)}
section.single{grid-template-columns:1fr;max-width:calc(71vh * $w / $h)}
.single figure+figure{display:none}
figure{margin:0;min-width:0}
figcaption{font-weight:650;margin-bottom:6px}
figure div{position:relative;aspect-ratio:$w/$h;background:#181d1c}
img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:center;background:#181d1c}
.full img{object-fit:contain}
.grid figure div:after{content:"";position:absolute;inset:0;pointer-events:none;
  background:linear-gradient(to right,#fff9 1px,transparent 1px) center/33.333333% 100%,
             linear-gradient(to bottom,#fff9 1px,transparent 1px) center/100% 33.333333%;
  filter:drop-shadow(1px 1px 1px #0009)}
small{display:block;margin-top:5px}
@media(max-width:640px){section{grid-template-columns:1fr;max-width:calc(71vh * $w / $h)}}
</style>
<main>
<header><h1>$shot · 结构对照</h1><b>目标画幅　$w:$h</b></header>
<nav>
<select id="mode" aria-label="对照方式">
<option value="0">$layout</option><option value="1">基准图叠看白模</option>$render_option
</select>
<label><input type="checkbox" id="grid">三分线</label>
<label><input type="checkbox" id="full">查看完整图</label>
<label hidden id="mix">上层不透明度<input type="range" id="alpha" value="50" min="0" max="100"><output for="alpha"></output></label>
</nav>
<p id="notice" aria-live="polite">画幅不符时居中裁切。切换完整图可看原图边缘。</p>
<section>$figures</section>
</main>
<script>
const byId = id => document.getElementById(id);
const board = document.querySelector('section'), images = [...board.querySelectorAll('img')];
const layer = document.createElement('img'), alpha = byId('alpha');
layer.alt = '';
function blend() {
  layer.style.opacity = alpha.value / 100;
  document.querySelector('output').value = alpha.value + '%';
}
function update() {
  const index = Number(byId('mode').value), full = byId('full').checked;
  board.classList.toggle('single', !!index);
  board.classList.toggle('full', full);
  board.classList.toggle('grid', byId('grid').checked);
  byId('mix').hidden = !index;
  if (index) {
    layer.src = images[index].src;
    images[0].after(layer);
  } else layer.remove();
  const active = index ? [images[0], images[index]] : images;
  const cropped = active.filter(im => im.naturalWidth * $h !== im.naturalHeight * $w);
  const failed = active.filter(im => im.complete && !im.naturalWidth);
  byId('notice').textContent = failed.length ? '无法读取图像，请检查文件。' :
    full ? '完整图按原比例显示，空白区域用深色填充。' :
    cropped.length ? cropped.map(im => im.alt).join('、') + '已居中裁切。勾选「查看完整图」检查边缘。' :
    '对照主体大小、位置和关键接触点。';
  board.querySelector('figcaption').textContent = index ? active.map(im => im.alt).join(' ＋ ') : images[0].alt;
  images.forEach(im => {
    im.closest('figure').querySelector('small').textContent =
      im.naturalWidth ? im.naturalWidth + ' × ' + im.naturalHeight : '';
  });
  if (index) board.querySelector('small').textContent = '底图为结构基准图，上层为' + images[index].alt + '。';
}
images.forEach(im => {im.onload = im.onerror = update});
document.querySelector('nav').onchange = update;
alpha.oninput = blend;
blend();
update();
</script>
</html>
""")


def figures(paths):
    seen = {}
    for label, path in zip(('结构基准图', '白模', '材质试渲'), paths):
        if not path.is_file():
            raise ValueError(f'{label}文件不存在或不是普通文件：{path}')
        data = path.read_bytes()
        if data in seen:
            raise ValueError(f'{label}与{seen[data]}文件内容相同，请提供不同的图片。')
        seen[data] = label
        if data.startswith(b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR') and b'IEND\xaeB\x60\x82' in data:
            kind = 'png'
        elif data.startswith(b'\xff\xd8\xff') and b'\xff\xd9' in data:
            kind = 'jpeg'
        else:
            raise ValueError(f'{label}需要完整的 PNG 或 JPEG 文件：{path}')
        src = base64.b64encode(data).decode('ascii')
        yield (f'<figure><figcaption>{label}</figcaption><div>'
               f'<img alt="{label}" src="data:image/{kind};base64,{src}"></div><small></small></figure>')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('target', type=Path, help='已有的同机位结构基准图')
    p.add_argument('clay', type=Path, help='同机位白模图')
    p.add_argument('render', type=Path, nargs='?', help='白模通过后可加入材质试渲图')
    p.add_argument('out', type=Path, help='另存为新的 HTML 文件')
    p.add_argument('--shot', default='同机位', help='对照名称，例如装配')
    p.add_argument('--aspect', required=True, help='目标宽高比，例如 9:16')
    a = p.parse_args()
    if not re.fullmatch(r'[1-9][0-9]{0,5}:[1-9][0-9]{0,5}', a.aspect):
        p.error('--aspect 请输入正整数宽高比，例如 9:16。')
    if a.out.suffix.lower() not in ('.html', '.htm'):
        p.error('输出请用新的 .html 文件。')
    w, h = a.aspect.split(':')
    try:
        paths = [a.target, a.clay]
        if a.render is not None:
            paths.append(a.render)
        count = len(paths)
        content = ''.join(figures(paths))
        page = PAGE.substitute(
            shot=escape(a.shot), w=w, h=h, figures=content,
            count=count, height=71*count, gaps=16*(count-1),
            layout='三图并排' if a.render else '两图并排',
            render_option='<option value="2">基准图叠看材质试渲</option>' if a.render else '',
        )
        a.out.parent.mkdir(parents=True, exist_ok=True)
        with a.out.open('x', encoding='utf-8') as f:
            f.write(page)
    except FileExistsError:
        p.error(f'输出路径已存在，请更换文件名：{a.out}')
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(a.out)


if __name__ == '__main__':
    main()
