---
name: xhs-check
description: 为 AI 与科技类视频在小红书、抖音、视频号、B 站、YouTube 和 X 发布前做预检，给出风险时间码、最小改法和置信度，并在发后登记数据、用自己的账号校准规则。用户要求发前检查、排查限流、诊断无通知低播或疑似静默限流、对比过往平均播放量或回灌发布数据时使用。不用于剪辑、写稿、做封面或直接发布。
license: MIT
compatibility: 快检、校准和 init 只用 Python 3.10+ 标准库，可跨平台；画面动态度需要 ffmpeg 和 ffprobe；内置画面与封面 OCR 需要 macOS、swiftc 和 Vision，其他系统可导入外部 OCR 结果。只在 macOS 实测。
metadata:
  version: "0.11.0"
---

# xhs-check

先用脚本取证，再由 AI 对照规则和上下文给出结论。脚本的 PASS、WARN、BLOCK 只说明当前材料触发了哪些条件，不能预言分发结果。以下命令在 Skill 目录执行，Windows 把 `python3` 换成 `py -3`。

## 数据放在哪里

引擎目录只读。规则包 `rules/rules.json` 运行时不改写，升级 Skill 不会丢数据。个人数据全部在个人数据空间，默认是 `~/.xhs-check/`，可用 `--data-dir` 或环境变量 `XHS_CHECK_HOME` 改到别处：

- `profile.json`：自家品牌、域名、付费档位、禁止外链的平台、补充白名单、播放分档、规则覆盖。
- `cases.jsonl` 与 `corpus/`：发后登记的事件和字幕、OCR 语料。
- `baseline_samples.jsonl`：init 导入的基线字幕索引。
- `calibration/`：校准报告和 `state.json` 统计。
- `proposals/`：本地生成的脱敏规则提案。

## 小红书发后限流诊断

**无违规通知不代表没违规。** 即使笔记通过审核、状态正常，站外商业官网露出等风险仍可能伴随推荐受限。把审核状态与分发异常分开报告。「观看数不足 100，暂时无法分析」和低播都不能单独证明静默限流。

用户说「播放卡住」「没通知怎么会限流」「比平时低多少」时直接走这里，跳过首次配置。取实测观看数和已发布时长，比较同账号、同类笔记在相同发布时长的表现。

~~~bash
python3 scripts/diagnose_throttle.py --views 40 --elapsed-hours 8 --history-views 900,1000,1100 --under-100
~~~

- 时长也可传 `--elapsed-minutes`。收到违规通知加 `--violation-notice`，优先核对通知。`--under-100` 只记录后台提示。
- 手填正常播放列表优先按中位数比较，另报均值及两项占比。仅有均值用 `--baseline-views 1000`，中位数和条数留空。
- 两者都省略就读 `~/.xhs-check/cases.jsonl`，按 `--account`（默认 default）筛选小红书正常分发及旧版正常、爆款代理记录。已登记的当前笔记用 `--exclude-case 事件ID` 排除。每条取最接近当前时长的快照（允许上下浮动 20%）。只有累计播放时单列对比，补问同龄数据。没有基线时不猜。
- 经验阈值见 [规则包](rules/rules.json)。不足 2 小时暂不判定。满 2 小时低于基线 50% 继续观察，达到 50% 视为正常或更高。满 6 小时且不超过 10% 才提示高度疑似静默限流。列表或快照少于 3 条不升级。仅有手填均值时提醒样本量未知。对照非粉曝光和留存排除选题差异。
- 追加 `--video input.mp4 --srt input.srt` 联动复查。对成片全帧 OCR，核对站外产品、域名、定价和购买入口。可单跑 `python3 scripts/preflight_check.py --video input.mp4 --all-frames`，耗时和临时磁盘用量随帧数增长，只有字幕或缺失 video_ocr 时画面未查。
- 优先逐段核对画面和原声字幕，尤其是站外商业官网、左侧 Dock 或底部任务栏的常驻图标、顶部菜单栏和文件列表里的微信来源标签。清理露出并复查全片后，换标题和封面即可当天重发验证，无需等待固定时长。一次实测中，创作者完成这些修改后当天重发，流量恢复正常。多项改动同时发生，无法单独归因，也不能保证每次都恢复。
- 诊断只读，不自动登记、删稿或重发。`--format json` 的 level 单列分发判断，正常返回 0，其余返回 10。联动素材复查取较高退出码，20 仅表示素材触发硬拦截。

## 首次使用

先静默运行 `python3 scripts/setup.py doctor`，看清当前系统能做哪些检查，以及数据空间里有没有 `profile.json`。已有 profile 时直接进入第一步。没有 profile 时，用一条消息问用户 3 个简短问题，并说明可以回复「先跳过，直接检查当前视频」：

1. 平时主要发哪些平台？默认主平台是不是小红书？
2. 有没有自家产品或网站？是否需要在 B 站等平台防止外链导流，或者加入白名单避免误报？
3. 手头有没有 5–10 条历史视频字幕？有的话可以一键建个人基线。

用户选择跳过，或者只回答了一部分，就照常预检当前视频。报告会写明「当前使用参考基线」，自家品牌相关规则列为未启用。用户给了答案后，按答案拼出 init 命令，先预览再写入。没有自家产品，就省略品牌相关参数：

~~~bash
python3 scripts/setup.py init --srt-dir 我的字幕目录 --platform xhs --brand "我的产品名" --domain "mysite\.com" --blocked-platform bilibili --dry-run
~~~

预览结果给用户确认后，去掉 `--dry-run` 再执行。init 按内容哈希去重，重复执行不会重复导入。profile 采用合并写入，不覆盖已有字段。字幕少于 5 条时继续使用参考基线。预检本身不写数据目录。

## 第一步　脚本取证

按实际平台、拟发布时间和使用版本核对输入，平台分开跑：

**小红书视频发前预检必须传 `--video` 对最终成片抽帧做 OCR，禁止只扫 `--srt` 放行。** 即使口播完全没提产品，画面切到带域名和价格、购买、会员或下载入口的站外商业官网，也可能被小红书判定导流并限流。检查 `HB-XHS-SCREEN-OFFSITE-PRODUCT` 的每段命中，剪除切页段、同时遮罩地址栏和商业落地页，或换空白页演示，再扫新版。若 `missing_channels` 包含 `video_ocr`，预检未完成。内置 OCR 不可用时另跑一次 `--ocr-json` 导入同版成片的外部抽帧结果，两个参数互斥。

**运营首次定位可能不全。发前与重发前必须全片排查，不要只改被点名的一处。** 对照最终成片复查以下位置。

- 画面左侧和底部的 Dock 栏或任务栏。即使没有打开或提及站外 App，常驻图标也可能被点名。录屏前在系统设置开启自动隐藏 Dock 栏或任务栏。已有素材可在剪辑软件里裁掉左侧栏、底部任务栏与顶部菜单栏。
- 所有切屏瞬间、窗口侧栏和最近打开的文件列表。检查「微信文件」「企业微信」「飞书文件」等来源标签，改用空白文档或遮罩来源列，导出后再查。

内置 `--video` 在 OCR 帧中约每 3 秒取一个边缘样本，最多 120 张。`CW-XHS-DESKTOP-EDGE` 根据固定位置重复的彩色块提示复核，无法识别具体 App。短片、单色图标、快速切屏可能漏检，外部 OCR 缺少边缘特征时须人工看原片。`CW-XHS-FILE-SOURCE` 只检查视频 OCR 的来源标签与界面图标文字，普通讨论不触发。两项均为 WARN，检测条件来自本地经验，平台审核回执未公布通用阈值。

~~~bash
python3 scripts/preflight_check.py --platform xhs --title "实际标题" --desc "实际正文" --srt input.srt --video input.mp4 --export-review-pack review
~~~

需要查封面并保存证据时，追加 `--cover cover.png --save-ocr frames.json --save-cover-ocr cover.json`。非 macOS 系统给 `--video` 只算画面动态度，画面文字改用 `--ocr-json` 和 `--cover-json` 导入外部 OCR 结果，格式见 [预检结构](references/preflight-result.schema.json)。

- **字幕必须来自最终成片原声**：`--srt` 必须由最终导出视频的音轨直出转写，不要喂人工改过字或脱敏后的字幕文件。小红书机审与薯条审核直接识别成片原声，只改字幕文字、不剪掉或消音原声，脚本无法发现原声残留。
- 商业合作方式用 `--commercial-mode` 声明，默认 `organic`（无商业合作）。走了蒲公英报备传 `pugongying`，品牌方私下合作、没走蒲公英传 `unreported`。不确定时先问用户，不要替用户猜。
- 抽帧默认每 3 秒一张，首尾各 15 秒加密到每秒 2 帧。快速切页加 `--ocr-interval 1`，逐段核对命中首末采样点附近的实际切换边界。看 missing_channels、失败帧和文字置信度，读不清时核对原画面。
- 历史只用同平台、同账号、早于目标的发布。`--publish-at` 传 ISO 时间，缺时区按东八区。
- 派生版传 `--derived-from 母片ID`。同源要看双向：`child_in_parent` 是新版含于母片的比例，`parent_coverage` 是母片被保留的比例，`opening_same_s` 是开头连续相同的秒数。只看第一项，分不出“删掉一半、换了开场”和“几乎没删”。这三项和画面动态 `visual_motion` 只记录，不触发告警。
- 派生版不要加 `--no-ops`。若仍跳过，报告会标 `ops_skipped_for_derived: true` 并至少给 WARN。
- 证据包含未发布素材，只在本地使用。

## 第二步　AI 综合判断

先看全片主线和上下文，再通读 [规则与反例](rules/rules.json) 和取证结果。识别叙述主体、否定和警示、引用、普通界面展示和跨段导流意图。

遇到 WARN、高风险或冲突项时，按 [盲评与置信度标尺](references/semantic-review-rubric.md) 先独立判交易引导、无人值守批量分发和成绩语境，再对照证据。AI 可以补充脚本漏掉的语义线索，但不能单方面解除 hard_block。

- 每条命中都带 `provenance` 和 `confidence_cap_pct`。作者单账号观察和经验启发类规则，在用户自己校准前置信度最高 50%。只有当期核过平台明文（`platform_text`、`platform_policy`）才可到 85%。
- hard_block 判 BLOCK，要分清平台明文和用户声明的禁令。站外交易引导在 YouTube 和 X 降为 context_warn。provisional 项标为「暂定高风险（样本不足 3 题，非已证实平台红线）」。
- **商单、硬广与站外拉新**：小红书 `--commercial-mode unreported` 一律 BLOCK（`HB-XHS-UNREPORTED-SPONSOR`，平台明文政策，置信度上限 85%）：商业推广须走蒲公英报备，未报备私单是平台明文高危红线；改法是先报备，或彻底去掉商业利益和硬广卖点改成纯客观体验。非蒲公英笔记里，只有价格/福利促销与强行动号召同时出现（含画面 OCR），才提示 `CW-XHS-HARD-AD-COMBO`（作者观察，校准前置信度上限 50%）。另外，**无论是否走蒲公英报备**，口播或画面 OCR 同时出现外部 App 免费拉新钩子（邀请码、活动页、推广期免费体验、新用户领积分）与注册/下载/去试试等引导动作时，都会提示 `CW-XHS-OFFSITE-ACQUISITION`（经验启发，校准前置信度上限 50%）：蒲公英报备不豁免站外导流，**计划自费投薯条或商业加热时尤其严格，建议整段剪掉并同步剪掉/消音原声**。只提产品名、GitHub、开源工具，或只说一句「可以免费体验」「快去试试」，不触发组合告警。
- **小红书 AI 竞品提醒**。标题、正文、标签、字幕或画面 OCR 只要出现豆包（含豆包工作、办公、工作台、爱学）、千问（含通义千问）、腾讯元宝、Qoder、WorkBuddy、CodeBuddy、AI Buddy 等指定产品，`organic` 和 `unreported` 都必须向用户报告 `CW-XHS-AI-COMPETITOR-UNREPORTED`（WARN）。模型名白名单不抵消这条提醒。仅 `--commercial-mode pugongying` 豁免本条。商单请走蒲公英线上合作，非合作内容可改称「国产语音或办公 AI 工具」，同步修改原声和字幕，裁剪或遮盖画面里的产品名。此为作者声明的复核策略，不能据此认定违规或限流。
- **克制告警**。除上述竞品提醒外，只对有明确「行动 + 对象 + 去向」或实证支撑的风险提改动。国内外模型名、开发地址、终端日志、普通平台名和自媒体经历，没有导流指令时一律放行，也不要改成缩写。置信度 ≤25% 且有正常反例的弱观察，不列为必改项。原则和证据强度见 [经验原则](references/principles.md)。
- 按 [报告模板](references/report-template.md) 交付：时间、原话或画面、风险解释、最省事的改法、置信度及一句依据。报告里写明证据来源，不把作者账号经验说成平台铁律。

## 小红书发后发现错误怎么办

- 错一个字幕、读错一个字，优先在评论区勘误。
- 涉及严重隐私泄露或关键事实错误时，立即下架修正。

## 发布后登记

小红书预检只读个人 `cases.jsonl`。实际发布后用 `add` 登记 `--published-at`、`--title` 和 `--cover`，删稿后保留该事件。登记封面文件的 SHA-256，不存原图或路径。反复检查未发草稿不会留下发布记录。

重发间隔、标题相似、封面复用和短时发稿数量均不触发提醒。若字幕与已有分发异常记录的素材高度重合，提示复核原片和本次改动。仅凭同源无法判断限流原因。

一次发布对应一个 event_id。同一文件重发沿用 asset_id，同题重剪或拆条沿用 topic，派生版加 `--derived-from`。只填有证据的值。

~~~bash
python3 scripts/record_outcome.py add --id event-a --topic topic-a --platform xhs --title "实际标题" \
  --published-at "2026-01-01T18:00:00+08:00" --cover cover.png --publish-method manual --srt input.srt --ocr-json frames.json
python3 scripts/record_outcome.py add --id event-a --note-id note-a --receipt-verified --distribution followers_only \
  --impressions-24h 68 --ctr 0.06 --retention-5s 0.3 --views 9
~~~

1. 审核轴：登记原始审核码、通知原文、可见性和回执。没有核实的保持未知。
2. 分发轴：几乎只有粉丝触达记为 followers_only。有非粉触达但同龄曝光明显偏低记为 low_exposure。两者不能混用。缺同龄基线时记 unknown，并加 `--creator-observed-throttled`。
3. 内容轴：记录观看、CTR、5 秒留存、人均观看时长和互动。多时点快照、流量来源、留存曲线和改题等操作，用 `--snapshot`、`--traffic-sources`、`--retention-curve`、`--op-type` 追加。
4. 播放分档只读 profile 的 `status_thresholds`。没有配置时，不按播放量猜状态。

## 回灌与校准

~~~bash
python3 scripts/record_outcome.py import-snapshot --file snapshot.json --platform xhs --dry-run
python3 scripts/record_outcome.py recalibrate --platform xhs --apply-metrics
~~~

- 快照先 dry-run 看待核项，确认后再写入。优先按笔记 ID 匹配，标题冲突时保留原记录。
- 校准只写个人数据空间的 `calibration/`，不改规则包。主表只用有回执、有发布时间的每题首个版本。
- 独立异常选题少于 3 个或任一分母为空时，冻结建议。候选词只供人工观察，避免多重检验造成过拟合。

## 发现新线索时请用户决定是否贡献

复盘或 recalibrate 中，发现 rules.json 尚未覆盖的新限流线索或强反例时，主动问用户一句：是否愿意把脱敏后的规则提案贡献回公共仓库。用户同意后，把线索概括成抽象的触发结构，再生成本地提案：

~~~bash
python3 scripts/record_outcome.py propose-rule --rule-id CW-EXAMPLE-SIGNAL --title "一句话描述" --platforms xhs --scope subtitle \
  --pattern "抽象触发正则" --observation "概括描述，不贴原句" --throttled-topics 3 --ok-topics 20
~~~

脚本会自动拦截以下内容：标题、事件或笔记 ID、账号、本机路径、链接、具体播放数字、自家品牌、与个人字幕重合 ≥12 字的原句，以及过长的整句模式。检查不通过就不生成文件。提案只写在 `proposals/`，不会上传。必须把提案原文交给用户确认脱敏内容，并获得明确授权后，才能引导或代为提交 PR。用户拒绝或没有回应时，不外传任何内容。

## 接口和验证

`--format json` 输出 [预检结构](references/preflight-result.schema.json)，[事件结构](references/publication-event.schema.json) 定义三轴。退出码：0 为 PASS，10 为 WARN 需人复核，20 为 BLOCK 停下，2 为参数错误，3 为运行失败。修改后运行 `python3 -m unittest discover -s tests`。
