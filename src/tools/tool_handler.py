from src.tools import fileedit, lang, mcp_call, memory, runcmd, skills, timer
from src.tools import webgrab
from src.tools import tag_parser
import json,time,copy,threading
import urllib.parse

_REGISTRY = {}
SKIP_CALL = []

REPLACE_STRING_START = f'<{'tool_call'}>'
REPLACE_STRING_END = f'</{'tool_call'}>'

_subagent_lock = threading.Lock()
_subagent_reports = []
_subagent_jobs = []
_subagent_seq = 0
_SUBAGENT_KEEP = 100

def pop_subagent_reports():
    with _subagent_lock:
        out = list(_subagent_reports)
        _subagent_reports.clear()
    return out


def has_running_subagent():
    with _subagent_lock:
        for j in _subagent_jobs:
            if j['status'] == 'running':
                return True
        return False


def _trim_jobs():
    if len(_subagent_jobs) <= _SUBAGENT_KEEP:
        return
    over = len(_subagent_jobs) - _SUBAGENT_KEEP
    kept = []
    for j in _subagent_jobs:
        if over > 0 and j['status'] != 'running':
            over -= 1
            continue
        kept.append(j)
    _subagent_jobs[:] = kept


def tool(function:str):
    ori_function = copy.deepcopy(function)
    function = tag_parser.strip_tags(function)
    if function[0] == '\n':
        function = function[1:]
    if function[-1] == '\n':
        function = function[:-1]
    try:
        function,args = function.strip().split(maxsplit=1)
    except:
        args = None
    if function in SKIP_CALL:
        return {'sys':f'{REPLACE_STRING_START}PAUSE{REPLACE_STRING_END}',
            'cli':f'{REPLACE_STRING_START}{ori_function}{REPLACE_STRING_END}'}
    func = _REGISTRY.get(function)
    if func:
        try:
            result = func(args)
        except Exception as e:
            result = error(e)
    else:
        result = notfound(function)
    return result

def method(name=None):
    def deco(func):
        _REGISTRY[name or func.__name__] = func
        return func
    return deco

@method()
def notfound(e):
    return {'sys':lang.lang['bot.tool.commandnotfound'],
            'cli':f'{lang.lang['cnmd.bot.toolfail']}{e}'}

@method()
def error(e):
    return {'sys':lang.lang['bot.tool.error'],
            'cli':f'{lang.lang['cnmd.bot.toolfail']}{e}'}

@method()
def dir(path:str):
    sys = fileedit.dir(path)
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.dir']}{path}'}

@method()
def listdir(path:str):
    sys = cmd = fileedit.list_dir(path)
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.listdir']}{path}'}

@method()
def read(args:str):
    sys = fileedit.read(args)
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.read']}{args}'}

@method()
def write(args:str):
    path,content = args.split(maxsplit=1)
    sys = fileedit.write(path,content)
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.write']}{path}'}

@method()
def delete(path:str):
    sys = fileedit.delete(path)
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.delete']}{path}'}

@method()
def search_string(args:str):
    path,content = args.split(maxsplit=1)
    content = content.split()
    sys = fileedit.search_string(root=path,patterns=content)
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.search']}{content}'}

@method()
def cmd(args:str):
    runcmd.clear_output()
    runcmd.cmd(args)
    return {'sys':runcmd.get_output(),
            'cli':f'{lang.lang['bot.agentlog.cmd']}{args}'}

@method()
def cmdresult(args=None):
    return {'sys':runcmd.get_output(),
            'cli':f'{lang.lang['bot.agentlog.cmdresult']}'}

@method()
def powershell(args:str):
    runcmd.clear_output()
    runcmd.pws(args)
    return {'sys':runcmd.get_output(),
            'cli':f'{lang.lang['bot.agentlog.powershell']}{args}'}

@method()
def powershellresult(args=None):
    return {'sys':runcmd.get_output(),
            'cli':f'{lang.lang['bot.agentlog.cmdresult']}'}

@method()
def timeread(args=None):
    sys = timer.timer()
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.time']}'}

@method()
def web(args:str):
    def _normalize_url(url:str) -> str:
        if not isinstance(url, str):
            return url
        url = url.strip().strip('\r\n\t')
        for _ch in ('\u200b', '\u200c', '\u200d', '\ufeff'):
            url = url.replace(_ch, '')
        url = url.replace('\u3000', ' ')
        parts = urllib.parse.urlsplit(url)
        if not parts.scheme or not parts.netloc:
            return url
        query = parts.query.replace('+', ' ')
        return urllib.parse.urlunsplit(
            (parts.scheme, parts.netloc, parts.path, query, parts.fragment))
    args = args.strip()
    if args.startswith(('http://', 'https://')):
        url = _normalize_url(args)
        sys = webgrab.get_html(url)
        return {'sys':sys,
                'cli':f'{lang.lang['bot.agentlog.webgrab']}{url}'}
    parts = args.split(maxsplit=1)
    if len(parts) == 1:
        url = _normalize_url(parts[0])
        sys = webgrab.get_html(url)
        return {'sys':sys,
                'cli':f'{lang.lang['bot.agentlog.webgrab']}{url}'}
    exc, content = parts
    if exc == 'grab':
        url = _normalize_url(content.strip())
        sys = webgrab.get_html(url)
        return {'sys':sys,
                'cli':f'{lang.lang['bot.agentlog.webgrab']}{url}'}
    elif exc == 'ping':
        content = content.strip()
        sys = webgrab.ping(content)
        return {'sys':sys,
                'cli':f'{lang.lang['bot.agentlog.ping']}{content}'}
    elif exc == 'setheader':
        json.loads(content)
        return {'sys':f'{lang.lang['bot.tool.setheader']}{content}',
                'cli':f'{lang.lang['bot.agentlog.setheader']}{content}'}

@method()
def mem(args:str):
    mem = memory.mem_load(args)
    if mem != None:
        sys = f'{lang.lang['bot.tool.memory']}\n'
        sys += mem
    else:
        sys = lang.lang['bot.tool.memorynone']
    return {'sys':sys,
            'cli':lang.lang['cnmd.mem.search']}

@method()
def recall(args:str=None):
    """检索长期记忆（logs 归档的会话）。返回命中的文件路径、小节、相似度、摘要。"""
    if not args or not args.strip():
        return {'sys': lang.lang['bot.tool.recall.empty'],
                'cli': lang.lang['bot.tool.recall.log']}
    hits = memory.recall(args.strip())
    if not hits:
        return {'sys': lang.lang['bot.tool.recall.none'],
                'cli': lang.lang['bot.tool.recall.log']}
    lines = [lang.lang['bot.tool.recall.header']]
    for file, section, score, head in hits:
        lines.append(f'- {score:.3f} | {file} | {section} | {head}')
    return {'sys': '\n'.join(lines),
            'cli': lang.lang['bot.tool.recall.log']}

@method()
def image_read(path:str):
    if 'http' in path:
        sys = f'<{'agent_imageurl'}>{path}</{'agent_imageurl'}>'
    else:
        sys = fileedit.encode(path,'agent_image')
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.imread']}{path}'}

@method()
def audio_read(path:str):
    if 'http' in path:
        sys = f'<{'agent_audiourl'}>{path}</{'agent_audiourl'}>'
    else:
        sys = fileedit.encode(path,'agent_audio')
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.auread']}{path}'}

@method()
def video_read(path:str):
    if 'http' in path:
        sys = f'<{'agent_videourl'}>{path}</{'agent_videourl'}>'
    else:
        sys = fileedit.encode(path,'agent_video')
    return {'sys':sys,
            'cli':f'{lang.lang['bot.agentlog.viread']}{path}'}

@method()
def screen(args: str = None):
    """截取虚拟屏（或区域）返回图片给模型。
    用法: screen                 全屏
          screen x1,y1,x2,y2     区域（半开区间）
    走 computer.capture 统一后端（已设 DPI 感知），坐标与 obs 完全一致。
    """
    from src.tools.computer import capture as _cap
    import base64
    import io as _io

    if args and "," in args:
        try:
            l, t, r, b = [int(v) for v in args.replace(" ", "").split(",")]
            c = _cap.grab_region(l, t, r, b)
        except Exception as e:
            return {
                "sys": f"screen 区域参数错误: {e}",
                "cli": f"{lang.lang['cnmd.bot.toolfail']}{e}",
            }
    else:
        c = _cap.grab()

    buf = _io.BytesIO()
    c.image.convert("RGB").save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return {
        "sys": f"<{'agent_image'}>{b64}</{'agent_image'}>",
        "cli": f"{lang.lang['bot.agentlog.screenshot']}",
    }


@method()
def skill(args=None):
    if args == None:
        return {'sys':skills.list(),
                'cli':lang.lang['bot.agentlog.skilllist']}
    else:
        return {'sys':skills.load(args),
                'cli':lang.lang['bot.agentlog.skillread']}

@method()
def mcp(args:str=None):
    args=None if args == None else args.strip().split(maxsplit=2)
    if args == None or args[0] == 'list':
        result = mcp_call.get_mcp_list()
        return {'sys':result,
                'cli':lang.lang['cnmd.mcp.getlist']}
    if len(args) == 1:
        result = mcp_call.list_tools(args[0])
        return {'sys':result,
                'cli':lang.lang['cnmd.mcp.gettoollist']}
    else:
        if len(args) == 3:
            dic = json.loads(args[2])
            result = mcp_call.call_tool(args[0],args[1],dic)
            return {'sys':result,
                    'cli':f'{lang.lang['cnmd.mcp.usetool']}{args[0]}→{args[1]}: {args[2]}'}
        else:
            result = mcp_call.call_tool(args[0],args[1],None)
            return {'sys':result,
                    'cli':f'{lang.lang['cnmd.mcp.usetool']}{args[0]}→{args[1]}'}

@method()
def subagent(args:str=None):
    """启动子智能体（普通工具，立即返回"已开始运行"提示，任务在后台线程执行）。
    args 为单条任务文本，或 JSON 数组（多任务并行）。
    子代理结束后把 report 写入 _subagent_reports，由主 CNMD 循环在发送给模型前
    固定查询注入；状态记录写入 _subagent_jobs，可用 subagent_status 查询。
    """
    global _subagent_seq
    from src.main.CNMD import CNMD as _CNMD   # 延迟导入，避免循环导入
    if args is None or args.strip() == '':
        return {'sys':lang.lang['bot.tool.subagent.empty'],
                'cli':lang.lang['cnmd.subagent.empty']}
    text = args.strip()
    tasks = []
    if text.startswith('['):
        try:
            data = json.loads(text)
            for idx, item in enumerate(data):
                if isinstance(item, dict):
                    tasks.append((item.get('number', idx), str(item.get('task', ''))))
                else:
                    tasks.append((idx, str(item)))
        except Exception:
            tasks = [(0, text)]
    else:
        tasks = [(0, text)]
    if not tasks:
        return {'sys':lang.lang['bot.tool.subagent.empty'],
                'cli':lang.lang['cnmd.subagent.empty']}

    launch = []
    with _subagent_lock:
        for num, tsk in tasks:
            _subagent_seq += 1
            tid = _subagent_seq
            _subagent_jobs.append({
                'id': tid,
                'number': num,
                'task': tsk,
                'status': 'running',
                'start': time.time(),
                'end': None,
                'report': None
            })
            launch.append((tid, num, tsk))
        _trim_jobs()

    def _worker(tid, num, tsk):
        rep = ''
        status = 'done'
        try:
            agent = _CNMD('sub_agent_base', subagent=True, number=num)
            agent.CNMD(tsk)
            rep = getattr(agent, 'report', '') or ''
        except Exception as e:
            status = 'error'
            rep = f'{lang.lang['bot.tool.error']}{e}'
        with _subagent_lock:
            for j in _subagent_jobs:
                if j['id'] == tid:
                    j['status'] = status
                    j['end'] = time.time()
                    j['report'] = rep
                    break
            _subagent_reports.append({'number': num, 'report': rep})

    for tid, num, tsk in launch:
        threading.Thread(target=_worker, args=(tid, num, tsk),
                         name=f'subagent-{tid}', daemon=True).start()

    return {'sys':lang.lang['bot.tool.subagent.started'],
            'cli':lang.lang['cnmd.subagent.running']}

@method()
def subagent_status(args:str=None):
    """查询子代理任务状态。
    无参数：列出全部任务；带参数：按任务序号(number)或任务ID(id)过滤。
    """
    with _subagent_lock:
        jobs = copy.deepcopy(_subagent_jobs)
    if args is not None and args.strip() != '':
        key = args.strip()
        jobs = [j for j in jobs if str(j['number']) == key or str(j['id']) == key]
    if not jobs:
        return {'sys':lang.lang['bot.tool.subagent.statusnone'],
                'cli':lang.lang['bot.tool.subagent.statuslog']}
    now = time.time()
    lines = []
    for j in jobs:
        status = j['status']
        start = time.strftime('%H:%M:%S', time.localtime(j['start']))
        if j['end'] is not None:
            cost = f'{j['end'] - j['start']:.1f}s'
        else:
            cost = f'{now - j['start']:.1f}s(running)'
        task = j['task'].replace('\n', ' ')
        if len(task) > 60:
            task = f'{task[:60]}...'
        lines.append(f'[id{j['id']}/#{j['number']}] {status} | {start} | {cost} | {task}')
        if status != 'running' and j['report']:
            rep = j['report'].strip()
            if len(rep) > 500:
                rep = f'{rep[:500]}...'
            lines.append(f'    report: {rep}')
    sys = f'{lang.lang['bot.tool.subagent.status']}\n' + '\n'.join(lines)
    return {'sys':sys,
            'cli':lang.lang['bot.tool.subagent.statuslog']}

# ============================================================
# 桌面操作能力层（computer 模块）指令 —— 追加接入
# ============================================================

def _fmt_obs(obs, max_elems=50):
    """把 Observation 渲染成模型可读的紧凑文本。"""
    lines = []
    lines.append(
        f"[obs] {obs.observation_id} | backend={obs.backend} | "
        f"count={len(obs.elements)} | truncated={obs.truncated}"
    )
    if getattr(obs, "note", ""):
        lines.append(f"note: {obs.note}")
    shown = 0
    for e in obs.elements:
        if shown >= max_elems:
            lines.append(f"... 其余 {len(obs.elements) - shown} 个元素已省略")
            break
        val = ""
        if e.value is not None:
            v = e.value if len(e.value) <= 20 else e.value[:20] + "..."
            val = f" value={v!r}"
        pat = ",".join(e.patterns) if e.patterns else "-"
        name = (e.name or "").replace("\n", " ")[:40]
        lines.append(
            f"{e.ref} | {e.role} | {name} | pat={pat}{val} | "
            f"[{e.bbox[0]},{e.bbox[1]},{e.bbox[2]},{e.bbox[3]}]"
        )
        shown += 1
    return "\n".join(lines)


@method()
def obs(args: str = None):
    """取一次桌面观测。用法: obs [window|desktop|cv|auto] [max_elements]"""
    from src.tools.computer import controller as _C
    mode = "auto"
    max_elements = 200
    if args:
        toks = args.split()
        if len(toks) >= 1:
            mode = toks[0]
        if len(toks) >= 2:
            try:
                max_elements = int(toks[1])
            except Exception:
                pass
    ob = _C.observe(mode=mode, max_elements=max_elements)
    return {
        "sys": _fmt_obs(ob, max_elems=50),
        "cli": f"{lang.lang['bot.agentlog.obs']}{ob.observation_id} ({ob.backend}, {len(ob.elements)})",
    }


def _parse_act(args: str):
    parts = args.strip().split(maxsplit=2)
    if len(parts) < 2:
        raise ValueError("act 需要 <observation_id> <action>")
    obs_id, action = parts[0], parts[1]
    rest = parts[2] if len(parts) >= 3 else ""
    text_val = None
    if "text=" in rest:
        head, text_val = rest.split("text=", 1)
        rest = head
    kv = {}
    for tok in rest.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            kv[k] = v
    return obs_id, action, kv, text_val


@method()
def act(args: str):
    """执行一次动作（凭证绑定）。
    用法:
      act <obs_id> invoke ref=N
      act <obs_id> click ref=N
      act <obs_id> click point=x,y
      act <obs_id> double_click ref=N
      act <obs_id> right_click ref=N
      act <obs_id> set_value ref=N text=...
    可选: button=left|right|middle  clicks=N
    """
    from src.tools.computer import controller as _C
    from src.tools.computer import observation as _O
    try:
        obs_id, action, kv, text_val = _parse_act(args)
    except Exception as e:
        return {"sys": f"[act] 参数错误: {e}", "cli": f"{lang.lang['cnmd.bot.toolfail']}{e}"}

    ref = int(kv["ref"]) if "ref" in kv else None
    point = None
    if "point" in kv:
        try:
            px, py = kv["point"].split(",")
            point = (int(px), int(py))
        except Exception:
            return {"sys": f"[act] point 格式错误: {kv['point']}", "cli": f"{lang.lang['cnmd.bot.toolfail']}point={kv['point']}"}
    button = kv.get("button", "left")
    clicks = int(kv["clicks"]) if "clicks" in kv else 1

    r = _C.act(
        obs_id, action=action, ref=ref, point=point,
        text=text_val, button=button, clicks=clicks,
    )

    lines = [f"[act] ok={r.ok} code={r.code}"]
    if r.message:
        lines.append(f"message: {r.message}")
    lines.append("trace: " + " -> ".join(r.trace))
    if r.observed_effect:
        ef = r.observed_effect
        lines.append(f"effect: changed={ef.get('changed')} | {ef.get('delta')}")
    latest = _O.latest()
    if latest is not None:
        lines.append(_fmt_obs(latest, max_elems=40))
    return {
        "sys": "\n".join(lines),
        "cli": f"{lang.lang['bot.agentlog.act']}{action} ref={ref} point={point} -> {r.code}",
    }


@method()
def text_input(args: str):
    """往元素里输入文本。用法: text_input <obs_id> <ref> <文本...>"""
    from src.tools.computer import controller as _C
    from src.tools.computer import observation as _O
    parts = args.strip().split(maxsplit=2)
    if len(parts) < 3:
        return {"sys": "用法: text_input <obs_id> <ref> <文本>", "cli": f"{lang.lang['cnmd.bot.toolfail']}text_input 参数不足"}
    obs_id, ref_s, text = parts
    try:
        ref = int(ref_s)
    except Exception:
        return {"sys": f"[text_input] ref 不是整数: {ref_s}", "cli": f"{lang.lang['cnmd.bot.toolfail']}ref={ref_s}"}

    r = _C.text_input(obs_id, ref, text)
    lines = [f"[text_input] ok={r.ok} code={r.code}"]
    if r.message:
        lines.append(f"message: {r.message}")
    lines.append("trace: " + " -> ".join(r.trace))
    latest = _O.latest()
    if latest is not None:
        lines.append(_fmt_obs(latest, max_elems=40))
    return {
        "sys": "\n".join(lines),
        "cli": f"{lang.lang['bot.agentlog.textinput']}ref={ref} ({len(text)}) -> {r.code}",
    }
