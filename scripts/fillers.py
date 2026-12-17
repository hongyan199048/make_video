#!/usr/bin/env python3
"""找口播里剩下的语气词：python3 fillers.py <wav>（要装 faster-whisper，第一次会下载模型）。
initial_prompt 故意塞满语气词，让 whisper 把它们写出来（默认会被省略）。"""
import re
import sys

from faster_whisper import WhisperModel

m = WhisperModel('medium', device='cpu', compute_type='int8')
segs, _ = m.transcribe(sys.argv[1], language='zh', beam_size=5, word_timestamps=True,
                       initial_prompt='嗯，啊，呃，就是说啊，嗯，这个嘛，然后呢，嗯。呃，那个啊。')
F = re.compile(r'^[嗯啊呃额哦唉诶欸呀]+[，。,.！？]*$')
for s in segs:
    print('[%6.2f-%6.2f] %s' % (s.start, s.end, s.text))
    for w in s.words:
        if F.match(w.word.strip()):
            print('   语气词 %6.2f-%6.2f %s' % (w.start, w.end, w.word))
