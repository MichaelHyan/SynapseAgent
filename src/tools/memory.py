import json
import os
import shutil
import src.tools.bot as bot
import src.tools.wordvec as wordvec
import src.tools.lang as lang

MEM_PATH = './database/mem.json'
MEM_BACKUP = './database/mem.json.bk'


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


def mem_load(target:str):
    data = _load_mem()
    if not data:
        return None
    target = target.strip().split()
    match_result = wordvec.target(target)
    result = ''
    for i in match_result:
        if i in data:
            result += f'{i}:{data[i]}\n'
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