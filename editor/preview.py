"""Render draft captions, colour and audio from an existing review base only."""
import json
import math
from pathlib import Path
import runpy
import subprocess
import tempfile


def number(value, low, high):
    n=float(value)
    if not math.isfinite(n) or not low<=n<=high:raise ValueError('预览参数超出范围')
    return n


def clean(text):
    if not isinstance(text,str) or len(text)>350:raise ValueError('单条字幕请控制在 350 字内')
    return ' '.join(text.split()).replace('\\','＼').replace('{','｛').replace('}','｝').strip()


def render(project,request,notify):
    version=request['version']
    if Path(version).name!=version or version in ('','..'):raise ValueError('版本无效')
    edit=project/'剪辑'
    root=edit/'工作台'/version
    review=edit/'审片'/version
    for path in (root,review):
        if path.resolve()!=path:raise ValueError('不支持目录链接')
    meta=json.loads((root/'分析.json').read_text(encoding='utf-8'))
    manifest=json.loads((review/'版本.json').read_text(encoding='utf-8'))
    if request['stamp']!=meta['stamp'] or manifest['stamp']!=meta['stamp']:raise ValueError('版本已改变，请刷新')
    tag=request['tag']
    name,w,h={'h':('横版',1920,1080),'v':('竖版',1080,1920)}[tag]
    source=review/(name+'_底片.mp4')
    if not source.is_file() or source.is_symlink():raise ValueError('缺少审片底片')
    shots=json.loads((review/'时间轴.json').read_text(encoding='utf-8'))
    specs={s['id']:dict(id=s['id'],seg=1,kind='real',src='preview.mp4',dur=s['end']-s['start']) for s in shots}
    style=request['style']
    if style not in ('F','G','H','I','J'):raise ValueError('请选择可渲染的字幕样式')
    lines=[]
    if len(request['cues'])>len(shots)+len(meta['cues']):raise ValueError('字幕过多')
    for row in request['cues']:
        if row.get('off'):continue
        start=number(row['start'],0,manifest['duration'])
        end=number(row['end'],start+.05,manifest['duration'])
        zh,en=clean(row['zh']),clean(row['en'])
        if not zh or not en:raise ValueError('请补齐中英字幕或关闭此条')
        if lines and start<lines[-1][1]-.001:raise ValueError('字幕重叠，请检查起止时间')
        spec=next(s for s in shots if s['start']<=start<s['end'])
        specs[spec['id']]['sub_y_'+tag]=round(number(row[tag],100,h))
        lines.append((start,end,zh,en))
    config=dict(SHOTS=list(specs.values()),SEGS={1:('预览','','','Preview')},TITLE='试听',SUB_STYLE=style,
                SUB_KEYS=meta.get('keys',[]),V=None)
    api=runpy.run_path(str(Path(__file__).with_name('v2.py')),init_globals=dict(
        PROJECT=project,CONFIG=edit/'shots.py',CFG=config))
    g=request['grade']
    b,c,s,t=[number(g[k],-30,30) for k in ('brightness','contrast','saturation','warmth')]
    grade=f'eq=brightness={b/250}:contrast={1+c/100}:saturation={1+s/100},colorbalance=rm={t/300}:bm={-t/300}'
    with tempfile.TemporaryDirectory(dir=root) as temp:
        work=Path(temp)
        ass=work/'preview.ass'
        api['write_ass'](lines,ass,w,h,style=style)
        cmd=[api['FF'],'-nostdin','-loglevel','error','-progress','pipe:1','-i',str(source)]
        inputs=[]; audio=[]
        for k in ('voice','nat','music','sfx'):
            if k not in meta['tracks']:continue
            p=root/(k+'.wav')
            if p.is_symlink():raise ValueError('音轨路径无效')
            gain=number(request['mix'].get(k,0),-60,12)
            cmd+=['-i',str(p)]
            inputs.append(f'[{len(inputs)+1}:a]volume={gain}dB[{k}]')
            audio.append('['+k+']')
        if inputs:
            fc=';'.join(inputs)+';'+''.join(audio)+f'amix=inputs={len(audio)}:normalize=0,alimiter=limit=0.89:level=0[a]'
            cmd+=['-filter_complex',fc,'-map','0:v:0','-map','[a]']
        else:cmd+=['-map','0:v:0','-map','0:a:0']
        cmd+=['-vf',f'scale={w//2}:{h//2},'+grade+','+api['ass_vf'](ass),'-threads','4',
              '-c:v','libx264','-preset','veryfast','-crf','21','-c:a','aac','-pix_fmt','yuv420p',
              '-movflags','+faststart',str(work/'out.mp4')]
        with (work/'log').open('w') as log, subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=log,text=True) as proc:
            for line in proc.stdout:
                if line.startswith('out_time_us=') and line[12:].strip().isdigit():
                    notify(min(99,int(int(line[12:])/10000/manifest['duration'])))
            if proc.wait():raise ValueError('合成失败，请检查底片、字体和音轨')
        target=root/('草稿-'+tag+'.mp4')
        (work/'out.mp4').replace(target)
    return target.relative_to(edit).as_posix()
