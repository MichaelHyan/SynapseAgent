---
name: deepseek-web-search
description: 使用 DeepSeek 官方 Search / Fetch 接口做网页搜索与网页正文抓取。当用户说"搜一下"、"查查最新消息"、"抓取这个网页"、"把网页转成 Markdown"，或需要为 Agent / RAG 提供实时网页内容时触发。
---

# DeepSeek 网页搜索与抓取

两个原始 JSON 接口，Bearer 鉴权，与 DeepSeek 普通 API 同一个 Key。

| API | Endpoint | 用途 |
|---|---|---|
| Search | `POST https://api.deepseek.com/v1/tools/search` | 按 query 搜索，返回结构化结果 |
| Fetch | `POST https://api.deepseek.com/v1/tools/fetch` | 抓单个网页，返回 Markdown 正文 |

## Key 与路径解析

**本 Skill 内所有路径均为相对路径。** 典型项目布局：

```
<项目根>/
├── config/
│   └── config.json              ← API_KEY 在这里
└── skills/
    └── deepseek网页搜索.md      ← 本文件
```

因此配置文件相对本文件是 `../config/config.json`。

取 Key 的**优先级**（从高到低）：

1. **用户在本轮对话中显式给出的地址**（项目根目录、config 文件路径、或 Key 本身）—— 优先用这个
2. 环境变量 `$env:DEEPSEEK_API_KEY`
3. 相对本 Skill 文件目录：`../config/config.json`
4. 从当前工作目录逐级向上查找 `config/config.json`

### 通用解析函数（推荐直接复制）

```powershell
function Get-DeepSeekKey {
    param([string]$ConfigPath)   # 可选：用户给出的项目地址或配置文件地址

    # ① 用户指定
    if ($ConfigPath) {
        if (Test-Path $ConfigPath -PathType Container) {
            $ConfigPath = Join-Path $ConfigPath "config/config.json"
        }
        if (Test-Path $ConfigPath) {
            return (Get-Content $ConfigPath -Raw | ConvertFrom-Json).API_KEY
        }
        Write-Warning "指定的配置路径无效: $ConfigPath，继续回退查找"
    }

    # ② 环境变量
    if ($env:DEEPSEEK_API_KEY) { return $env:DEEPSEEK_API_KEY }

    # ③ 相对 Skill 目录（仅在 .ps1 脚本中 $PSScriptRoot 有效）
    if ($PSScriptRoot) {
        $p = Join-Path $PSScriptRoot "../config/config.json"
        if (Test-Path $p) { return (Get-Content $p -Raw | ConvertFrom-Json).API_KEY }
    }

    # ④ 当前目录逐级向上
    $dir = Get-Location
    while ($dir) {
        $p = Join-Path $dir "config/config.json"
        if (Test-Path $p) { return (Get-Content $p -Raw | ConvertFrom-Json).API_KEY }
        $dir = Split-Path $dir -Parent
    }

    throw "找不到 DeepSeek API Key：请设置 DEEPSEEK_API_KEY，或传入 config.json 路径"
}
```

> 在交互式终端里 `$PSScriptRoot` 为空，此时靠 ① 显式路径或 ④ 向上查找即可；写成 `.ps1` 脚本则 ③ 自动生效。

## 快速开始

### 1. Search

```powershell
$key = Get-DeepSeekKey                      # 或 Get-DeepSeekKey "D:/some/project"
$enc = New-Object System.Text.UTF8Encoding($false)
$body = [IO.Path]::GetTempFileName()
$out  = [IO.Path]::GetTempFileName()
[IO.File]::WriteAllText($body, '{"query":"DeepSeek 模型 发布","count":5,"need_content":false}', $enc)

$code = curl.exe -s -o $out -w "%{http_code}" -X POST "https://api.deepseek.com/v1/tools/search" `
  -H "Authorization: Bearer $key" -H "Content-Type: application/json" --data-binary "@$body"

$json = [IO.File]::ReadAllText($out, [Text.Encoding]::UTF8) | ConvertFrom-Json
if ($code -eq 200) {
  $json.results | ForEach-Object { "- [$($_.rerank_score)] $($_.title)"; "  $($_.url)"; "  $($_.summary)" }
} else { $json.error.message }
Remove-Item $body,$out
```

### 2. Fetch

```powershell
$key = Get-DeepSeekKey
$enc = New-Object System.Text.UTF8Encoding($false)
$body = [IO.Path]::GetTempFileName()
$out  = [IO.Path]::GetTempFileName()
[IO.File]::WriteAllText($body, '{"url":"https://example.com/article"}', $enc)

$code = curl.exe -s -o $out -w "%{http_code}" -X POST "https://api.deepseek.com/v1/tools/fetch" `
  -H "Authorization: Bearer $key" -H "Content-Type: application/json" --data-binary "@$body"

$page = [IO.File]::ReadAllText($out, [Text.Encoding]::UTF8) | ConvertFrom-Json
if ($code -eq 200) { $page.title; $page.content } else { $page.error.message }
Remove-Item $body,$out
```

### 3. 纯 bash / Git Bash 版

```bash
# 相对项目根运行；也可 export DEEPSEEK_API_KEY 覆盖
KEY=$(python -c "import json;print(json.load(open('config/config.json'))['API_KEY'])")

curl -s -X POST https://api.deepseek.com/v1/tools/search \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  --data-binary '{"query":"DeepSeek 模型","count":5}'
```

## 参数

### Search 请求

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `query` | string | 是 | - | 搜索词，1~128 字符，不能全空白，支持搜索语法 |
| `count` | integer | 否 | 10 | 返回条数 1~50 |
| `ori_question` | string | 否 | - | 触发搜索的用户原始问题，帮助理解搜索意图 |
| `localization` | string | 否 | "" | 用于本地化排序的 IP 地址 |
| `need_content` | boolean | 否 | false | 是否在 `content` 返回网页正文 |

未知字段会被忽略。

### Search 搜索语法

| 操作符 | 示例 | 说明 |
|---|---|---|
| `site:` | `DeepSeek site:github.com` | 限站点，多个用空格 + `OR` |
| `-site:` | `DeepSeek -site:example.com` | 排除站点 |
| `-` | `DeepSeek -广告` | 排除含该词的网页 |
| `-"..."` | `DeepSeek -"release notes"` | 排除含该短语的网页 |
| `"..."` | `DeepSeek "精确短语"` | 精确匹配短语 |
| `lang:` | `DeepSeek lang:zh,en` | 限语言，逗号分隔 |
| `after:` | `DeepSeek after:2025-01-01` | 限发布日期之后 |
| `before:` | `DeepSeek before:2026-06-01` | 限发布日期之前 |

可组合：`"query": "DeepSeek 模型 site:github.com OR site:huggingface.co lang:zh after:2025"`

### Search 响应 `results[]`

| 字段 | 类型 | 说明 |
|---|---|---|
| `rerank_score` | number | 0~3 分，≥1.5 为优质结果，用它排序/过滤 |
| `title` | string | 标题 |
| `url` | string | 链接 |
| `snippet` | string | 短摘要 100~200 字符，适合展示 |
| `summary` | string | 长摘要 600~800 字符，适合喂给模型 |
| `content` | string | 正文，`need_content:false` 时为空串 |
| `site_name` / `site_icon` | string/null | 站点信息 |
| `date` | string/null | UTC RFC 3339 发布时间 |
| `authority` | integer | 0~4 权威性，`-1` 未知，≥3 极权威 |

### Fetch 请求 / 响应

请求仅 `url`（≤8192 字符，必须含 host 的 http/https，不能带用户名密码）。

响应：`{"title": "...", "content": "# Markdown 正文"}`。

## 选型判断

- **只想要链接和摘要** → Search，`need_content:false`（默认），省流量
- **要给模型读的长摘要** → Search + 读 `summary` 字段
- **已知确切网址，要全文** → Fetch
- **搜索后要某一条的全文** → Search 拿 url，再 Fetch 该 url（比 `need_content:true` 更可控）
- **想省一次调用** → Search 带 `need_content:true`，直接拿前几个结果的正文

## 坑（实测踩过）

1. **请求体不能带 UTF-8 BOM**。`Set-Content` 默认写 BOM，服务器报 400 `Request body must be a JSON object`。必须用 `[IO.File]::WriteAllText($path, $json, (New-Object System.Text.UTF8Encoding($false)))`。
2. **PowerShell 里别用 `-d` 直接传含中文的 JSON**，引号和编码都会翻车。一律写临时文件 + `--data-binary "@file"`。
3. **响应中文乱码只是终端显示问题**。用 `curl.exe -o $out` 落地成文件，再 `[IO.File]::ReadAllText($out, [Text.Encoding]::UTF8)` 解析，内容是对的。
4. **`curl` 在 PowerShell 里是 `Invoke-WebRequest` 的别名**，必须写 `curl.exe` 才是真 curl。
5. 读 Key 时不要把它 echo 到日志里，脱敏输出。

## 错误码

| 码 | 含义 | 处理 |
|---|---|---|
| 400 | 请求头/体不合法（含 JSON 格式错） | 检查 JSON、BOM、字段 |
| 401 | Key 缺失或无效 | 检查 Key |
| 402 | 余额不足 | 提示用户充值 |
| 403 | Fetch 被安全策略拒绝 | 换源 |
| 404 | Fetch 拿不到可用正文 | 换源，别重试 |
| 408 / 429 / 5xx | 超时 / 限速 / 服务端 | 等待后重试 |
| 其它 4xx | 请求本身有问题 | 不改请求别重试 |

## 计费与限速

| API | 计费 | QPS |
|---|---|---|
| Search | 每 1000 次成功请求 5 元 | 100 |
| Fetch | 每 1000 次成功请求 5 元 | 25 |

只有 HTTP 200 且产生结果才计费（Search 的 `results` 非空、Fetch 有正文）；失败、无结果、超时不计费。`count` 不影响单价。

## 变更历史

- v1：初版。实测 Search / Fetch 均 200 通过，记录 BOM、引号、编码三个坑。
- v2：配置路径改为相对路径。新增 `Get-DeepSeekKey` 解析函数，优先级：用户显式给出的地址 > `DEEPSEEK_API_KEY` > 相对 Skill 目录 `../config/config.json` > 当前目录向上查找。