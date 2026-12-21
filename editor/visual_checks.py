"""Inspect sampled review frames locally. Never store recognized identifiers."""
import re
import cv2
import numpy as np


def inspect(review,manifest,shots):
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        return dict(count=0,issues=[],note='本机未安装 RapidOCR，请人工检查隐私信息。')
    ocr=RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)
    private=re.compile(r'(?:\d[ \-]?){7,}|IMEI|ICCID|序列号|SN[:：]|https?://|[\w.+-]+@[\w.-]+\.[a-z]{2,}',re.I)
    issues=[];count=0
    for item in manifest['files']:
        tag=item['tag']
        if tag not in ('横版','竖版'):continue
        base=review/(tag+'_底片.mp4')
        if not base.exists():continue
        films=[cv2.VideoCapture(str(p)) for p in [base,review/item['file']]]
        try:
            for shot in shots:
                at=(shot['start']+shot['end'])/2
                frames=[]
                for film in films:
                    film.set(cv2.CAP_PROP_POS_FRAMES,round(at*30))
                    ok,frame=film.read()
                    if not ok:raise ValueError('读取质检样帧失败')
                    frames.append(cv2.resize(frame,None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA))
                raw,final=frames
                result,_=ocr(raw)
                count+=1
                def add(text):
                    issues.append(dict(tag=tag,time=round(at,3),text=text))
                if any(private.search(line[1]) for line in result or []):
                    add('OCR 提示可能存在编号或联系方式，请检查底片')
                if not shot.get('sub'):continue
                mask=cv2.absdiff(raw,final).max(axis=2)>78
                y,x=np.where(mask)
                if len(y)<65:
                    add('样帧未检测到明显字幕，核对字幕时间')
                elif (np.percentile(y,99)>len(mask)*(.97 if tag=='横版' else .83)
                      or np.percentile(x,99)>mask.shape[1]*(.97 if tag=='横版' else .91)):
                    add('字幕靠近平台边缘，请复核安全区')
        finally:
            for film in films:film.release()
    return dict(count=count,issues=issues,note=f'本机 RapidOCR 检查了 {count} 张底片，逐镜抽查字幕边界。未保存识别文字。')
