"""本地审片与交付核验。默认仅创建新审片目录，不改旧发布清单。"""
import argparse
from workspace import refresh
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import wave
import numpy as np

NAMES={'横版':'横版_B站','竖版':'竖版_抖音_小红书','横版_EN':'横版_YouTube_X','竖版_EN':'竖版_TikTok'}


def save(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2), encoding='utf-8')


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def verify_file(api,path,item):
    check(path.is_file() and api['file_hash'](path)==item['sha256'],f'版本或内容不匹配 {path}')
    meta=api['probe'](path)
    video=next(s for s in meta['streams'] if s['codec_type']=='video')
    check(any(s['codec_type']=='audio' for s in meta['streams']),f'缺音频 {path}')
    dims=(1920,1080) if item['tag'].startswith('横') else (1080,1920)
    check((video['width'],video['height'])==dims and abs(float(meta['format']['duration'])-api['TOTAL_DUR'])<.05,
          f'时长或画幅不正确 {path}')


def collect(api, preview):
    stamp=api['fingerprint']()
    out=api['OUT']
    files=[]
    for suffix in ('','_EN'):
        record=out/f'render{suffix}.json'
        if preview and suffix and not record.exists():
            continue
        check(record.exists(), f'渲染未完成，缺 {record}')
        rec=json.loads(record.read_text(encoding='utf-8'))
        if preview and suffix and rec['stamp']!=stamp:
            continue
        check(rec['stamp']==stamp and rec['project']==api['PROJECT'].name and rec['preview']==preview,
              '当前工程与渲染记录不匹配，重渲后再打包')
        for tag in ('横版','竖版'):
            key=tag+suffix
            item=rec['files'][tag].copy()
            src=out/item['file']
            if not preview:
                check(item['primary']==('en' if suffix else 'zh') and item['cues']>0,'字幕语言错误')
                ass=api['WORK']/('subs_'+('h' if tag=='横版' else 'v')+suffix+'.ass')
                check(api['file_hash'](ass)==item['subtitles'],'字幕记录已改变，请重新渲染')
            item.update(tag=key,source=src.name,file=NAMES[key]+('_粗剪' if preview else '_双语')+'.mp4')
            verify_file(api,src,item)
            files.append(item)
    return stamp,files


def audio(path):
    with wave.open(str(path)) as f:
        check(f.getsampwidth()==2 and f.getframerate()==48000,'需要 48 kHz PCM16')
        return np.frombuffer(f.readframes(f.getnframes()),'<i2').reshape(-1,f.getnchannels()).astype(float)/32768


def db(x):
    return round(float(10*np.log10(1e-12+np.mean(x*x))),1) if len(x) else None


def timeline(api):
    work=api['WORK']
    fore=audio(work/'fore.wav')
    music=audio(work/'music_stem.wav') if api['find_src'](api['BGM']) else np.zeros_like(fore)
    check(abs(len(fore)/48000-api['TOTAL_DUR'])<.1,'前景声音轨与时间轴不符')
    shots=[]
    for p in api['PARTS']:
        s=p['spec']
        t0,t1=p['start'],p['end']
        sl=slice(round(t0*48000),round(t1*48000))
        x,y=fore[sl],music[sl]
        levels=[db(x[i:i+4800]) for i in range(0,len(x),4800)]
        i=int(np.argmax(levels))
        warnings=[]
        if levels[i]<db(y[i*4800:(i+1)*4800])-3:
            warnings.append('最强的 100 ms 前景仍低于音乐，确认是否需要突出动作声')
        if (len(s.get('sub',''))+sum(map(len,(s.get('label') or [[]])[0])))/max(.1,t1-t0-.3)>8:
            warnings.append('中文和标签较密，静音检查可读性')
        if s.get('crop_v') and 't/' in s['crop_v']:
            warnings.append('动态裁切，检查首尾是否保留主体')
        shots.append(dict(id=p['id'],start=t0,end=t1,section=api['SEG_NAME'].get(p['seg'],''),
                          note=s.get('note',''),sub=s.get('sub',''),sub_en=s.get('sub_en',''),
                          source=s.get('src',''),inpoint=s.get('t0'),fore=db(x),music=db(y),
                          peak=round(t0+i*.1,3),warnings=warnings))
    waveform=[round(float(np.abs(b).max()),4) for b in np.array_split(fore,min(1200,len(fore)))]
    return shots,waveform


def verify_bundle(api,folder):
    manifest=json.loads((folder/'版本.json').read_text(encoding='utf-8'))
    check(not manifest['preview'] and manifest['stamp']==api['fingerprint'](),'粗剪或过期版本，不可打包')
    check(sorted(f['tag'] for f in manifest['files'])==sorted(NAMES),'四个版本不齐')
    # 对照原始渲染记录。核验输入、语言及哈希，防止把别期文件混入新包。
    for f in manifest['files']:
        suffix='_EN' if f['tag'].endswith('_EN') else ''
        record=api['OUT']/f'render{suffix}.json'
        check(record.is_file(),f'缺少渲染记录 {record}')
        rec=json.loads(record.read_text(encoding='utf-8'))
        item=rec['files'][f['tag'][:2]]
        check(rec['stamp']==manifest['stamp'] and item['sha256']==f['sha256']
              and item['primary']==f['primary'] and item['subtitles']==f['subtitles'],
              '当前渲染与审片记录不匹配')
        check(f['file']==NAMES[f['tag']]+'_双语.mp4','文件映射错误')
        verify_file(api,folder/f['file'],f)
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    parser.add_argument('version',help='新版本名，例如 V2')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--preview',action='store_true')
    mode.add_argument('--verify',action='store_true')
    mode.add_argument('--package',action='store_true',help='确认后生成独立发布包，不上传')
    mode.add_argument('--at',type=float,help='按留存曲线秒数定位镜头')
    args=parser.parse_args()
    check(args.version not in ('','.','..') and Path(args.version).name==args.version and all(c.isalnum() or c in '-_.' for c in args.version),'版本名不能含路径')
    project=args.project.resolve()
    edit=project/'剪辑'
    folder=edit/'审片'/args.version
    if args.at is not None:
        shots=json.loads((folder/'时间轴.json').read_text(encoding='utf-8'))
        i=next((i for i,s in enumerate(shots) if s['start']<=args.at<s['end']),None)
        check(i is not None,'超出时间轴')
        print(json.dumps(shots[max(0,i-1):i+2],ensure_ascii=False,indent=2))
        return
    os.environ.update(EN='0',PREVIEW='1' if args.preview else '0')
    api=runpy.run_path(str(edit/'build.py'))
    if args.verify or args.package:
        manifest=verify_bundle(api,folder)
        if args.package:
            dest=project/'发布包'/args.version
            check(not dest.exists(),'该发布包已存在，请用新版本号')
            dest.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                root=Path(tmp)/'pack'
                root.mkdir()
                for item in manifest['files']:
                    shutil.copy2(folder/item['file'],root/item['file'])
                for file in ('版本.json','时间轴.json','视频清单.md'):
                    shutil.copy2(folder/file,root/file)
                verify_bundle(api,root)
                root.rename(dest)
            print('视频包',dest)
        print('四版校验通过')
        return
    check(not folder.exists(),'版本已存在，保留原意见，请换新版本名')
    stamp,files=collect(api,args.preview)
    shots,waveform=timeline(api)
    data=dict(project=project.name,version=args.version,preview=args.preview,engine=api['VER'],
              stamp=stamp,duration=api['TOTAL_DUR'],files=files)
    old={f.name:api['file_hash'](f) for f in (project/'发布').glob('*.mp4')}
    md=['# '+args.version+' · 视频清单','','仅供看片，文字、封面与音乐署名另核。','',
        '| 版本 | 文件 | 旧发布目录中的相同内容 |','|---|---|---|']
    folder.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        root=Path(tmp)/'review'
        root.mkdir()
        for item in files:
            name=item['file']
            shutil.copy2(api['OUT']/item['source'],root/name)
            verify_file(api,root/name,item)
            if not item['tag'].endswith('_EN'):
                short='h' if item['tag']=='横版' else 'v'
                base=api['WORK']/f'{short}_nosub.mp4'
                if base.is_file():
                    dest=root/(item['tag']+'_底片.mp4')
                    subprocess.run([api['FF'],'-v','error','-nostdin','-i',str(base),'-i',str(root/name),
                                    '-map','0:v:0','-map','1:a:0','-c','copy','-movflags','+faststart',str(dest)],check=True)
                    item['compare']=dest.name
            same='、'.join(k for k,v in old.items() if v==item['sha256']) or '无相同文件'
            md.append(f"| {item['tag']} | {name} | {same} |")
        save(root/'版本.json',dict(data,files=[{k:v for k,v in f.items() if k!='compare'} for f in files]))
        save(root/'时间轴.json',shots)
        (root/'视频清单.md').write_text('\n'.join(md)+'\n', encoding='utf-8')
        if not args.preview:
            for suffix in ('','_EN'):
                shutil.copy2(api['OUT']/f'report{suffix}.md',root)
        save(root/'波形.json',waveform)
        root.rename(folder)
    refresh(edit)


if __name__=='__main__':
    main()
