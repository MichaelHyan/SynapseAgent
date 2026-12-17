import json
import os
import shutil
import time
import src.tools.bot as bot
import src.tools.wordvec as wordvec
import src.tools.lang as lang

MEM_PATH = './database/mem.json'
MEM_BACKUP = './database/mem.json.bk'
STATE_PATH = './database/memory_state.json'
MEMDIR = './database/memories'
CONFIG_PATH = './config/config.json'

MEM_LIMIT = 2000
CHUNK_LIMIT = 1500

_TOOL_FB_PREFIXES = ('[A]tool call feedback', '[A]subagent report')


def _config():
    try:
        with open(CONFIG_PATH, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _load_mem():
    if not os.path.exists(MEM_PATH):
        return {}
    try:
        with open(MEM_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _backup_mem():
    try:
        if os.path.exists(MEM_PATH):
            shutil.copyfile(MEM_PATH, MEM_BACKUP)
    except Exception:
        pass


def _write_mem(data):
    _backup_mem()
    with open(MEM_PATH, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


def _reply_text(reply):
    if not isinstance(reply, dict):
        return None
    if reply.get('error'):
        return None
    content = reply.get('content')
    if not isinstance(content, str):
        return None
    content = content.strip()
    return content or None


def _err_text(reply, fallback='未知错误'):
    if isinstance(reply, dict):
        err = reply.get('error')
        if isinstance(err, dict):
            return f"{err.get('type')}: {err.get('message')}"
    return fallback


def _parse_pairs(text):
    c = {}
    for line in text.split('\n'):
        line = line.strip()
        if not line:
            continue
        parts = line.split('=>', 1)
        if len(parts) != 2:
            continue
        k, v = parts[0].strip(), parts[1].strip()
        if k:
            c[k] = v
    return c


def mem_save(dict):
    data = _load_mem()
    for k, y in dict.items():
        data[k] = y
    _write_mem(data)


def similarity(str1, str2):
    set1 = set(str1)
    set2 = set(str2)
    intersection = set1 & set2
    union = set1 | set2
    if not union:
        return 1.0 if not intersection else 0.0
    return len(intersection) / len(union)


def retrieve(query, top_k=None):
    data = _load_mem()
    if not data:
        return []
    cfg = _config()
    if top_k is None:
        try:
            top_k = int(cfg.get('memory_top_k', 3) or 3)
        except Exception:
            top_k = 3

    backend = str(cfg.get('memory_backend', 'wordvec')).strip().lower()
    if backend == 'embedding':
        try:
            import src.tools.embedding as embedding
            try:
                thr = float(cfg.get('memory_threshold_bge', 0.45))
            except Exception:
                thr = 0.45
            hits = embedding.retrieve(query, data, threshold=thr, top_k=top_k)
            if hits is not None:
                return hits
        except Exception:
            pass

    try:
        thr = float(cfg.get('memory_threshold', 0.5))
    except Exception:
        thr = 0.5
    words = (query or '').strip().split()
    keys = wordvec.target(words, threshold=thr, matchs=top_k)
    return [(k, 0.0) for k in keys]


def mem_load(target:str):
    data = _load_mem()
    if not data:
        return None
    hits = retrieve(target)
    result = ''
    for k, _score in hits:
        if k in data:
            result += f'{k}:{data[k]}\n'
    return result or None


def compress(x):
    content = lang.text['prompt.compress']
    messages = list(x)
    messages.append({
        "role": "user",
        "content": content
    })
    reply = bot.reply(messages)
    text = _reply_text(reply)
    if text is None:
        return None, _err_text(reply, '压缩结果为空')
    return text, None


def analyse():
    data = _load_mem()
    if not data:
        return '当前记忆为空'
    f = ''
    for k, y in data.items():
        f += f'{k}=>{y}\n'
    content = f'''{lang.text['prompt.analyse']}\n{f}
'''
    c = [{
        "role": "user",
        "content": content
    }]
    reply = bot.reply(c)
    text = _reply_text(reply)
    if text is None:
        return _err_text(reply, '分析结果为空')
    parsed = _parse_pairs(text)
    if not parsed:
        return '分析结果未解析到有效记忆，已保留原表'
    _write_mem(parsed)
    return None


def save(x):
    content = lang.text['prompt.memory']
    messages = list(x)
    messages.append({
        "role": "user",
        "content": content
    })
    reply = bot.reply(messages)
    text = _reply_text(reply)
    if text is None:
        return _err_text(reply, '记忆抽取结果为空')
    parsed = _parse_pairs(text)
    if not parsed:
        return '未解析到有效记忆，已保留原表'
    mem_save(parsed)
    return None


def state_load():
    try:
        with open(STATE_PATH, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def state_save(d):
    try:
        with open(STATE_PATH, 'w', encoding='utf-8') as f:
            json.dump(d, f, indent=4, ensure_ascii=False)
    except Exception:
        pass


def last_summary_ts():
    try:
        return float(state_load().get('last_summary_ts') or 0)
    except Exception:
        return 0.0


def touch_summary(ts=None):
    d = state_load()
    d['last_summary_ts'] = float(ts if ts is not None else time.time())
    d['last_summary_time'] = time.strftime('%Y-%m-%d %H:%M:%S')
    state_save(d)


def auto_due(interval=86400):
    last = last_summary_ts()
    if last <= 0:
        return True
    return (time.time() - last) >= interval


def _content_text(content):
    if content is None:
        return ''
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for i in content:
            if isinstance(i, dict):
                if i.get('type') == 'text':
                    out.append(i.get('text', ''))
                else:
                    out.append(f"[{i.get('type')}]")
            else:
                out.append(str(i))
        return ''.join(out)
    return str(content)


def _clip(text, limit):
    text = text or ''
    if len(text) <= limit:
        return text
    return text[:limit] + f'\n...[截断，共 {len(text)} 字]'


def list_logs():
    out = []
    if os.path.exists('./logs'):
        for name in os.listdir('./logs'):
            if not name.endswith('.json'):
                continue
            if name.endswith('_node.json') or name.endswith('_tool.json'):
                continue
            out.append(name[:-5])
    return out


def latest_log_ts():
    ts_list = list_logs()
    if not ts_list:
        return None
    try:
        ts_list.sort(key=lambda t: os.path.getmtime(f'./logs/{t}.json'))
    except Exception:
        pass
    return ts_list[-1]


def _load_log_view(ts):
    with open(f'./logs/{ts}.json', encoding='utf-8') as f:
        messages = json.load(f)
    view = None
    node_path = f'./logs/{ts}_node.json'
    if os.path.exists(node_path):
        try:
            with open(node_path, encoding='utf-8') as f:
                node = json.load(f)
            m = node.get('__msg__')
            if (isinstance(m, list) and m
                    and all(isinstance(i, int) and 0 <= i < len(messages) for i in m)):
                view = m
        except Exception:
            view = None
    if view is None:
        view = list(range(len(messages)))
    return [messages[i] for i in view]


def _split_events(messages):
    events = []
    cur = None
    for idx, m in enumerate(messages):
        if not isinstance(m, dict):
            continue
        if idx == 0 and m.get('role') == 'system':
            continue
        role = m.get('role')
        text = _content_text(m.get('content'))
        if role == 'user':
            if text.lstrip().startswith(_TOOL_FB_PREFIXES):
                if cur is not None:
                    cur['tool'].append(text)
                continue
            if cur is not None:
                events.append(cur)
            cur = {'user': text, 'agent': [], 'tool': []}
        elif role == 'system':
            if cur is None:
                cur = {'user': '', 'agent': [], 'tool': []}
            cur['agent'].append(text)
    if cur is not None:
        events.append(cur)
    return events


def archive(ts=None):
    if not ts:
        ts = latest_log_ts()
    if not ts:
        return None, lang.lang['cnmd.mem.long.nolog']
    if not os.path.exists(f'./logs/{ts}.json'):
        return None, f"{lang.lang['cnmd.mem.long.nolog']}{ts}"
    try:
        messages = _load_log_view(ts)
    except Exception as e:
        return None, f'{type(e).__name__}: {e}'

    events = _split_events(messages)
    if not events:
        return None, lang.lang['cnmd.mem.long.empty']

    try:
        os.makedirs(MEMDIR, exist_ok=True)
    except Exception as e:
        return None, f'{type(e).__name__}: {e}'

    md_path = f'{MEMDIR}/{ts}.md'
    lines = [
        f'# 会话归档 {ts}',
        '',
        f'- 归档时间: {time.strftime("%Y-%m-%d %H:%M:%S")}',
        f'- 事件数: {len(events)}',
        ''
    ]
    for idx, ev in enumerate(events):
        lines.append(f'## 事件 {idx}')
        if ev['user']:
            lines.append('**用户**:')
            lines.append(_clip(ev['user'], MEM_LIMIT))
        if ev['agent']:
            lines.append('**Agent**:')
            lines.append(_clip('\n'.join(ev['agent']), MEM_LIMIT))
        if ev['tool']:
            lines.append('**工具**:')
            lines.append(_clip('\n'.join(ev['tool']), MEM_LIMIT))
        lines.append('')
    try:
        with open(md_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
    except Exception as e:
        return None, f'{type(e).__name__}: {e}'

    model_name = 'none'
    embedding = None
    try:
        import src.tools.embedding as embedding
        if embedding.available():
            model_name = embedding.MODEL_NAME
    except Exception:
        embedding = None

    chunks = []
    for idx, ev in enumerate(events):
        text = '\n'.join(x for x in (ev['user'], '\n'.join(ev['agent'])) if x)
        if not text.strip():
            continue
        text = _clip(text, CHUNK_LIMIT)
        item = {
            'i': idx,
            'section': f'事件 {idx}',
            'head': text.replace('\n', ' ')[:120]
        }
        if embedding is not None and model_name != 'none':
            try:
                v = embedding.embed(text)
                if v is not None:
                    item['vec'] = v
            except Exception:
                pass
        chunks.append(item)

    vec_path = f'{MEMDIR}/{ts}.vec.json'
    try:
        with open(vec_path, 'w', encoding='utf-8') as f:
            json.dump({
                'model': model_name,
                'ts': ts,
                'file': f'database/memories/{ts}.md',
                'chunks': chunks
            }, f, ensure_ascii=False)
    except Exception:
        pass

    return md_path, None


def recall(query, top_k=None):
    if not query or not query.strip():
        return []
    if not os.path.exists(MEMDIR):
        return []
    cfg = _config()
    if top_k is None:
        try:
            top_k = int(cfg.get('memory_top_k', 3) or 3)
        except Exception:
            top_k = 3
    try:
        thr = float(cfg.get('memory_threshold_bge', 0.45))
    except Exception:
        thr = 0.45

    try:
        import src.tools.embedding as embedding
        if not embedding.available():
            return []
        qv = embedding.embed(query)
        if qv is None:
            return []
        np = embedding._state['np']
    except Exception:
        return []

    q = np.asarray(qv, dtype=np.float32)
    hits = []
    for name in sorted(os.listdir(MEMDIR)):
        if not name.endswith('.vec.json'):
            continue
        path = os.path.join(MEMDIR, name)
        try:
            with open(path, encoding='utf-8') as f:
                d = json.load(f)
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        file = d.get('file') or f'database/memories/{name[:-9]}.md'
        for c in d.get('chunks', []):
            if not isinstance(c, dict) or not isinstance(c.get('vec'), list):
                continue
            try:
                score = float(np.dot(q, np.asarray(c['vec'], dtype=np.float32)))
            except Exception:
                continue
            if score >= thr:
                hits.append((file, c.get('section', ''), score, c.get('head', '')))
    hits.sort(key=lambda x: -x[2])
    return hits[:top_k]