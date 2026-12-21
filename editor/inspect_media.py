"""本地选片索引。仅测技术信号，动作、内容和隐私留给看片判断。"""
import argparse
from workspace import thumbnail, refresh
import json
import math
from pathlib import Path
import runpy
import subprocess

import cv2
import numpy as np

cv2.setNumThreads(1)


def samples(path, fps, start=0, duration=None, width=384):
    cmd = ['ffmpeg','-v','error','-nostdin','-ss',str(start)]
    if duration:
        cmd += ['-t',str(duration)]
    cmd += ['-i',str(path),'-an','-vf',f'fps={fps},scale={width}:-2',
            '-pix_fmt','rgb24','-vcodec','ppm','-f','image2pipe','-']
    # PPM 自带宽高，能正确处理手机旋转元数据。
    with subprocess.Popen(cmd,stdout=subprocess.PIPE) as proc:
        while header := proc.stdout.readline():
            if header.strip()!=b'P6':
                raise ValueError('帧读取失败')
            w,h=map(int,proc.stdout.readline().split())
            assert proc.stdout.readline().strip()==b'255'
            raw = proc.stdout.read(w*h*3)
            yield cv2.cvtColor(np.frombuffer(raw,np.uint8).reshape(h,w,3),cv2.COLOR_RGB2BGR)
        if proc.wait():
            raise ValueError(f'无法读取 {path}')


def peaks(path):
    # 50 ms RMS 上升沿。只列出可能的动作声，不保存音频。
    raw=subprocess.check_output(['ffmpeg','-v','error','-nostdin','-i',str(path),'-vn','-ac','1',
                                 '-ar','8000','-f','s16le','-'])
    x=np.frombuffer(raw,'<i2').astype(float)/32768
    if len(x)<800:
        return []
    db=10*np.log10(1e-12+(x[:len(x)//400*400].reshape(-1,400)**2).mean(1))
    score=db[1:]-db[:-1]
    found=[]
    for i in (np.argsort(-score)+1):
        t=round(i*.05,2)
        if score[i-1]<5 or len(found)==6:
            break
        if db[i]>-55 and all(abs(t-a)>.35 for a in found):
            found.append(t)
    return sorted(found)


def inspect(path, fps, span, forbidden, folder):
    meta=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format',
                                             '-of','json',str(path)]))
    dur=float(meta['format']['duration'])
    audio=any(t['codec_type']=='audio' for t in meta['streams'])
    hits=peaks(path) if audio and not forbidden else []
    rows,thumbs=[],[]
    prev=None
    for i,img in enumerate(samples(path,fps)):
        gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
        sharp=float(cv2.Laplacian(gray,cv2.CV_32F).var())
        movement=0
        if prev is not None:
            (x,y),conf=cv2.phaseCorrelate(prev.astype('f'),gray.astype('f'))
            movement=math.hypot(x,y)/gray.shape[1] if conf>.18 else .2
        prev=gray
        rows.append([round(i/fps,3),round(sharp,2),round(movement,4)])
        thumbs.append(cv2.imencode('.jpg',cv2.resize(img,(152,round(152*img.shape[0]/img.shape[1]))),
                                   [cv2.IMWRITE_JPEG_QUALITY,75])[1])
    if not rows:
        raise ValueError('片段过短，调高采样率')
    size=min(len(rows),max(1,round(fps*span)))
    stats=np.array(rows)
    # 只在同一素材内比较，主动摇镜与抖动都可能产生较大位移。
    score=np.log1p(stats[:,1])-np.minimum(stats[:,2],.2)*4
    rank=np.convolve(score,np.ones(size)/size,mode='valid')
    picks=[]
    for i in np.argsort(-rank):
        i=int(i)
        if all(abs(i-j)>=size for j in picks):
            picks.append(i)
        if len(picks)==2:
            break
    intervals=[[rows[i][0],round(min(dur,(i+size)/fps),3)] for i in picks]
    views=[]
    for i in sorted(picks):
        for j in sorted({i,i+size//2,i+size-1}):
            views.append(dict(time=rows[j][0], src=thumbnail(folder,thumbs[j].tobytes())))
    record=dict(file=path.name,duration=dur,blocked_audio=forbidden,audio_peaks=hits,
                candidates=intervals,metrics=rows)
    record['views']=views
    return record


def track(path, start, duration, point):
    """在首帧归一化坐标附近追踪角点，输出 9:16 裁切建议，失跟时停止。"""
    fps=10
    center=np.array(point,float)
    if np.any(center<0) or np.any(center>1):
        raise ValueError('起点应在 [0,1]')
    data=[]
    for i,img in enumerate(samples(path,fps,start,duration,640)):
        gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
        h,w=gray.shape
        if i==0:
            xy=center*[w,h]
            mask=np.zeros_like(gray)
            cv2.circle(mask,tuple(xy.astype(int)),48,255,-1)
            pts=cv2.goodFeaturesToTrack(gray,60,.01,4,mask=mask)
            if pts is None or len(pts)<4:
                raise ValueError('起点附近缺乏纹理，换一个有棱角的位置')
        else:
            nxt,ok,_=cv2.calcOpticalFlowPyrLK(last,gray,pts,None)
            back,rev,_=cv2.calcOpticalFlowPyrLK(gray,last,nxt,None)
            valid=(ok.ravel()>0)&(rev.ravel()>0)&(np.linalg.norm((pts-back)[:,0],axis=1)<1.5)
            if valid.sum()<4:
                raise ValueError(f'{i/fps:.1f}s 失跟，请缩短区间或人工打关键帧')
            xy+=np.median((nxt-pts)[valid,0],axis=0)
            pts=nxt[valid]
        last=gray
        if np.any(xy<0) or np.any(xy>=[w,h]):
            raise ValueError('目标已离开画面')
        data.append(xy/[w,h])
    if len(data)<2:
        raise ValueError('追踪区间过短')
    a=np.array(data)
    sm=np.array([a[max(0,i-2):i+3].mean(0) for i in range(len(a))])
    times=np.unique(np.linspace(0,len(a)-1,min(10,len(a)),dtype=int))
    def expr(idx):
        val=f'{sm[0,idx]:.5f}'
        for j,k in zip(times,times[1:]):
            val+=f'{sm[k,idx]-sm[j,idx]:+.5f}*clip((t-{j/fps})/{(k-j)/fps},0,1)'
        return val
    crop=("crop='min(iw,ih*9/16)':'min(ih,iw*16/9)':"
          f"'clip(iw*({expr(0)})-ow/2,0,iw-ow)':'clip(ih*({expr(1)})-oh/2,0,ih-oh)'")
    print(json.dumps(dict(crop_v=crop,points=[[float(i/fps),*sm[i].round(5)] for i in times]),
                     ensure_ascii=False,indent=2))


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('project',type=Path)
    cli.add_argument('--fps',type=float,default=2)
    cli.add_argument('--span',type=float,default=3)
    cli.add_argument('--track',type=Path)
    cli.add_argument('--point',type=float,nargs=2)
    cli.add_argument('--start',type=float,default=0)
    args=cli.parse_args()
    if not 0<args.fps<=30 or args.span<=0:
        cli.error('无效采样率或区间')
    if args.track:
        if not args.point:
            cli.error('需要 --point x y')
        return track(args.track,args.start,args.span,args.point)
    folder=args.project/'剪辑'
    blocked=runpy.run_path(str(folder/'shots.py')).get('FORBID_AUDIO',())
    records=[]
    for base in ['实拍','录屏']:
        for path in sorted((args.project/'素材'/base).glob('*')):
            if path.suffix.lower() not in ('.mov','.mp4','.mkv','.m4v','.avi','.webm'):
                continue
            print(path.name,flush=True)
            rec=inspect(path,args.fps,args.span,path.stem in blocked,folder)
            rec['folder']=base
            records.append(rec)
    if not records:
        cli.error('没有可分析的实拍或录屏')
    (folder/'素材索引.json').write_text(json.dumps(dict(fps=args.fps,fields=['time','laplacian_var','shift_proxy'],clips=records),ensure_ascii=False), encoding='utf-8')
    refresh(folder)


if __name__=='__main__':
    main()
