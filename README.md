# 视频学习笔记自动生成工具

把 **抖音 / 小红书 / B站** 的视频链接丢进来，自动产出可复习的 Markdown 学习笔记：

- 带时间戳的章节要点、老师原话、公式与代码（B站时间戳可点击跳转）
- 关键画面截图（场景检测 + 去重 + OCR 画面文字）
- 术语表、易错点、行动清单、自测题、Mermaid 思维导图
- **一键导出 Word / PDF**（网页按钮或 `vn export`），排版含目录、截图、表格与页码
- 本地网页界面 + 命令行双形态，笔记可直接用 Obsidian 打开

> 仅用于个人学习整理，请勿二次传播；内容版权归原作者所有。

📦 **下载**：[GitHub Release 下载](https://github.com/hudashuai36493729/video-notes/releases/latest)

---

## 1. 环境要求

| 项 | 要求 |
|---|---|
| 系统 | Windows 10/11（脚本按 PowerShell 编写；核心逻辑跨平台） |
| Python | **3.12**（不要用 3.13+：`av` / `onnxruntime` 尚无对应轮子） |
| ffmpeg | **未随仓库分发**（体积大，已加入 `.gitignore`）；按下方第 2 节的命令首次下载到 `tools\ffmpeg\` 即可，无需装到 PATH |
| 浏览器 | Microsoft Edge（Playwright 兜底与扫码登录复用系统 Edge） |
| 网络 | 能访问 B站 / 抖音 / 小红书 / `api.deepseek.com` / `api.siliconflow.cn` |

## 2. 安装

```powershell
git clone https://github.com/hudashuai36493729/video-notes.git
cd video-notes
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install -e ".[dev]"
```

首次使用前先下载 ffmpeg（之后的运行不需要重复下载；若丢失也可用同一命令重新下载）：

```powershell
curl.exe -L -o tools\ffmpeg.zip "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
Expand-Archive tools\ffmpeg.zip -DestinationPath tools\ffmpeg -Force
```

## 3. 配置

复制 `.env.example` 为 `.env`，填入两个 Key（也可以直接运行交互式配置）：

```powershell
vn setup
```

| 变量 | 用途 | 获取方式 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 生成笔记（结构化 JSON） | <https://platform.deepseek.com/> → API keys → 创建 |
| `SILICONFLOW_API_KEY` | 语音转写（SenseVoiceSmall，当前免费） | <https://siliconflow.cn/>，**需实名认证** |

可选：

```ini
DEEPSEEK_MODEL=deepseek-chat
SILICONFLOW_BASE_URL=https://api.siliconflow.cn/v1
ASR_MODEL=FunAudioLLM/SenseVoiceSmall
VN_PORT=8765
VN_MAX_DURATION=10800      # 单条视频最长 3 小时
VN_MAX_FRAMES=40           # 最多抽 40 帧
VN_ENABLE_OCR=true
```

## 4. 使用

### 4.1 日常使用：双击启动网页

1. 双击 **`启动网页.bat`**：自动打开浏览器并进入 http://127.0.0.1:8765
2. 粘贴视频链接 → 生成笔记 → 在笔记页下载 Word / PDF
3. 用完关掉那个黑色窗口即停止服务；或双击 **`停止网页.bat`** 在后台停止

说明：服务已在运行时，`启动网页.bat` 只会打开页面、不会重复启动；端口被别的程序占用时会给出提示。电脑重启后服务不会自动恢复，重新双击一次即可。

### 4.2 命令行

```powershell
# 环境体检（Python / ffmpeg / Edge / 密钥 / 网络 / 磁盘 / 数据库）
vn doctor

# 生成笔记（支持整段分享文案）
vn note "https://www.bilibili.com/video/BVxxxxxxxxxx"
vn note "7.89 复制打开抖音，看看【某某】https://v.douyin.com/xxxx/"

# 需要登录态的平台（小红书几乎必须，抖音可选，B站可拿 1080P/字幕）
vn login xhs
vn login douyin
vn login bilibili

# 本地文件（也可把视频放进 input\ 目录）
vn note "input\课程.mp4"

# 只验证链接能否下载（不消耗 API 额度）
vn probe "https://v.douyin.com/xxxx/"

# 本地网页界面
vn serve            # http://127.0.0.1:8765

# 已生成的笔记
vn list

# 导出 Word / PDF（笔记 ID 从 vn list 里取；也可在网页笔记页点按钮）
vn export 5d79c6d09a48                  # 同时导出 docx + pdf
vn export 5d79c6d09a48 --format pdf     # 只导出 PDF
vn export 5d79c6d09a48 --out D:\笔记\   # 指定输出目录
```

常用参数：`--force` 忽略缓存重新下载生成，`--no-ocr` 跳过画面文字识别（更快），`--quiet` 只输出路径。

## 5. 各平台现状（本机实测，2026-11）

| 平台 | 成功率 | 说明 |
|---|---|---|
| B站 | 高 | 官方 API 免登录可下 480P；Cookies 可拿 1080P 与 CC/AI 字幕（有字幕时不走 ASR，更准更快） |
| 抖音 | 中 | 需要"新鲜游客 Cookie"：工具会自动访问首页获取 `ttwid` / `s_v_web_id` 后交给 yt-dlp；仍失败时用 `vn login douyin` 扫码 |
| 小红书 | 中 | 已实测联调：**必须使用 App/网页分享的完整链接（含有效 `xsec_token`）**，只有笔记 ID 会返回 404；链接过期时重新分享即可。需要登录态的内容可先 `vn login xhs` |

兜底顺序：平台官方接口/yt-dlp → 游客 Cookie 重试 → Playwright 浏览器抓流 → 手动下载放 `input\`。

## 6. 输出结构

```
output\
├─ bilibili\
│  ├─ BV1xxxxxxxxx-三分钟学会装环境.md
│  ├─ BV1xxxxxxxxx.json                 # 结构化数据（导出 Word/PDF 用）
│  ├─ exports\BV1xxxxxxxxx-三分钟学会装环境.docx / .pdf
│  └─ assets\BV1xxxxxxxxx\frame_00000012000.jpg
├─ douyin\...
└─ xhs\...
```

笔记 Markdown 含 YAML front-matter（Obsidian 可直接识别）、目录、时间轴、图注、术语表、折叠自测题、Mermaid 思维导图。

中间产物留在 `cache\<platform>\<video_id>\`（`video.mp4`、`audio.wav`、`transcript.json`、`frames\`、`note.json`），重跑或调参时可直接复用；缓存超过 5GB 会按访问时间自动清理。

## 7. 验收记录（本机实测 2026-11-26）

| 用例 | 结果 |
|---|---|
| B站 6 分钟（罗翔说刑法） | 首次 **134.6s**（下载 361s 视频 + 9 段转写 + 40 帧 OCR + DeepSeek 成稿）；转写缓存复用后 **43.5s**；产出 4 小节 / 3 张截图 / 5 道自测题，成本 **¥0.02** |
| B站 7 分 41 秒（Python 安装教程） | 首次 **105.2s**（11 段转写 + 22 帧 OCR），成本 **¥0.021**；产出 4 小节 / 3 张截图 / 5 道自测题 |
| 小红书 9 分 04 秒（GTA6 彩蛋解析） | 下载 131.5MB 用 **27.7s**，端到端 **89s**，成本 **¥0.024**；产出 4 小节 / 3 张截图 / 5 道自测题 |
| 抖音 20 秒 | **29.4s**，1 小节 / 2 张截图 / 4 道自测题，成本 **¥0.008** |
| 同一链接二次运行 | 命中已有笔记，**< 1s** 返回 |
| Web 端 | 任务队列、进度、笔记页、图片路由均实测 200 |
| 导出 | XHS 笔记 → DOCX 396KB / PDF 723KB（6 页，含目录、3 张截图、术语表、页码）；B站笔记 PDF 510~613KB |
| 测试 | `pytest` **91 项全绿**（44s，含真 ffmpeg/OCR 的离线端到端与 mock 供应商的 HTTP 级端到端） |

样例笔记：
- `output\bilibili\BV1WVfcYFEiX-侮辱骨灰是否犯罪：从尸体到骨灰的刑法解释.md`
- `output\bilibili\BV13dyBzsEtv-Python与PyCharm安装激活全指南.md`
- `output\xhs\6b02e8d2000000002903c470-GTA6-自我意识NPC彩蛋解析.md`
- `output\douyin\6961737553342991651-杨超越夏日环游歌词笔记.md`

（B站时间戳可点击跳转、截图带图注、含术语表/易错点/自测题/思维导图）

三平台均已用真实链接验证：B站（社区课程/科普）、抖音（短视频）、小红书（分享链接）。小红书需使用带 `xsec_token` 的完整分享链接，或先 `vn login xhs` 建立登录态。

## 8. 常见错误码

| 错误码 | 含义 | 处理 |
|---|---|---|
| `E_CONFIG` | 缺少 API Key | 检查 `.env` |
| `E_UNSUPPORTED_URL` | 不支持的链接 | 仅支持 B站/小红书/抖音 |
| `E_AUTH_REQUIRED` / `E_AUTH_EXPIRED` | 需要登录 / 登录过期 | `vn login <platform>` |
| `E_RESOLVE` | 链接解析失败（含笔记失效） | 重新从 App 复制新鲜链接 |
| `E_RATE_LIMIT` | 接口限流 | 稍后重试，或调低 `VN_ASR_CONCURRENCY` |
| `E_DOWNLOAD` | 下载失败 | 重跑；或手动下载放 `input\` |
| `E_ASR` | 转写失败/无语音 | 确认有配音；纯音乐视频只能出画面笔记 |
| `E_LLM` | 成稿失败 | 检查 DeepSeek 余额与网络 |
| `E_TOO_LONG` | 超长/超大 | 默认上限 3 小时、1GB |
| `E_DISK` | 磁盘不足 | 清理 `cache\` |

日志：`logs\app.log`。

## 9. 开发

```powershell
pytest                 # 单元 + 离线集成测试（91 项，默认不跑 live）
pytest -m live         # 真实网络端到端（需要 .env 密钥）
```

测试分层：

| 文件 | 覆盖内容 |
|---|---|
| `test_normalize.py` | 分享文案/短链/BV/av/note_id 解析 |
| `test_bilibili.py` | B站 view/playurl/字幕接口（respx 录制响应）与错误码 |
| `test_asr.py` | SenseVoice 分窗、并发合并、401/空结果 |
| `test_llm.py` / `test_llm_client.py` | JSON 解析、response_format 回退、token 计费 |
| `test_chunker.py` / `test_merge.py` / `test_render.py` | 分块、去重合并、Markdown 渲染 |
| `test_frames.py` / `test_window.py` / `test_cookies.py` | 抽帧规划、静音切窗、Cookie 格式 |
| `test_web_api.py` | 任务队列生命周期、笔记页与媒体路由、路径穿越防护、中断任务回收、导出接口 |
| `test_e2e_offline.py` | 真实视频 + 真 ffmpeg/OCR，桩 ASR/LLM 跑完整流水线 |
| `test_pipeline_http.py` | 起本地 mock 供应商，走真实 httpx/openai SDK 验证 multipart 上传、`/v1/chat/completions`、JSON 模式与配图落盘 |
| `test_export.py` | Word 结构（标题/表格/图片）与 PDF 头、缓存复用、缺少结构化数据时的报错 |

代码结构：

```
src/video_notes/
├─ cli.py                 # note / login / serve / probe / list / doctor
├─ config.py models.py errors.py
├─ download\              # normalize / bilibili / ytdlp / playwright / cookies / bootstrap
├─ media\                 # ffmpeg 封装、关键帧规划与抽取
├─ asr\                   # SenseVoice 云端转写、窗口切分、字幕解析
├─ ocr\                   # RapidOCR
├─ notes\                 # 分块、提示词、LLM、合并、渲染、流水线
├─ storage\               # SQLite + 缓存 LRU
└─ web\                   # FastAPI + 模板 + 静态资源（无 CDN 依赖）
```

## 10. 合规说明

- 只处理用户有权访问的公开内容，不绕过付费墙与会员限制；
- Cookie 仅存本机 `cookies\`（已 gitignore），不会上传；
- 视频缓存仅用于本地转写，笔记保留原作者与来源链接；
- 请遵守各平台用户协议，不要批量抓取或二次分发。
