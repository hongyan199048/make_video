"""Shared shell for the exporter and projects that only have planning documents."""
import html
from pathlib import Path
from workspace import panels
from studio_data import metadata


def ui(name):
    return Path(__file__).with_name(name).read_text(encoding='utf-8')


def layout(folder,title,content,count=0,duration='—',vo=False):
    e=html.escape
    tabs=dict(home='总览',zh='文案分镜',sh='拍摄清单',media='素材库',sb='创意试选',cv='封面标题',
              caption='字幕校对',review='审片',check='质检',release='发布',stats='复盘')
    navigation=''.join(f'<button data-p="{k}">{v}</button>' for k,v in tabs.items())
    page = f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)} · 视频制作工作台</title>
<style id="controls">{ui('controls.css')}</style>
<style>{ui('workspace.css')}
{ui('options.css')}
{ui('studio.css')}</style>
<template id="review-style"><style>{ui('review.css')}</style></template>
</head><body class="p-home">
<header class="mast"><div class="wrap">
<div class="brand"><svg width="34" height="34" viewBox="0 0 36 36" fill="none" aria-hidden="true"><rect width="36" height="36" rx="9" fill="var(--yellow)"/><path d="M7 17h22v9q0 2-2 2H9q-2 0-2-2zM6 12l21-5 1 5-21 5z" fill="currentColor"/><path d="M11 11l4 4m3-6 4 4" stroke="var(--yellow)" stroke-width="2"/><path d="M16 19.5v6l5-3z" fill="var(--yellow)"/></svg>视频制作工作台</div>
<h1>{e(title)}</h1>
<div class="meta"><small id="sync-state" role="status"></small><button id="project-switch">切换项目</button><span data-icon="film">{count} 镜</span><span data-icon="clock">{duration}</span><span data-icon="sound">{'口播' if vo else '无口播'}</span></div>
</div></header>
<nav aria-label="本期工作区"><div class="wrap tabs">
{navigation}</div></nav>
<main class="wrap">
<div class="page" id="p-home"></div>
<div class="page" id="p-caption" hidden></div>
<div class="page" id="p-check" hidden></div>
<div class="page" id="p-release" hidden></div>
<div class="page" id="p-stats" hidden></div>
<div class="language group" id="lang" hidden><button data-lang="zh">中文</button><button data-lang="en">English</button></div>
{content}
<div class="page" id="p-media" hidden>
<div class="heading"><h2>素材索引</h2><small id="count-clips"></small><small class="privacy">本机私用 · 原片缩略图未经隐私检查</small></div>
<div id="media-tools" class="flex">
<input id="find" type="search" aria-label="搜索素材" placeholder="搜索文件名或镜号">
<select id="usage" aria-label="筛选素材"><option value="">全部素材</option><option value="yes">分镜已用</option><option value="no">备用素材</option></select>

</div>
<p id="no-results" hidden>没有匹配的素材，试试其他文件名或镜号。</p>
<div id="catalog"></div></div>
<div class="page" id="p-review" hidden><p id="review-msg"></p><div id="players"></div></div>
</main>
{panels(folder)}
<script>
{ui('studio.js')}
{ui('editing.js')}
{ui('review-panel.js')}
{ui('options.js')}
{ui('workspace.js')}
</script>
</body></html>'''
    return page


def planning(project):
    folder=project/'剪辑'
    meta=metadata(folder)
    items={'zh':meta['raw'],'en':meta['copy']['en']['body'],'sh':meta['plan'],'cv':'本期还没有封面预览。','sb':''}
    content=''.join(f'<div class="page" id="p-{k}" hidden><pre class="doc">{html.escape(text or "尚未准备")}</pre></div>'
                    for k,text in items.items() if k!='sb')+'<div class="page" id="p-sb" hidden></div>'
    return layout(folder,meta['title'],content)
