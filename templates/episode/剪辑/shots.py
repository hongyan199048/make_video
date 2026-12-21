"""本期镜头和声音配置。每期只改这个文件，改完跑 python3 build.py --plan 核对。"""

TITLE = ''             # 成片文件名前缀，空着就用期名
BGM_GAIN_DB = -4.5     # 按整体约 −19.5 LUFS 的曲子定的，换曲子要重调
FORBID_AUDIO = set()   # 原声不能用的素材（录进了电话、别人说话），写不带后缀的文件名，例如 {'IMG_0001'}
SUB_STYLE = 'F'        # 字幕样式，作者从试选里挑：F 封面同款 G 关键词超大 H 黄色斜条 I 楷体 J 荧光笔
SUB_KEYS = []          # 要强调的词，每条字幕一个，中英文都写，例如 ['到货了', 'is here']
DELOGO = {}            # 录屏里要遮掉的小区域，例如 {'素材/录屏/S3.mp4': (x, y, 宽, 高)}


def V(name):
    return '素材/实拍/%s.mp4' % name     # 扩展名不限：IMG_0001.MOV 也认（按文件名主干找）


# 段：段号 → (段名, 节奏, 这一段讲什么, 英文段名)。段号变化处自动 6 帧淡化，其余硬切
SEGS = {
    1: ('钩子', '快', '先放成品或结果', 'Hook'),
    2: ('过程', '沉浸', '怎么做的', 'How it went'),
    3: ('卡点', '停一下', '哪里没做好', 'What went wrong'),
    4: ('结尾', '慢下来', '下一步，问一个问题', 'Next'),
}

# 镜头表
#   id    镜号；同一镜拆几刀用 -1/-2
#   seg   段号
#   dur   时长（秒）
#   at    这一镜在口播音轨里的起点（秒），录完口播再回填；本镜和下一镜都填了 → 时长 = 下一镜 at − 本镜 at
#   kind  real 实拍/录屏（铺满）｜ chart 图片（铺满 + 推近 4%）｜ split 左右分屏（left/right，入点 left_t0/right_t0）
#   src   real 的素材，V('IMG_0001') 或 '素材/录屏/xxx.mp4'；chart 用 img='图片/xxx.png'
#         （竖版用 xxx_9x16.png，英文版用 xxx_en.png；没有竖版图就从横版中间裁）
#   t0/t1 入出点（秒）：只给 t0 → 原速取够镜长；给 t1 → [t0, t1] 压缩/拉伸填满镜长（快放/慢放）
#   crop_h/crop_v 横版/竖版取景：缩放前先过的 ffmpeg crop 滤镜，可以用 t 跟着主体移；不写就从正中间裁
#   snd   (素材, 起点秒)：这一镜的原声换成别的素材；只有 say=[] 的镜头留原声
#   grade (红, 绿, 蓝 增益, gamma) 逐镜校色，不写就不动
#   nat_db 原声再加减几 dB；mute=True 这一镜静音；duck=[(镜内秒, 音乐降低 dB, 半宽秒)] 动作声前后把音乐压低
#   rings_h/rings_v 黄圈标注：[(镜内开始秒, 结束秒, 起点x, y, 终点x, y, 半径)]，裁切后的像素；不动就写两个相同的点
#   sub_y_h/sub_y_v 这一镜字幕底边的位置（像素），挡住动作时用；fade=False 段首也硬切
#   label (行列表, 黄底关键词) 左上角白卡；label_en 英文版（有 label 就必须有）
#   note  画面说明；sub / sub_en 中英双语字幕，都会上画面（不要字幕就两个都写空字符串 ''）
#   say   要讲的点，给录口播用，不是逐字稿；这一镜不说话、留原声就写 []
SHOTS = [
    dict(id='S1', seg=1, dur=3.0, kind='real', src=V('S1'), t0=0.0,
         note='【待补：第一眼看到的成品或结果】',
         sub='【待补】', say=['【待补】'], sub_en='【待补】'),
    dict(id='S2', seg=2, dur=5.0, kind='real', src=V('S2'), t0=0.0,
         note='【待补：动手做的过程，特写】',
         sub='【待补】', say=[], sub_en='【待补】'),
    dict(id='S3', seg=3, dur=5.0, kind='real', src=V('S3'), t0=0.0,
         note='【待补：出问题的那个地方，特写】',
         sub='【待补】', say=['【待补】'], sub_en='【待补】'),
    dict(id='S4', seg=4, dur=4.0, kind='real', src=V('S4'), t0=0.0,
         note='【待补：收在实拍上，不做纯文字片尾卡】',
         sub='【待补】', say=['【待补】'], sub_en='【待补】'),
]
