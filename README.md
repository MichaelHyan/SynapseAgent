# SynapseAgent

> **Think Backward, And Re:Start!**

> **只想快速上手？** 请看简明版文档：[README_short.md](README_short.md)（仅含安装与基础设置）

> **插件开发须知** 插件文档文档：[README_for_addon.md](README_for_addon.md)

![](logo.png)

SynapseAgent 是一个**节点式对话管理**的 Agent 型 AI 助手，让 AI 不仅仅是聊天，而是真正能**操作文件、执行命令、访问网络**的工作伙伴。 

它借鉴 Git 分支思想，允许你在任意位置**保存、回退对话状态**，随时探索不同对话分支，再也不用担心对话走偏无法回头。

本项目为[CNMD-Agent](https://github.com/MichaelHyan/Cluster-Node-Manager-DataSystem)的改进版，使用相同的控制逻辑，针对CLI模式进行优化。

---

## ✨ 核心特性

- **🔗 节点式管理**：像 Git 一样保存、加载、回退对话状态，安全探索不同方向。
- **⚡ 事件驱动 Agent**：AI 可自主调用工具（文件、终端、网络）完成多步任务，而非仅仅回答问题。
- **📁 文件操作**：目录浏览、文件读写、删除等，直接操作工作目录。
- **💻 命令执行**：支持 CMD / PowerShell 命令，可执行系统任务。
- **🌐 网络访问**：内置网页抓取、Ping 检测，可获取网络信息。
- **🖼️ 多模态支持**：通过编码传递图片、音频、视频数据（依赖模型能力）。
- **🧠 记忆数据库**：持久化记忆，智能提取与检索，让 Agent 拥有长期记忆。
- **🧩 技能模块**：可扩展的 Skill 系统，Agent 可动态学习新技能。
- **🎭 提示词自定义**：灵活组合 persona、skills、extra 模块，打造专属 Agent。
- **📝 自动日志**：每次会话保存完整记录，方便回溯分析。
- **🔄 节点回溯**：支持按事件或轮数回退，精准控制对话走向。
- **🔌 插件机制**：内置 HTTP 服务 + 标准化插件目录，可挂载独立插件程序（如桌面宠物）。

---

## 📌 核心概念

### 节点（Node）

在每次 Agent 开始处理任务前，你可以将当前对话状态存档为一个“节点”。  
之后无论对话如何发展，你都可以随时加载之前的节点，从那里重新开始，就像 Git 分支一样。

```text
    #node save eventb
          ↓
eventA-eventB-eventC-eventD->...
(init)    |
          | -> #node load eventb
          |
       eventE->eventF->....
      (->eventB)
```

### 事件（Event）

你的输入 → Agent 可能调用工具 → 工具返回结果 → Agent 最终回答  
这一整个闭环称为一个事件。事件驱动模式下，Agent 会持续调用工具直到任务完成。

---

## 🚀 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

依赖项：
- `openai` — LLM API 调用
- `colorama` — 终端彩色输出

### 2. 配置

主要配置文件位于`./config`目录下，包含：
- config.json 默认为空，初次启动CLI会自动进入引导程序辅助创建
- config_model.json 默认为空，可加入openai接口参数
- config_mcp.json 保存mcp配置信息

首次运行时将启动配置引导程序。根据引导填入信息，结束后将在本地保存`config.json`并启动程序。

你可以随时修改`config.json`。

```json
{
    "API_KEY": "sk-your-api-key",
    "BASE_URL": "https://api.deepseek.com/v1",
    "MODEL": "deepseek-v4-pro",
    "base_path": "你的工作目录路径",
    "lang": "zh_cn",
    "break": true,
    "cmd_check": false
}
```

| 配置项 | 说明 |
|--------|------|
| `API_KEY` | 你的 API 密钥（支持任何 OpenAI 兼容接口） |
| `BASE_URL` | API 基础 URL |
| `MODEL` | 模型名称 |
| `base_path` | Agent 操作文件的根目录，Agent 将视该目录为你的项目目录 |
| `lang` | 工具提示语言，支持 `zh_cn`、`en_us` 等 |
| `break` | 重复执行相同命令时是否中断任务（`true` 中断/`false` 拒绝但继续） |
| `cmd_check` | 系统命令是否需要用户确认（`true` 需要/`false` 不需要） |

> 如需调整模型参数（如 `temperature`），可修改 `config_model.json`（仅对支持该参数的模型生效）。

### 3. 启动

直接启动 `start.bat`，其内部执行：

```bash
python src\main\CNMD.py %*
```

也可手动运行：

```bash
python src\main\CNMD.py [预设名称]
```

> 启动入口为 `src/main/CNMD.py`：直接运行时它会自动切换到项目根目录并以主程序方式拉起 `SynapseAgent.py`；作为模块被 `import` 时该入口逻辑不生效。

你可以一次输入多行文字，输入结束后ctrl+回车将信息发送给Agent。

---

## 🎛️ 用户控制命令

在对话中，你可以使用以 `#` 开头的命令：

| 命令 | 说明 |
|------|------|
| `#node save <名称>` | 保存当前对话状态到指定节点 |
| `#node load <名称>` | 从指定节点加载对话状态 |
| `#node delete <名称>` | 删除指定节点存储的索引 |
| `#node list` | 列出所有已保存的节点 |
| `#node savef <名称>` | 将当前上下文和工具调用记录保存到本地文件 |
| `#node loadf <名称>` | 从本地文件载入对话状态 |
| `#node backward <轮数>` | 回退指定轮数的对话（默认1轮） |
| `#node backwardms` | 回退一次事件（回退到本次工具调用前） |
| `#mem save` | 提取当前对话关键信息并存入记忆数据库 |
| `#mem analyse` | 对记忆数据库进行整理、去重和压缩 |
| `#mem compress` | 直接压缩上文，谨慎使用 |
| `#bot reset` | 清空对话记录 |
| `#bot reload` | 重新加载模型参数（API 热更新） |
| `#bot prompt <预设名>` | 切换系统提示词预设（需在 `prompt_loader/config.json` 中定义） |
| `#pause` | 强制暂停当前任务 |
| `#execute` | 确认命令 |
| `#help` | 显示帮助信息 |
| `#exit` | 退出程序 |

---

## 🧩 技能模块系统

`./skills/` 目录下存放了 Agent 可学习的技能文档。系统会根据需要自动查询。

**如何添加自定义技能？**
1. 在 `./skills/` 目录下创建一个新的 `.md` 文件。
2. 用清晰的自然语言描述该技能的用途、参数、步骤、期望返回格式。
3. Agent 即可在需要时读取并学习该技能。

> ⚠️ 技能文件应描述**技能的调用方式**，而不是存放对话记录或记忆内容。

---

## 🧠 系统提示词自定义

系统提示词由三个模块组成，均存放在 `prompt_loader/` 目录：
1. **persona**（基础人设）  
2. **skills**（基础能力，建议保留 `skill_base`）  
3. **extra**（额外规则）

### 配置步骤

1. 在 `prompt_loader/config.json` 中添加你的预设名称：

```json
"我的预设": {
    "persona": "my_persona",
    "skills": "skill_base",
    "extra": "none"
}
```

- 文件名为 `prompt_loader/persona/my_persona.md` 等。
- 若不需要某个模块，可以填 `"none"`。

2. 启动时指定预设：

```bash
python src\main\CNMD.py 我的预设
```

也可以在对话中使用 `#bot prompt 我的预设` 动态切换。

---

## 🧰 自定义工具链

你可以为 Agent 添加新的工具。

1. 编写可调用的 Python 函数（或脚本），放置于 `tools/` 目录。
2. 在 `tool_handler.py` 中注册该工具，返回格式：
```json
{
    "sys": "给 LLM 的返回信息",
    "cli": "给用户的可见信息"
}
```
3. （可选）添加多语言支持：在 `lang/` 目录下添加对应语言键。
4. 通过技能文档或提示词，告知 Agent 该工具的调用方式。

---

## MCP服务

你可以自定义MCP服务。

将你的配置信息复制进config_mcp.json，默认如下：

```json
{
    "chrome-devtools": {
        "command": "npx",
        "args": ["-y", "chrome-devtools-mcp@latest"],
        "description": "Chrome DevTools 自动化与调试工具"
    },
    "bocha-mcp": {
      "url": "https://mcp.bochaai.com/mcp",
      "headers": {
        "Authorization": "Bearer sk-xxxx"
      }
    }
}
```

注意：
- 由于突触助理使用的基本工具来自自身工具链而不是本地MCP服务器，所以默认情况下不会主动调用MCP服务，可在系统提示词中自行调整优先级。
- 暂不支持SSE类型MCP

## 🎭 记忆数据库

不同于普通的 `Memory.md`，记忆数据库具备独立的向量式存储，支持智能检索与关联。

- **存储**：`database/mem.json` 存放记忆键值。
- **检索**：Agent 在需要时可自动使用 `$mem` 关键词搜索记忆。
- **手动管理**：
  - `#mem save`  将当前对话关键信息写入记忆库
  - `#mem analyse`  整理压缩记忆库

记忆搜索系统使用本地向量数据库，使用语义向量搜索。

当前数据来源：[TX-WORD2VEC-SMALL](https://github.com/cliuxinxin/TX-WORD2VEC-SMALL)，使用45000-small.txt。

**使用时，如果需要准确的语义查询，请先将其替换为更完善的语义向量文件！**

---

## 📂 日志系统

每次会话自动保存日志于 `./logs/` 目录：
- `{时间戳}.json` — 完整对话记录
- `{时间戳}_node.json` — 节点状态快照
- `{时间戳}_tool.json` — 工具调用记录

---

## 🚫 拦截器

指令区在大部分模型中会出现指令边界标签写错的情况，或者引用格式完全错误。重复出现的错误标签可以使用字符匹配拦截。

拦截字符在./config/config_intercept.json中更改。

---

## 👥 子智能体/多智能体

已整合至相关skill。

使用统一配置的任务-简报结构，根据分配任务创建子智能体线程，各智能体独立处理任务并提交简报。

**并不建议使用该功能。突触助理的设计定位为协作助手，而并非任务规划者，也并不应当有自主决策的权力。子智能体仅为技术验证和特殊需要情况下使用。**

---

## 💻 服务器模式（内置）

自本版本起，HTTP 服务**已整合进主程序**：启动 SynapseAgent 时自动开启，**无需再单独运行 `server.py`**。

- 地址：`http://127.0.0.1:56700/cnmd`，**单端口**
- **端口占用策略**：若 56700 已被占用，则不启用网络服务，主程序静默以纯 CLI 运行
- **并发模型**：CLI 输入与网络 `ask` 共用同一任务队列，由唯一 worker 串行处理
- **输出分发**：
  - 模型输出在 CLI 正常显示，同时**镜像**进**网络独立缓冲**，供网络端 `answer` 获取
  - 网络端输入会在 CLI 以 `[NET Input]` 前缀原样显示，执行结束后与 CLI 一致显示结果

### 时间戳（世代）机制

后端为**每一次 `ask`** 分配唯一时间戳 `ts`，形如 `1796021760123.1`
（毫秒时间戳 + 自增序号，避免 NTP 回拨造成倒退）。

- 该次对话产生的**所有输出**都归属于同一个 `ts`
- 开始下一条 `ask` 时切换到新 `ts`，上一代随之封口
- 因此客户端不需要猜「这段内容是谁的」，CLI 输出也不会与网络输出串台
- CLI 本地输入同样分配 `ts`，但标记 `source="cli"`，**永不进入网络缓冲**

两个**结束信号**（先到者为准）：

| 信号 | 含义 | 触发时机 |
|---|---|---|
| `state == "done"` | 状态机回到待机，本轮结束 | worker 跑完即刻，**即时** |
| `current != ts` | 已切换到新生代（旧世代被封口） | 下一条 `ask` 被取走时，**兜底** |

> `status` 与 `backend` 只表示后端**工况**，不用于判定本轮结束。

### 接口

```json
/*连通性测试*/
{
    "method":"ping"
}
/*返回结果*/
{
    "status": 0,
    "response": ""
}

/*向 Agent 发送信息：返回该次对话的唯一时间戳 ts*/
{
    "method":"ask",
    "params":{
        "content": [发送信息]
    }
}
/*返回结果*/
{
    "status": 1,
    "response": "",
    "ts": "1796021760123.1"
}

/*【推荐】按时间戳取该世代的下一段输出*/
{
    "method":"answer_by_ts",
    "params":{
        "ts": "1796021760123.1"
    }
}
/*返回结果*/
{
    "status": 0,
    "response": [本段内容，可能为空],
    "ts": "1796021760123.1",
    "current": [后端当前活跃的 ts],
    "state": "queued | running | done | expired",
    "backend": {
        "cnm": [0/1],
        "worker": [true/false],
        "pending": [排队条数],
        "msg_stack": [待分发片段数]
    }
}

/*旧方式：从网络缓冲取出最早一条（不带世代归属，仅兼容）*/
{
    "method":"answer",
    "params":{
        "type":"rp"
    }
}
/*返回结果*/
{
    "status": [回答状态],
    "response": [返回信息],
    "ts": [该内容所属的 ts]
}

/*读取整个网络缓冲：消费式，读取后清空*/
{
    "method":"answer",
    "params":{
        "type":"rl"
    }
}
/*返回结果*/
{
    "status": [回答状态],
    "response": [全部信息],
    "ts": [每条内容对应的 ts 列表]
}

/*只读回查：某个时间戳对应的输入原文（不消费、不影响缓冲）*/
{
    "method":"query_ts",
    "params":{
        "ts": "1796021760123.1"
    }
}
/*返回结果*/
{
    "ts": "1796021760123.1",
    "found": true,
    "content": [该次对话的输入原文],
    "source": "net | cli",
    "started": [true/false],
    "done": [true/false],
    "created": [登记时刻]
}
```

`state` 取值说明：

| state | 含义 |
|---|---|
| `queued` | 该次对话还排在队列里，尚未轮到（此时 `current` 仍是上一代的 ts，**不代表结束**） |
| `running` | 正在生成 |
| `done` | 本轮已跑完，状态机回到待机 |
| `expired` | registry 中已无该 ts（被淘汰或进程重启） |

回答状态表示 Agent 当前是否仍在处理，0 表示空闲，1 表示仍在处理（含队列未清空、缓冲未取完等情况）。

> **兼容说明**：`answer`（`rp` / `rl`）保留可用，但**不能与 `answer_by_ts` 混用**
> —— 两者都从同一个网络缓冲消费，混用会互相抢走条目。
> 建议：初始化阶段用 `rp` 清场，正式会话统一用 `answer_by_ts`。

> **世代隔离**：切换到新世代时，后端会自动清理仍滞留在缓冲队首、
> 属于**更早已封口世代**的孤儿输出，避免它阻塞新世代取内容。

调用示例(powershell)

```bash
Invoke-RestMethod -Uri "http://127.0.0.1:56700/cnmd" `
    -Method Post `
    -ContentType "application/json; charset=utf-8" `
    -Body '{"method":"ask","params":{"content":"你好"}}'
```

---

## 🔌 插件（Addon）

SynapseAgent 支持通过标准化插件机制挂载独立程序（如 Live2D 桌面宠物），插件通过内置 HTTP 服务与主程序交互。

### 目录与入口规范

| 规则 | 约定 |
|---|---|
| 插件目录 | `addon/<插件名>/` |
| 启动入口 | `addon/<插件名>/main.py`（固定） |
| 启动清单 | `addon/config.json` 的 `enabled` 列表 |
| 运行方式 | 由主程序以**独立控制台窗口（独立进程）**拉起 |

`addon/config.json` 示例：

```json
{
    "enabled": ["live2d"]
}
```

主程序在**网络服务就绪之后**按清单逐个启动插件，等价于：

```python
subprocess.Popen(
    [sys.executable, main_py],
    cwd=插件目录,
    creationflags=0x00000010  # CREATE_NEW_CONSOLE，单开窗口
)
```

启动成功在 CLI 打印 `[ADDON] 已启动插件: <名>`；未找到 `main.py` 则打印跳过提示，不影响主程序。

### 插件编写约定

1. `main.py` 视为**独立程序入口**，需自行完成 `sys.path` 与工作目录设置，保证插件内相对路径（配置、模型、提示词）正确解析。
2. 插件与主程序通过 `http://127.0.0.1:56700/cnmd` 通讯（`ping / ask / answer`）。
3. 插件是**独立进程**，关闭主程序**不会**自动结束插件窗口。
4. 若主程序因端口占用未启用网络服务，插件将无法连接主程序——这是端口占用策略的**预期结果**。

> 详细的插件开发说明（含最小骨架、通讯协议）见 [README_for_addon.md](README_for_addon.md)。

---

## **测试中内容**键鼠操作

**该功能极不稳定，强烈不推荐，仅可测试用**

通知Agent读取键鼠操作技能。

注意：

由于大模型自身定位能理极差，突触助理使用纯视觉方案，捕获屏幕，自动标记操作区，根据操作区控制坐标。

算法使用文字区识别来定位可操作区域，因此精度有限。

**完整操作需多次屏幕识别，注意token消耗**

---

## 📄 许可证

本项目采用 [Apache 2.0](LICENSE) 许可证。