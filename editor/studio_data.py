"""Read-only project metadata shared by the local site and the offline page."""
from pathlib import Path
import re
import json

PLATFORMS=['小红书','抖音','B站','YouTube','X','TikTok']


def read(path):
    return path.read_text(encoding='utf-8') if path.is_file() and not path.is_symlink() else ''


def summary(project):
    raw=read(project/'文案.md')
    plan=read(project/'节目规划.md')
    done=[int(n) for n in re.findall(r'^- \[[xX]\]\s*([1-6])\b',plan,re.M)]
    return dict(name=project.name,title=(raw or plan or project.name).splitlines()[0].lstrip('# '),
                done=done,ready=(project/'剪辑/分镜.html').is_file())


def section(text,name):
    match=re.search(r'^## +'+re.escape(name)+r'\s*\n(.*?)(?=^## |\Z)',text,re.M|re.S)
    return match[1] if match else ''


def metadata(folder):
    project=folder.parent
    raw=read(project/'文案.md')
    publication=read(project/'发布/发布清单.md')
    copy={}
    for key,name,labels in [('zh','中文版',['标题','简介','话题','署名']),('en','English',['title','description','tags','credit'])]:
        body=section(raw,name)
        def field(label):
            m=re.search('^- '+label+r'[：:] *(.*?)(?=^\S|\Z)',body,re.M|re.S)
            return '\n'.join(s.strip() for s in m[1].strip().splitlines()) if m else ''
        copy[key]=dict(zip(['title','body','tags','credit'],map(field,labels)))
        copy[key]['titles']=[re.split('（[0-9]{1,2}-',line)[0] for line in re.findall(r'^\s*[ABC]\.\s+(.+)',body,re.M)]
    releases=[]
    for name in PLATFORMS:
        info=section(publication,name)
        files=[f for f in re.findall(r'`([^`]+\.(?:mp4|png|jpg))`',info,re.I)
               if Path(f).name==f and (project/'发布'/f).is_file()]
        links=re.findall(r'https?://[^\s）]+',info)
        status='已发布' if re.search('☑.*(?:已上传|已发布)',info) else '曾推草稿' if '☑' in info and '草稿' in info else '待记录'
        releases.append(dict(name=name,files=files,info=info,status=status,link=links[0] if links and status=='已发布' else ''))
    return dict(summary(project),copy=copy,releases=releases,plan=read(project/'节目规划.md'),
                retrospective=read(project/'复盘.md'),raw=raw)


def enrich(folder,review):
    path=folder/'工作台'/review['version']/'分析.json'
    if path.is_file():
        meta=json.loads(path.read_text(encoding='utf-8'))
        if meta['stamp']==review['stamp']:
            review['studio']=meta
    review['reports']=[line for name in ('report.md','report_EN.md')
                       for line in read(folder/'审片'/review['version']/name).splitlines()
                       if line.startswith(('- 横版：','- 竖版：'))]
