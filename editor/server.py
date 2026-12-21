"""视频制作工作台，只在本机打开：python3 server.py 工作目录。页面里的修改只是草稿，不代表通过。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
from threading import Lock
from urllib.parse import quote
from flask import Flask, request, abort, send_file, redirect
from werkzeug.serving import make_server
from layout import planning
from workspace import panels
from studio_data import summary,read
from preview import render
from spelling import unknown_words


def create_app(base,port=8765):
    app=Flask(__name__,static_folder=None)
    app.config['MAX_CONTENT_LENGTH']=16*1024**2
    address=f'127.0.0.1:{port}'
    lock=Lock()
    pool=ThreadPoolExecutor(max_workers=1)
    jobs={}
    token=secrets.token_urlsafe(24)

    def projects():
        return {p.name:p for p in sorted(base.iterdir()) if p.is_dir() and not p.is_symlink()
                and not p.name.startswith('.') and ((p/'文案.md').exists() or (p/'节目规划.md').exists())}

    @app.before_request
    def check():
        if request.host!=address or request.headers.get('Sec-Fetch-Site')=='cross-site' and request.headers.get('Sec-Fetch-Mode')!='navigate':
            abort(403)
        if request.method=='POST' and (request.headers.get('Origin')!='http://'+address or
               request.headers.get('X-Make-Video')!=token or not request.is_json):abort(403)

    @app.after_request
    def protect(response):
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
            'Referrer-Policy':'no-referrer','X-Frame-Options':'DENY','Cross-Origin-Resource-Policy':'same-origin',
            'Content-Security-Policy':"default-src 'self'; img-src 'self' data: blob:; media-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"})
        return response

    def project(key):
        p=projects().get(key)
        if p is None:abort(404)
        return p

    def state(p):
        path=p/'工作台/草稿.json'
        if path.resolve()!=path:abort(403)
        return json.loads(read(path) or '{"rev":0,"fields":{}}')

    @app.get('/')
    def index():
        ps=projects()
        if not ps:return '还没有项目'
        active=next((k for k,p in ps.items() if (p/'剪辑/分镜.html').exists()),next(iter(ps)))
        return redirect('/p/'+quote(active)+'/')

    @app.get('/p/<key>/')
    def page(key):
        p=project(key)
        path=p/'剪辑/分镜.html'
        if path.resolve()!=path:abort(403)
        html=read(path)
        if 'id="sync-state"' not in html:
            html=planning(p)
        else:
            head,tail=html.split('<!--mv:panels-->',1)
            html=head+panels(p/'剪辑',inline=False)+tail.split('<!--mv:end-->',1)[1]
        boot=dict(token=token,projects=[summary(q) for q in projects().values()],**state(p))
        data=json.dumps(boot,ensure_ascii=False).replace('<',r'\u003c')
        return html.replace('</head>',f'<script id="session" type="application/json">{data}</script></head>',1)

    @app.get('/p/<key>/<path:file>')
    def asset(key,file):
        p=project(key)
        parts=Path(file).parts
        if not parts or parts[0] not in ('审片','工作台','素材缩略图','发布','试选','字幕试选'):abort(404)
        path=(p if parts[0]=='发布' else p/'剪辑')/file
        if path.resolve()!=path or path.suffix.lower() not in ('.jpg','.png','.mp4','.wav') or not path.is_file():abort(404)
        return send_file(path,conditional=True)

    @app.post('/p/<key>/save')
    def save(key):
        p=project(key)
        body=request.get_json()
        if not isinstance(body,dict) or not isinstance(body.get('fields'),dict):abort(400)
        with lock:
            old=state(p)
            if old['rev']!=body.get('rev'):return {'error':'页面已过期'},409
            root=p/'工作台'
            root.mkdir(exist_ok=True)
            dest=root/'草稿.json'
            doc=dict(project=key,rev=old['rev']+1,fields=body['fields'])
            tmp=root/(secrets.token_hex(10)+'.tmp')
            with tmp.open('x',encoding='utf-8') as f:json.dump(doc,f,ensure_ascii=False,indent=2,allow_nan=False)
            os.chmod(tmp,0o600)
            tmp.replace(dest)
            return {'rev':doc['rev']}

    @app.post('/p/<key>/spell')
    def spell(key):
        project(key)
        text=request.get_json().get('text')
        if not isinstance(text,str) or len(text)>60000:abort(400)
        return {'words':unknown_words(text)}

    @app.route('/p/<key>/preview',methods=['POST','GET'])
    def preview(key):
        p=project(key)
        if request.method=='GET':return dict(jobs.get(key,{'status':'idle'}))
        payload=request.get_json()
        if not isinstance(payload,dict):abort(400)
        with lock:
            if jobs.get(key,{}).get('status')=='running':return {'error':'已有预览生成中'},409
            job=jobs[key]=dict(status='running',percent=0,version=payload.get('version'),id=secrets.token_hex(6))
        def task():
            try:
                file=render(p,payload,lambda n:job.update(percent=n))
                job.update(status='ready',file=file,percent=100)
            except Exception as exc:
                app.logger.exception('draft render')
                job.update(status='error',error=str(exc)[:160])
        pool.submit(task)
        return dict(job),202

    return app


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace',type=Path,help='工作目录，里面有 项目/')
    parser.add_argument('--port',type=int,default=8765)
    args=parser.parse_args()
    base=args.workspace.expanduser().resolve()/'项目'
    if not base.is_dir():parser.error(f'{base} 不存在，先用 scripts/new.py --workspace 建工作目录')
    server=make_server('127.0.0.1',args.port,create_app(base,args.port),threaded=True)
    print(f'http://127.0.0.1:{args.port}/',flush=True)
    server.serve_forever()
