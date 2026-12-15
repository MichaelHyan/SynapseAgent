## Synapse Agent插件文档

Synapse Agent 支持**程序调用**、**内置 HTTP 服务**与**插件（Addon）机制**三种扩展方式。

---

## 一、程序调用

CNMD 类位于 `./src/main/CNMD.py` 中。

实例化 CNMD 对象，将自动创建消息队列，使用 `CNMD(指令)` 方法控制。

输出结果将写入到变量 `msg_stack`，通过逐次读取来获取输出。

注意：
- CNMD 对象的回答循环有急停设置，将 `mslock` 属性设为 `False` 则在当轮拦截并退出循环。
- CNMD 对象拥有回答状态，`status` 属性为 1 时表示未结束回答循环，结束后归零。

> 主程序启动入口为根目录的 `SynapseAgent.py`（`python SynapseAgent.py [预设名]`）；`src/main/CNMD.py` 仅作为模块被 `import`，没有直接运行入口。

---

## 二、内置 HTTP 服务

自本版本起，HTTP 服务**已整合进主程序**，启动 SynapseAgent（默认 `start.bat` → `python SynapseAgent.py`）时自动开启，无需再单独运行 `server.py`。

- 地址：`http://127.0.0.1:56700/cnmd`，**单端口**
- **端口占用策略**：若 56700 已被占用，则不启用网络服务，主程序会打印 `[NET]` 告警并以纯 CLI 运行
- **并发模型**：CLI 输入与网络 `ask` 共用同一任务队列，由唯一 worker 串行处理，同一时刻只跑一条任务
- **输出分发**：
  - 模型输出在 CLI 正常显示，同时**镜像**进**网络独立缓冲**，供网络端 `answer` 获取
  - 网络端输入会在 CLI 以 `[NET Input]` 前缀原样显示，执行结束后与 CLI 一致显示结果
- 网络端只从**独立缓冲**取回复，不干扰 CLI 输出；网络暂停指令 `#p` / `#pause` 直接释放 `mslock` 并返回 `paused`

### 时间戳（世代）机制

后端为**每一次 `ask`** 分配唯一时间戳 `ts`，形如 `1796021760123.1`
（毫秒时间戳 + 自增序号，避免 NTP 回拨造成倒退）。

- 该次对话产生的**所有输出**都归属于同一个 `ts`
- 开始下一条 `ask` 时切换到新 `ts`，上一代随之封口
- 因此客户端不需要猜「这段内容是谁的」，CLI 输出也不会与网络输出串台
- CLI 本地输入同样分配 `ts`，但标记 `source="cli"`，**永不进入网络缓冲**

### 设备身份（会话级）

后端为**每个客户端进程**维护一个设备身份，用于把「谁能取走哪条输出」限定在发起方。

- **生成方式**：插件启动时随机生成一个 ID（如 `qqbot-3f9a1c2b7d4e`），
  随请求头发 `X-Device-Id`，进程内保持不变，退出即失效
- **识别优先级**：`X-Device-Id` → `X-Client-Id` → body / params 的 `device_id` → 回落 `ip:<客户端IP>`
- **归属规则**：`ask` 登记世代时一并记录设备；`answer_by_ts` 与 `answer` 都只能取走**本设备**的内容，
  异设备的请求一律回 `state="foreign"` 且**不消费任何内容**
- **无标识兼容**：不带任何标识的旧客户端统一落到 `ip:127.0.0.1`，行为与改造前一致

> 设备身份是**会话级**的：同一台机器上重启插件会得到新 ID，`devices` 列表里会出现新条目
> （上限 256，按最近活动时间淘汰旧条目）。因此 `first_time` 的含义是「本会话首次发信」，
> 而不是「这台机器第一次发信」。

两个**结束信号**（先到者为准）：

| 信号 | 含义 | 触发时机 |
|---|---|---|
| `state == "done"` | 状态机回到待机，本轮结束 | worker 跑完即刻，**即时** |
| `current != ts` | 已切换到新生代（旧世代被封口） | 下一条 `ask` 被取走时，**兜底** |

> `status` 与 `backend` 只表示后端**工况**，不用于判定本轮结束。

**`status` 的准确语义（按设备隔离后）**：

- `answer_by_ts`：以**该 ts 自身**为准 —— `state == "done"` 且该 ts 已无残留片段时返回 `0`，
  即「同 ts 最后一条取出后固定回到待机」；`foreign` / `expired` 一律返回 `0`
- `answer`（`rp` / `rl`）：以**本设备**视角为准 —— 本设备仍有未封口世代或未取走片段时返回 `1`

### 插件访问凭证（可选）

默认不校验（`.env` 的 `PLUGIN_TOKEN` 留空）。填上值并重启主程序后启用：

- 主程序启动插件时把该值以环境变量 `SYNAPSE_TOKEN` 注入插件进程
- 插件在请求头带上 `X-Synapse-Token: <token>`
- `do_POST` 校验顺序：请求带 `Origin` 头 → 403；`Content-Type` 非 `application/json` → 415；token 缺失或 `compare_digest` 不过 → 401
- 校验失败打印 `[NET] auth failed from <ip>: <原因>`
- **不限制来源设备与 IP**，也**不做 `Host` 校验**（远程控制时 Host 本就是真实地址）

轮换方式：改 `.env` 重启即可，不自动生成、不轮换。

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
    "ts": "1796021760123.1",
    "device": "qqbot-3f9a1c2b7d4e",   /*服务端识别到的本端身份*/
    "first_time": [true/false]        /*本会话是否首次发信*/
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
    "state": "queued | running | done | expired | foreign",
    "empty": [true/false],            /*本段是否没有内容（无等待消息）*/
    "backend": {
        "cnm": [0/1],
        "worker": [true/false],
        "pending": [排队条数],
        "msg_stack": [待分发片段数]
    }
}

/*旧方式：取出本设备最早的一条（按设备隔离）*/
{
    "method":"answer",
    "params":{
        "type":"rp"
    }
}
/*返回结果*/
{
    "status": [本设备的回答状态],
    "response": [返回信息],
    "ts": [该内容所属的 ts],
    "device": [本端设备标识],
    "state": "running | idle",        /*idle = 本设备无等待消息*/
    "empty": [true/false]
}

/*读取本设备的全部待取内容：消费式，只清本设备的条目*/
{
    "method":"answer",
    "params":{
        "type":"rl"
    }
}
/*返回结果*/
{
    "status": [本设备的回答状态],
    "response": [全部信息],
    "ts": [每条内容对应的 ts 列表],
    "device": [本端设备标识],
    "state": "running | idle",
    "empty": [true/false]
}
/*其它设备留在缓冲里的条目原样保留，不会被本端清掉*/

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
    "device": [发起该次对话的设备标识],
    "started": [true/false],
    "done": [true/false],
    "created": [登记时刻]
}

/*列出本次运行中所有发过消息的设备（只读，不影响队列）*/
{
    "method":"devices"
}
/*返回结果*/
{
    "count": [设备数],
    "devices": [
        {
            "device": "qqbot-3f9a1c2b7d4e",
            "first_seen": [首次发信时刻],
            "last_seen": [最近发信时刻],
            "count": [累计发信次数],
            "last_ts": [最近一次对话的 ts],
            "busy": [0/1，该设备是否仍在作答]
        }
    ]
}
```

`state` 取值说明：

| state | 含义 |
|---|---|
| `queued` | 该次对话还排在队列里，尚未轮到（此时 `current` 仍是上一代的 ts，**不代表结束**） |
| `running` | 正在生成 |
| `done` | 本轮已跑完，状态机回到待机 |
| `expired` | registry 中已无该 ts（被淘汰或进程重启） |
| `foreign` | 该 ts 不属于当前设备，服务端拒绝取走（不消费内容） |

回答状态表示 Agent 当前是否仍在处理，0 表示空闲，1 表示仍在处理（含队列未清空、缓冲未取完等情况）。

> **兼容说明**：`answer`（`rp` / `rl`）保留可用，且现在**按设备隔离**，
> 不会再拿到别的设备的内容。但同一设备内，`answer` 与 `answer_by_ts` 仍共用同一份缓冲，
> **混用会互相抢走条目**。建议：初始化阶段用 `rp` 清场，正式会话统一用 `answer_by_ts`。

> **归属隔离**：`answer_by_ts` 取内容时不再假设命中项在队首，而是在缓冲中定位该 ts 的首个片段；
> 异设备的请求直接回 `foreign` 且不消费。这样多设备并行时，别的设备尚未取走的条目
> 不会挡住自己的世代。

> **残留清理**：切换到新世代时，后端只清理两种残留 ——
> ① ts 已不在 registry（谁也取不到）；② 已封口且**与本世代属于同一设备**（该设备自己开了新一轮）。
> 其它设备的残留一律保留，避免误删别人尚未取完的尾段。

调用示例(powershell)

```bash
Invoke-RestMethod -Uri "http://127.0.0.1:56700/cnmd" `
    -Method Post `
    -ContentType "application/json; charset=utf-8" `
    -Body '{"method":"ask","params":{"content":"你好"}}'
```

由于回答进程和实际使用为异步关系，建议单开线程用于接收信息，固定时间访问输出结果。

---

## 三、插件（Addon）标准化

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
    env=env,                  # 配了 PLUGIN_TOKEN 时传入 SYNAPSE_TOKEN
    creationflags=0x00000010  # CREATE_NEW_CONSOLE，单开窗口
)
```

启动成功在 CLI 打印 `[ADDON] 已启动插件: <名>`；未找到 `main.py` 则打印跳过提示，不影响主程序。

### 插件编写约定

1. `main.py` 视为**独立程序入口**，需自行完成 `sys.path` 与工作目录设置，例如：
   ```python
   import os, sys
   BASE_DIR = os.path.dirname(os.path.abspath(__file__))
   sys.path.insert(0, BASE_DIR)
   os.chdir(BASE_DIR)   # 保证插件内相对路径（配置、模型、提示词）正确
   ```
2. 插件与主程序通过 `http://127.0.0.1:56700/cnmd` 通讯（即上面的 `ping / ask / answer`）。
3. 插件是**独立进程**，关闭主程序**不会**自动结束插件窗口。
4. 若主程序因端口占用未启用网络服务，插件将无法连接主程序——这是端口占用策略的**预期结果**。
5. 插件若要用 `#bot prompt PROMPTOVERWRITE<全文>` **全文覆写**系统提示词，
   必须让用户先把 `config/config.json` 的 `allow_overwrite` 设为 `true`。
   该开关**默认 `false`**：默认状态下全文覆写会被拒绝，动作不会生效，
   `ask` 的回复中会出现「提示词全文覆写已禁用」的说明。
   改用预设名（`#bot prompt <预设名>`）**不受**此开关限制。
6. 若 `.env` 配置了 `PLUGIN_TOKEN`，请求头需带 `X-Synapse-Token`。
   主程序启动插件时会把它以环境变量 `SYNAPSE_TOKEN` 注入，插件读环境变量即可；
   未配置时不用带，行为与原来一致。

### 最小插件骨架

```
addon/
├── config.json          # {"enabled": ["demo"]}
└── demo/
    └── main.py          # 固定入口
```

`addon/demo/main.py`：

```python
# -*- coding: utf-8 -*-
import os, sys
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
os.chdir(BASE_DIR)

def main():
    # 在此实现插件逻辑，通过 HTTP 与主程序交互
    print('demo addon started')

if __name__ == '__main__':
    main()
```

---

## 四、工具链穿透

你可以将自己的工具与原生工具混用，通过忽略表使工具调用指令穿透工具调用模块，直接发送到输出文本中。

```
#skipable [需要穿透的指令]
```