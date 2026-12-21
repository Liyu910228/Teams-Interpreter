# Teams 粤语双向声译

本项目基于 [Sokuji](https://github.com/kizuna-ai-lab/sokuji) 0.55.0。桌面工具和网页扩展二选一，两端独立保存设置。

## 自定义模型

1. 停止声译。Windows 端点「自定义模型」，Chrome 在扩展管理页打开本扩展的「扩展程序选项」。
2. 新建一个有名称的方案。按需为识别、翻译、配音各填地址、模型 ID 和可选的 Bearer Key。地址示例为 `https://example.org/v1` 或 `http://127.0.0.1:8000/v1`，请替换为实际服务。也可填带下表路径的完整 URL。远程仅支持 HTTPS，不接受查询参数或重定向。修改地址会清空该项 Key。
3. 配音需按语言填写服务提供的音色 ID。默认值 alloy 仅作示例，粤语效果取决于所选模型及音色。点「保存并启用」，Chrome 按提示授权目标网站，关闭并重开声译侧边栏。停用方案会恢复内置渠道，删除方案会移除该方案的本地配置，网站权限可在 Chrome 另行管理。
4. 未配置的环节沿用桌面主窗口所选渠道或扩展的百炼渠道，仍需相应凭据。三项全填可不填内置 Key。自定义请求失败不会自动改投其他服务。首次试用请先用非敏感短句检查两端字幕和译音。

仅支持以下 OpenAI 兼容 HTTP POST 协议，模型名可自由填写。私有鉴权、不同请求结构和 WebSocket 协议需要另写适配器。

| 环节 | 路径 | 请求与响应 |
| --- | --- | --- |
| 识别 | `/audio/transcriptions` | multipart 的 model 和 file（16 kHz 单声道 WAV），返回 JSON 的 text，可选 language。约停顿 0.5 秒或连续 12 秒后提交，非逐字流式 |
| 翻译 | `/chat/completions` | JSON 的 model、messages，读取 choices[0].message.content |
| 配音 | `/audio/speech` | JSON 的 model、input、voice、response_format=wav，返回 PCM16 WAV |

识别服务会收到音频，翻译和配音服务会收到相应文字。仅配置可信地址。桌面方案用当前 Windows 用户的 DPAPI 加密保存到 `%LOCALAPPDATA%\SokujiTeams\models.bin`，独立于主窗口记住 Key 的选项。Chrome 自定义方案存入 chrome.storage.local，未另加密。不要共享浏览器配置、密钥文件、日志或会议数据。

## Teams 桌面版 · Windows

解压完整 Windows 包后运行 TeamsVoice.exe。另行从 VB-Audio 官网安装 VB-CABLE 和 Hi-Fi Cable。声译窗口选实体麦克风和耳机，Teams 扬声器选 **Hi-Fi Cable Input**，麦克风选 **CABLE Output**。选粤语或英语译音，确认 Teams 已解除静音。停止声译后将 Teams 切回实体设备。

从仓库根目录用 Windows PowerShell 和 Python 3.12 构建：

```powershell
cd desktop
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest test_desktop test_custom_models
.\.venv\Scripts\python.exe -m PyInstaller --distpath dist/models --workpath build/models TeamsVoice.spec
```

## Teams 网页扩展 · 内置模式

- 使用阿里云百炼北京地域 API Key，保存在当前浏览器配置的 `chrome.storage.local`。
- 使用 `qwen3-asr-flash-realtime` 识别 Teams 标签页中对方的语音和语种。
- 对方说普通话时显示原文字幕。对方说粤语或英语时显示原文和普通话译文，并播放普通话译音。
- 默认双向声译。扩展从实体麦克风接收普通话，把粤语或英语译音送入网页虚拟麦克风，默认关闭原声直通。
- 自定义模型需要额外的网站权限。

## 扩展构建（从仓库根目录开始，建议 Node.js 24）

```powershell
npm install --ignore-scripts
Push-Location extension
npm install
npm run build
Pop-Location
```

构建输出在 `extension/dist`。在 Chrome 或 Edge 的扩展管理页打开“开发者模式”，选择“加载已解压的扩展”，指向该目录。

## 准备 GitHub 发布

在 Git 工作区完成上述两端构建后，从仓库根目录执行 `desktop\.venv\Scripts\python.exe scripts/package_teams.py`。生成的三个 ZIP 位于 release。源码快照包含已跟踪文件的当前内容和未忽略的新文件，不含 Git 历史。脚本检查部分常见凭据格式，发布前仍须人工核对文件列表和配置。首次开源建议将审核后的源码快照解压到新仓库，两个应用包另作 Release 附件。请勿上传个人配置或已泄露的 Key。

## 使用

1. 打开 Teams 网页版并进入会议。
2. 点击扩展图标，打开侧边栏。
3. 首次设置选择双向语音和阿里云百炼，自定义方案也使用此入口。未覆盖全部环节时填入北京地域 API Key。升级时重新加载扩展，刷新 Teams 页面，再打开侧边栏。
4. 在扩展中选择实体麦克风，设置“两者”、普通话 → 粤语，开启“对方听到”和“我听到”，关闭“原声直通”。
5. Teams 网页的麦克风选 Sokuji Virtual Microphone，扬声器选实体耳机。桌面版的 CABLE Output 和 Hi-Fi Cable Input 不用于此模式。请勿同时运行桌面声译。
6. 征得参会人同意后开始声译。虚拟麦克风写入提示仅表示本机写入成功，请确认 Teams 已解除静音。只听对方时，Teams 改选实体麦克风。

在侧边栏的“设置 → 会话组成 → 语音”里可以选择普通话译音的音色，下次开始声译时生效。

## 限制

- 按配置向相应服务发送数据，费用由 Key 所属账号承担。
- 浏览器扩展只能处理 Teams 网页版，不能注入 Teams 原生桌面客户端。
- 原文字幕随识别更新，译文和译音在每句断句后生成。请用实际会议音频确认延迟和回声表现。
- 项目继承 Sokuji 的 AGPL-3.0 许可证，分发修改版时需遵守对应开源义务。
