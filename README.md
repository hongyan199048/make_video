# make-video

一个 Claude Code skill：陪你从一句主题做到能发布的视频。适合一个人做东西、拍过程、发多个平台的人。

你负责定主题、拍素材、拍板和上传。Claude 负责问问题、写脚本和中英文案、剪片、做封面、出发布清单、复盘。一共 6 个阶段，每个阶段都等你说「可以」才往下走。

一期做完，你会拿到四条成片（国内横版和竖版、海外横版和竖版，中英双语字幕），各平台的封面，以及能直接粘贴的标题和正文。

过程都在一个本机网页「视频制作工作台」里看：分镜、素材库、字幕和配乐试选、逐帧审片写意见、质检、发布记录、复盘数据。

## 安装

1. 下载到 Claude Code 的 skill 目录：

   ```bash
   git clone https://github.com/hongyan199048/make_video.git ~/.claude/skills/make-video
   ```

   不用 git 就下载压缩包，解压后把文件夹改名为 `make-video`，放到 `~/.claude/skills/` 下面。路径要正好是 `~/.claude/skills/make-video/SKILL.md`。
2. 装好这些：

   | 要什么 | 怎么装 |
   |---|---|
   | Python 3.10 以上 | Mac、Linux 一般自带 |
   | Python 包 | `python3 -m pip install pillow numpy opencv-python flask` |
   | ffmpeg，带 libass 和 libfreetype | Ubuntu：`sudo apt install ffmpeg`。Mac 用 Homebrew 装；自检说缺滤镜，就换功能完整的版本 |

3. 重开 Claude Code，输入 `/make-video`，或者直接说「做一期视频」。第一次会问你工作目录放哪、账号叫什么，然后自动建好。

## 更新

在 `~/.claude/skills/make-video` 里跑 `git pull`。你的东西都在工作目录里，不受影响。12 月 21 日之前建的项目会继续用它自己的剪辑脚本，新项目才用新引擎和完整的工作台。

## 可选

- **要录口播**才装：`python3 -m pip install faster-whisper`，用来把录音转成字幕，第一次会下载模型。
- **去 AI 味**：装了 [humanizer-zh](https://github.com/op7418/Humanizer-zh)（中文）和 [humanizer](https://github.com/blader/humanizer)（英文）会自动用上，不装也能跑。

## 先知道这些

- 只在 Ubuntu 22.04 上完整跑过。Mac 和 Windows 没测过，字体和路径已经按通用写法处理。
- 手机拍的 HDR 视频颜色会发灰，拍之前关掉 HDR。
- 动效只有黄圈标注，局部推进可以试看；箭头、尺寸标注还没做进去。
- 工作台只监听 `127.0.0.1`，别的设备打不开。
- 发布前的审核是风险提示，通过了不等于不限流。
- 复盘要你自己截后台的图，它不会登录或抓取你的账号。
- 你的文案、素材、禁写词都在工作目录里，不在这个文件夹里。想把 skill 转给别人，只发这个文件夹。

## 用到的开源项目

- `xhs-check/`：[oil-oil/xhs-check](https://github.com/oil-oil/xhs-check)，MIT，许可文件在目录里。
- 字体在 `templates/workspace/字体/`：[Noto Sans SC](https://github.com/notofonts/noto-cjk)、[得意黑](https://github.com/atelier-anchor/smiley-sans)、[霞鹜文楷](https://github.com/lxgw/LxgwWenKai)，都是 SIL OFL 1.1，可商用，许可文件放在一起。

## 许可证

[MIT](LICENSE)，作者 Tim的不务正业。`xhs-check/` 和自带字体不在内，各自按目录里的许可文件。
