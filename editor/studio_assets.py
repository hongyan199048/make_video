"""Build local previews and measurements from reviewed renders, never raw camera audio."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import wave

import cv2
import numpy as np
from options import cues
from workspace import refresh
from visual_checks import inspect


def ff(*args):
    subprocess.run(['ffmpeg','-v','error','-nostdin','-y',*map(str,args)],check=True)


def read_audio(path):
    with wave.open(str(path)) as f:
        if (f.getsampwidth(),f.getframerate(),f.getnchannels())!=(2,48000,2):
            raise ValueError('分轨需要 48 kHz 双声道 PCM16')
        return np.frombuffer(f.readframes(f.getnframes()),'<i2').reshape(-1,2).astype(float)/32768


def tracks(api,out,duration):
    work=api['WORK']
    n=round(duration*48000)
    nat=np.concatenate([read_audio(work/'nat'/('%02d.wav'%i)) for i in range(len(api['PARTS']))])
    fore=read_audio(work/'fore.wav')
    if abs(len(fore)-n)>4800 or abs(len(nat)-n)>4800:
        raise ValueError('音轨与时间轴不符')
    def trim(a):
        return np.pad(a[:n],((0,max(0,n-len(a))),(0,0)))
    src={'nat':trim(nat)}
    if api['find_src'](api['VOICE']):
        src['voice']=trim(fore)-src['nat']
    if api['find_src'](api['BGM']):
        src['music']=trim(read_audio(work/'music_stem.wav'))
    if (work/'sfx_stem.wav').is_file():
        src['sfx']=trim(read_audio(work/'sfx_stem.wav'))
    result={}
    for k,a in src.items():
        if np.abs(a).max()<.00003:
            continue
        with wave.open(str(out/(k+'.wav')),'wb') as w:
            w.setparams((2,2,48000,0,'NONE','not compressed'))
            w.writeframes(np.clip(a*32768,-32768,32767).astype('<i2').tobytes())
        result[k]=[round(float(np.abs(b).max()),5) for b in np.array_split(a,min(n,900))]
    return result


def scan(file,tag,shots,out,poster=False):
    """Inspect every frame at reduced resolution. QR candidates are never decoded."""
    size=(384,216) if tag.startswith('横') else (216,384)
    process=subprocess.Popen(['ffmpeg','-loglevel','error','-nostdin','-i',str(file),'-an','-vf',
            'scale=%d:%d'%size,'-pix_fmt','bgr24','-f','rawvideo','-'],stdout=subprocess.PIPE)
    qr=cv2.QRCodeDetector()
    light=[]; sharp=[]; results=[]
    def alert(t,what):
        results.append(dict(time=round(t,3),tag=tag,text=what))
    frames={round((s['start']+s['end'])*15):i for i,s in enumerate(shots)}
    while True:
        raw=process.stdout.read(size[0]*size[1]*3)
        if not raw:break
        frame=np.frombuffer(raw,np.uint8).reshape(size[1],size[0],3)
        i=len(light)
        if poster and i in frames:
            cv2.imwrite(str(out/('shot-%d.jpg'%frames[i])),frame)
        gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
        light.append(float(gray.mean()))
        sharp.append(float(cv2.Laplacian(gray,cv2.CV_32F).var()))
        if i%15==0 and qr.detect(gray)[0]:
            alert(i/30,'疑似二维码，请放大检查')
    if process.wait() or not light:raise ValueError('质检解码失败')
    for i,value in enumerate(light):
        if value<9 and (not i or light[i-1]>=9):
            alert(i/30,'疑似黑帧')
        if 0<i<len(light)-1 and abs(value-light[i-1])>53 and abs(light[i-1]-light[i+1])<15:
            alert(i/30,'疑似单帧闪烁')
    for s in shots:
        window=sharp[round(s['start']*30):round(s['end']*30)]
        if window and np.percentile(window,75)<22:
            alert(s['start'],'细节较少，请确认对焦')
    return results


def inspect_audio(file):
    raw=subprocess.check_output(['ffmpeg','-nostdin','-loglevel','error','-i',str(file),'-vn',
           '-ac','1','-ar','16000','-f','s16le','-'])
    a=np.frombuffer(raw,'<i2').astype(float)/32768
    db=10*np.log10(np.mean(a[:len(a)//1600*1600].reshape(-1,1600)**2,axis=1)+1e-12)
    rows=[]; last=-10
    for i,l in enumerate(db):
        if l<-50 and (i==0 or db[i-1]>=-50) and i+12<=len(db) and max(db[i:i+12])<-50:
            rows.append(dict(time=i/10,text='连续低于 −50 dBFS 至少 1.2 秒'))
        if i>=3 and l>-16 and l-max(db[i-3:i])>16 and i-last>8:
            rows.append(dict(time=i/10,text='声音突然增强，请试听'));last=i
    return rows


def opening_samples(review,config,shots,out):
    result=[]
    for i,row in enumerate(config.get('openings',[])):
        intervals=[]
        for shot,offset,seconds in row['cuts']:
            s=next(q for q in shots if q['id']==shot)
            start=s['start']+offset
            if offset<0 or seconds<=0 or start+seconds>s['end']+.001:raise ValueError('开头选段越界')
            intervals.append((start,seconds))
        item=dict(id='O'+str(i+1),name=row['name'],note=row['note'])
        for tag,title,w in [('h','横版',800),('v','竖版',450)]:
            source=review/(title+'_底片.mp4')
            args=[];filters=[];inputs=''
            for j,(start,seconds) in enumerate(intervals):
                args.extend(['-ss',round(start,4),'-t',seconds,'-i',source])
                filters.extend([f'[{j}:v]scale={w}:-2,setpts=PTS-STARTPTS[v{j}]',
                      f'[{j}:a]asetpts=PTS-STARTPTS,afade=t=in:d=0.04,afade=t=out:st={max(0,seconds-.08)}:d=0.08[a{j}]'])
                inputs+=f'[v{j}][a{j}]'
            filters.append(inputs+f'concat=n={len(intervals)}:v=1:a=1[v][a]')
            name=item['id']+'-'+tag+'.mp4'
            ff(*args,'-filter_complex',';'.join(filters),'-map','[v]','-map','[a]','-preset','veryfast',
               '-crf',22,'-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',out/name)
            item[tag]=name
            if tag=='h':
                item['poster']=item['id']+'.jpg'
                ff('-ss',.35,'-i',out/name,'-frames:v',1,'-vf','scale=320:-2',out/item['poster'])
        result.append(item)
    return result


def prepare(edit,version):
    if Path(version).name!=version or version in ('','..'):raise ValueError('版本名无效')
    for k in ('MAKE_VIDEO_SHOTS','EN','PREVIEW'):os.environ.pop(k,None)
    api=runpy.run_path(str(edit/'build.py'))
    review=edit/'审片'/version
    manifest=json.loads((review/'版本.json').read_text(encoding='utf-8'))
    shots=json.loads((review/'时间轴.json').read_text(encoding='utf-8'))
    record=api['ROOT']/('preview' if manifest['preview'] else 'out')/'render.json'
    if manifest['stamp']!=api['fingerprint']() or manifest['stamp']!=json.loads(record.read_text(encoding='utf-8'))['stamp']:
        raise ValueError('本期工作目录与审片版本不一致，请在渲染对应版本后再生成分轨')
    config=edit/'试选.json'
    cfg=json.loads(config.read_text(encoding='utf-8')) if config.exists() else {}
    root=edit/'工作台'/version
    root.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        out=Path(temp)
        meta=dict(stamp=manifest['stamp'],qc=[],style=api['SUB_STYLE'],keys=api['SUB_KEYS'],effect=cfg.get('effect'),
                  tracks=tracks(api,out,manifest['duration']),cues=[],marks=[])
        for p in api['PARTS']:
            for tag in ('h','v'):
                for ring in p['spec'].get('rings_'+tag,[]):
                    meta['marks'].append(dict(tag=tag,start=p['start']+ring[0],end=p['start']+ring[1]))
        for start,end,zh,en in cues(api,'h'):
            part=next(p for p in api['PARTS'] if p['start']<=start<p['end'])
            spec=part['spec']
            meta['cues'].append(dict(shot=part['id'],start=round(start,3),end=round(end,3),zh=zh,en=en,
                      h=spec.get('sub_y_h',1030),v=spec.get('sub_y_v',1550)))
        for i,item in enumerate(manifest['files']):
            path=review/item['file']
            if path.resolve().parent!=review.resolve() or api['file_hash'](path)!=item['sha256']:
                raise ValueError('审片文件不匹配')
            print('画面检查',item['tag'],flush=True)
            meta['qc'].extend(scan(path,item['tag'],shots,out,i==0))
            if i==0:meta['qc'].extend(inspect_audio(path))
        meta["visual"]=inspect(review,manifest,shots)
        meta['openings']=opening_samples(review,cfg,shots,out)
        for f in out.iterdir():f.replace(root/f.name)
        (out/'分析.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2), encoding='utf-8')
        (out/'分析.json').replace(root/'分析.json')
    refresh(edit)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    parser.add_argument('version')
    args=parser.parse_args()
    prepare(args.project.resolve()/'剪辑',args.version)
