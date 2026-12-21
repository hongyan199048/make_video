"""为同一审片版本生成可重复比较的本地试选样片。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

from workspace import refresh

HINTS = dict(F='粗白字滑入，黄色突出关键词', G='放大关键词，下面保留整句',
             H='黄色斜条扫入，配得意黑斜体', I='居中淡入，适合慢节奏画面', J='荧光笔划过关键词，保留背景')


def cues(api, tag):
    primary = api['find_src'](api['SUB_H' if tag == 'h' else 'SUB_V'])
    if primary and api['find_src'](api['VOICE']):
        other = api['find_src'](api['SUB_2'])
        if not other:
            raise ValueError('缺少双语字幕')
        parse = api['srt_parse']
        return api['pair_cues'](parse(primary, ' ' if tag == 'h' else r'\N'), parse(other, ' '))
    return api['placeholder_cues'](api['PARTS'])


def render(api, review, out, cfg):
    def ff(*args):
        subprocess.run([api['FF'], '-nostdin', '-loglevel', 'error', '-y', *map(str, args)], check=True)

    def sample(source, name, start, length, vf, poster):
        dest = out/(name+'.mp4')
        ff('-ss', start, '-i', source, '-t', length, '-an', '-vf', vf, '-c:v', 'libx264',
           '-preset', 'veryfast', '-crf', '21', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', dest)
        if name.endswith('-h'):
            ff('-ss', min(poster, length/2), '-i', dest, '-frames:v', 1, '-vf', 'scale=320:-2',
               '-q:v', 2, dest.with_suffix('.jpg'))

    sub, fx, music = [], [], []
    effect = cfg.get('effect')
    if effect:
        shot = next((p for p in api['PARTS'] if p['id'] == effect['shot']), None)
        if not shot:
            raise ValueError('特效镜号不在本期时间轴中')
        length = round(shot['end'] - shot['start'], 4)
        begin, end = effect.get('at', [0, length])
        if not 0 <= begin < end <= length:
            raise ValueError('圈注时间须在镜内')
        fx = [dict(id='X0', name='保留原画', note='保持原始景别与节奏'),
              dict(id='X1', name='局部推进', note='平滑放大到 1.35 倍，再退回原景'),
              dict(id='X2', name='黄色圈注', note=f'{begin:g}–{end:g} 秒标出动作位置')]

    ass = out/'overlay.ass'
    for tag, title, w, h in [('h','横版',1920,1080), ('v','竖版',1080,1920)]:
        source = review/(title+'_底片.mp4')
        size = f'{w//2}:{h//2}'
        lines = cues(api, tag)
        if lines:
            start = max(0, lines[0][0] - .15)
            duration = min(9, lines[:3][-1][1] + .15 - start, api['TOTAL_DUR'] - start)
            for key, (name, _) in api['SUB_STYLES'].items():
                if tag == 'h':
                    sub.append(dict(id=key, name=name, note=HINTS.get(key,'')))
                api['write_ass'](lines, ass, w, h, style=key)
                vf = f"setpts=PTS+{start}/TB,{api['ass_vf'](ass)},setpts=PTS-STARTPTS,scale={size}"
                sample(source, key+'-'+tag, round(start,4), round(duration,4), vf, 1.2)
        if effect:
            x, y, radius = effect[tag]
            if not (0 < radius < min(x, 1-x) and radius*w < min(y, 1-y)*h):
                raise ValueError(f'{title}圈注位置越界')
            frames = shot['frames']
            zoom = f"zoompan=z='1.175-0.175*cos(2*PI*on/{max(1,frames-1)})':x='(iw-iw/zoom)*{x}':y='(ih-ih/zoom)*{y}':d=1:s={size.replace(':','x')}:fps={api['FPS']}"
            api['write_ass']([], ass, w, h, style='H')
            mark = (begin, end, round(x*w), round(y*h), round(x*w), round(y*h), round(radius*w))
            local = dict(shot, start=0, spec={'rings_'+tag: [mark]})
            with ass.open('a', encoding='utf-8') as f:
                for line in api['marker_events']([local], tag == 'v'):
                    f.write(line+'\n')
            scale = 'scale='+size
            for item,vf in zip(fx, [scale, zoom, api['ass_vf'](ass)+','+scale]):
                sample(source, item['id']+'-'+tag, shot['start'], length, vf, (begin+end)/2)
    ass.unlink(missing_ok=True)
    bgm = cfg.get('music', {})
    for track in bgm.get('tracks', []):
        key = track['id']
        if (not re.fullmatch('[A-Za-z0-9_-]+', key) or Path(track['file']).name != track['file']
                or any(row['id']==key for row in music)):
            raise ValueError('请检查音乐代号和试听文件名')
        source = review.parents[1]/'音乐试听'/track['file']
        ff('-i', source, '-t', '12', '-map','0:v:0', '-map','0:a:0', '-c:v','libx264',
           '-preset','veryfast','-crf','22','-c:a','aac','-b:a','192k','-movflags','+faststart',
           out/('bgm-'+key+'.mp4'))
        music.append(track)
    for row in sub + fx:
        row.update(h=row['id']+'-h.mp4', v=row['id']+'-v.mp4', poster=row['id']+'-h.jpg')
    for row in music:
        row['h'] = 'bgm-'+row['id']+'.mp4'
    return dict(sub=dict(items=sub, label=review.name+' · 双语字幕'),
                fx=dict(items=fx, label=(effect['shot']+' · '+effect['label']) if effect else ''),
                music=dict(items=music, label=bgm.get('label',''), credit=bgm.get('credit','')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('version')
    args = parser.parse_args()
    edit = args.project.resolve()/'剪辑'
    if Path(args.version).name != args.version or args.version in ('', '..'):
        parser.error('请使用本期审片版本名')
    review = edit/'审片'/args.version
    for key in ('MAKE_VIDEO_SHOTS', 'EN', 'PREVIEW'):
        os.environ.pop(key, None)
    api = runpy.run_path(str(edit/'build.py'))
    manifest = json.loads((review/'版本.json').read_text(encoding='utf-8'))
    if manifest['project'] != edit.parent.name or manifest['stamp'] != api['fingerprint']():
        parser.error('审片版本与镜头配置或素材不一致，请先生成新版本')
    config = edit/'试选.json'
    cfg = json.loads(config.read_text(encoding='utf-8')) if config.exists() else {}
    root = edit/'试选'
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        out = Path(tmp)/'samples'
        out.mkdir()
        groups = render(api, review, out, cfg)
        data = dict(version=args.version, groups=groups, current=cfg.get('current', {}))
        # 样片按内容分组，重出时旧选择不会串到变更过的方案。
        digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode())
        for path in sorted(out.iterdir()):
            digest.update(path.read_bytes())
        data['batch'] = digest.hexdigest()[:16]
        data['project'] = edit.parent.name
        target = root/data['batch']
        if not target.exists():
            out.rename(target)
        else:
            for path in out.iterdir():
                dest = target/path.name
                if not dest.is_file() or dest.read_bytes()!=path.read_bytes():
                    path.replace(dest)
        temp = Path(tmp)/'方案.json'
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(root/temp.name)
    refresh(edit)


if __name__ == '__main__':
    main()
