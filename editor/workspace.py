"""把本期静态分镜、素材候选和各版审片装配成一个本地页面。"""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from studio_data import metadata, enrich
from urllib.parse import quote

HERE = Path(__file__).resolve().parent


def thumbnail(folder, blob):
    # 原片缩略图可能包含设备编号等信息，分镜 HTML 内只放相对引用。
    name = hashlib.sha256(blob).hexdigest()[:24] + '.jpg'
    target = folder / '素材缩略图' / name
    target.parent.mkdir(exist_ok=True)
    if not target.exists():
        target.write_bytes(blob)
    return target.relative_to(folder).as_posix()


def refresh(folder):
    """分析和审片命令只更新分镜中的资料，不重复解码全部实拍。"""
    page = folder / '分镜.html'
    exporter = folder / 'storyboard.py'
    document = page.read_text(encoding='utf-8') if page.exists() else ''
    if '<!--mv:panels-->' in document:
        before, tail = document.split('<!--mv:panels-->', 1)
        _, after = tail.split('<!--mv:end-->', 1)
        write_page(folder, before + panels(folder) + after)
    elif exporter.exists() and (folder.parent/'文案.md').exists() and (folder.parent/'节目规划.md').exists():
        env = os.environ.copy()
        for key in ('MAKE_VIDEO_SHOTS', 'EN', 'PREVIEW'):
            env.pop(key, None)
        subprocess.run([sys.executable, '-B', str(exporter.resolve())], env=env, check=True)
    else:
        print('资料已保存。补齐分镜脚本、文案和节目规划后运行 storyboard.py。')
        return
    print(page)


def write_page(folder, document):
    target = folder / '分镜.html'
    temp = target.with_suffix('.html.tmp')
    temp.write_text(document, encoding='utf-8')
    temp.replace(target)


def reviews(folder):
    result = []
    for path in sorted((folder/'审片').glob('*/版本.json'), key=lambda p:p.stat().st_mtime_ns, reverse=True):
        directory = path.parent
        manifest = json.loads(path.read_text(encoding='utf-8'))
        if manifest['version']!=directory.name or manifest['project']!=folder.parent.name:
            raise ValueError('版本记录与项目不符')
        manifest['shots'] = json.loads((directory/'时间轴.json').read_text(encoding='utf-8'))
        wave = directory/'波形.json'
        manifest['wave'] = json.loads(wave.read_text(encoding='utf-8')) if wave.exists() else []
        for item in manifest['files']:
            name = item['file']
            if Path(name).name != name:
                raise ValueError(f'版本记录中的文件名包含路径 {name}')
            item['file'] = quote((directory/name).relative_to(folder).as_posix())
            base = directory/(item['tag']+'_底片.mp4')
            if item['tag'] in ('横版','竖版') and base.is_file():
                item['compare'] = quote(base.relative_to(folder).as_posix())
        enrich(folder,manifest)
        result.append(manifest)
    return result


def options(folder,inline=True):
    """试选样片可随页面离线播放，原片和完整审片仍留在项目内。"""
    index = folder/'试选/方案.json'
    if index.is_file():
        data = json.loads(index.read_text(encoding='utf-8'))
        if data['project'] != folder.parent.name:
            raise ValueError('试选样片与项目不匹配')
        root = index.parent/data['batch']
        if root.resolve().parent != index.parent.resolve():
            raise ValueError('无效的试选目录')
    else:
        root = folder/'字幕试选'
        items = {}
        for path in sorted(root.glob('*.mp4')):
            key, sep, tag = path.stem.rpartition('_')
            if sep and tag in ('横版','竖版'):
                code, _, name = key.partition('_')
                row = items.setdefault(code, dict(id=code, name=name))
                row['h' if tag=='横版' else 'v'] = path.name
        data = dict(groups=dict(sub=dict(items=list(items.values()))), current={},
                    batch='legacy-'+hashlib.sha256(str(items).encode()).hexdigest()[:16])
    for group in data['groups'].values():
        for row in group['items']:
            for key in ('h','v','poster'):
                if not row.get(key):
                    continue
                file = root/row[key]
                ext, mime = ('.jpg','image/jpeg') if key=='poster' else ('.mp4','video/mp4')
                if file.resolve().parent != root.resolve() or file.suffix != ext:
                    raise ValueError('无效的试选文件')
                if inline:
                    row[key] = 'data:'+mime+';base64,'+base64.b64encode(file.read_bytes()).decode()
                else:
                    row[key] = quote(file.relative_to(folder).as_posix())
    return dict(data, project=folder.parent.name)


def panels(folder,inline=True):
    index = folder/'素材索引.json'
    clips = json.loads(index.read_text(encoding='utf-8'))['clips'] if index.exists() else []
    for clip in clips:
        clip.pop('metrics', None)
    versions=reviews(folder)
    choices=options(folder,inline)
    current=next((r for r in versions if r['version']==choices.get('version')),None)
    if current and current.get('studio',{}).get('openings'):
        items=[]
        for row in current['studio']['openings']:
            item=row.copy()
            for k in ('h','v','poster'):
                item[k]=quote('工作台/'+current['version']+'/'+item[k])
            items.append(item)
        choices['groups']['opening']=dict(items=items,label=current['version']+' · 开头试剪')
    data = json.dumps(dict(clips=clips, reviews=versions, options=choices,studio=metadata(folder)), ensure_ascii=False).replace('<', r'\u003c')
    return ('<!--mv:panels--><script type="application/json" id="local-data">' + data
            + '</script><!--mv:end-->')
