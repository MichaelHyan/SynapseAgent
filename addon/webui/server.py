# -*- coding: utf-8 -*-
"""SynapseAgent Web UI（纯网络通道）

与 live2d / QQ / wechat 完全一致的上游协议：

  ping                  连通性测试
  ask                   投递一条消息，返回该轮唯一的 ts
  answer_by_ts          只按自己的 ts 取回复
  answer_by_ts(假 ts)   无副作用读取后端工况（供状态栏用）

急停 / 节点 / 重置等操作一律以内联指令形式经 ask 下发
（#pause、#node save|load|delete、#bot reset、#bot reasoning、#bot prompt）。

**本进程不导入 CNMD、不自建引擎、不读写主程序配置文件**：所有对话与指令都通过
http://127.0.0.1:56700/cnmd 与主程序交互。因此：
  * 同一份对话历史归主程序管理，web 只是另一个入口
  * 端口被占用时主程序不启用 HTTP，web 会显示「后端未连接」，这是预期行为
  * 模型 / API Key / 系统开关等配置一律不在本界面维护，请直接改主程序配置或走指令

设备身份：模块级随机 ID（X-Device-Id），进程内不变，退出即失效。
服务端据此把「谁能取走哪条回复」限定在发起方。

节点列表：后端没有只读接口，只能用 `#node list` 指令查询。
按约定**仅在刷新按钮 / 节点操作后**触发，正常对话与状态轮询不发指令。
该次查询的输出不会推进聊天区（标记为内部查询）。
"""

import json
import mimetypes
import os
import re
import sys
import threading
import time
import uuid
import webbrowser
from datetime import datetime

import requests
from flask import Flask, jsonify, request, send_from_directory
from flask_socketio import SocketIO, emit

# ── 路径 ──────────────────────────────────────────────────────────────

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.dirname(WEB_DIR)           # addon/
PROJECT_DIR = os.path.dirname(ADDON_DIR)       # SynapseAgent/

# ── 上游（主程序内置 HTTP 服务）────────────────────────────────────────

UPSTREAM = 'http://127.0.0.1:56700/cnmd'
REQUEST_TIMEOUT = 15

#: 本进程的随机设备标识：插件启动时生成一次，进程退出即失效。
DEVICE_ID = 'web-' + uuid.uuid4().hex[:12]
HEADERS = {'Content-Type': 'application/json; charset=utf-8',
           'X-Device-Id': DEVICE_ID}
_TOKEN = (os.environ.get('SYNAPSE_TOKEN') or '').strip()
if _TOKEN:
    HEADERS['X-Synapse-Token'] = _TOKEN

#: 用拼接构造标签，避免源码里出现字面量工具标签
_TAG_OPEN = '<' + 'tool_call>'
_TAG_CLOSE = '<' + '/' + 'tool_call>'

# ── Flask / SocketIO ─────────────────────────────────────────────────

app = Flask(__name__, static_folder='static', template_folder='static')
app.config['SECRET_KEY'] = uuid.uuid4().hex
socketio = SocketIO(app, cors_allowed_origins='*', async_mode='threading')

# ── 运行时状态 ────────────────────────────────────────────────────────

_state_lock = threading.Lock()
_internal = {}              # ts -> {'text': str, 'done': Event}  内部查询占位
_settings = {'allow_reasoning': False}
_node_cache = {'nodes': [], 'at': 0.0}
_NODE_DEBOUNCE = 1.5        # 节点查询最小间隔（秒）
_TURN_TIMEOUT = 300.0       # 单轮最长等待（秒）

# ================================================================ 上游调用

def _post(method, **params):
    """调用上游，返回 result 字典；失败返回 None（不抛异常）。"""
    body = {'method': method}
    if params:
        body['params'] = params
    try:
        resp = requests.post(
            UPSTREAM,
            data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception:  # noqa: BLE001 - 后端不在线是常态
        return None
    if not isinstance(data, dict):
        return None
    if data.get('ok') is False:
        return None
    result = data.get('result')
    return result if isinstance(result, dict) else data


def _ask(content):
    """投递一条消息，返回该轮的 ts；失败返回空串。"""
    r = _post('ask', content=content)
    if not r:
        return ''
    ts = r.get('ts')
    return str(ts) if ts else ''


_EMPTY_ANSWER = {'ok': False, 'status': 0, 'response': '', 'state': '',
                 'current': '', 'empty': True, 'backend': {}}


def _answer_by_ts(ts):
    """按 ts 取一段输出（归一化字段，恒存在）。"""
    r = _post('answer_by_ts', ts=ts)
    if r is None:
        return dict(_EMPTY_ANSWER)
    try:
        status = int(r.get('status') or 0)
    except (TypeError, ValueError):
        status = 0
    text = r.get('response')
    if text is None:
        text = ''
    elif not isinstance(text, str):
        text = str(text)
    backend = r.get('backend')
    return {
        'ok': True,
        'status': status,
        'response': text,
        'state': str(r.get('state') or ''),
        'current': '' if r.get('current') is None else str(r.get('current')),
        'empty': bool(r.get('empty', not text)),
        'backend': backend if isinstance(backend, dict) else {},
    }


def _probe():
    """无副作用读取后端工况：拿假 ts 问 answer_by_ts，后端回 expired 但照带回 backend。"""
    info = _answer_by_ts('0')
    backend = info.get('backend') or {}
    try:
        pending = int(backend.get('pending') or 0)
    except (TypeError, ValueError):
        pending = 0
    return {
        'ok': bool(info['ok']),
        'cnm': int(backend.get('cnm') or 0),
        'worker': bool(backend.get('worker')),
        'pending': pending,
        'msgStack': int(backend.get('msg_stack') or 0),
    }


# ================================================================ 文本处理

def _strip_tags(text):
    """去掉工具调用标签，返回可显示文本。"""
    if not text:
        return ''
    out = []
    i = 0
    while True:
        s = text.find(_TAG_OPEN, i)
        if s < 0:
            out.append(text[i:])
            break
        out.append(text[i:s])
        e = text.find(_TAG_CLOSE, s)
        if e < 0:
            break
        i = e + len(_TAG_CLOSE)
    return ''.join(out)


def _msg_id():
    return str(uuid.uuid4())[:8]


def _now():
    return datetime.now().isoformat()


def _emit_message(text, msg_type='assistant'):
    """把一段输出推给前端，按前缀区分类型（沿用旧 server 的约定）。"""
    if not text:
        return
    socketio.emit('new_message', {
        'id': _msg_id(),
        'user_id': 'assistant' if msg_type == 'assistant' else 'system',
        'content': text,
        'timestamp': _now(),
        'type': msg_type,
    })


def _dispatch_chunk(raw):
    """按旧 web 的约定解析一段输出并上屏。

    reasoning: 前缀 -> thinking
    [U] -> system，[D] -> debug，[A] -> assistant（去前缀），其余 -> assistant
    """
    if not raw:
        return
    text = raw
    if text.startswith('reasoning:'):
        body = text[len('reasoning:'):].strip()
        if body:
            socketio.emit('thinking', {'content': body[:200], 'timestamp': _now()})
            _emit_message(body, 'thinking')
        return
    msg_type = 'assistant'
    if text.startswith('[U]'):
        msg_type = 'system'
        text = text[3:].strip()
    elif text.startswith('[D]'):
        msg_type = 'debug'
        text = text[3:].strip()
    elif text.startswith('[A]'):
        text = text[3:].strip()
    text = _strip_tags(text)
    while '\n\n\n' in text:
        text = text.replace('\n\n\n', '\n\n')
    if text.strip():
        _emit_message(text.strip(), msg_type)


# ================================================================ 轮次轮询

def _poll_turn(ts, internal=False):
    """拉取某个世代的所有输出，直到该世代回到待机。

    @param ts: ask 返回的世代号
    @param internal: 内部查询（节点列表等），内容收集进 _internal 而不上屏
    """
    holder = _internal.get(ts) if internal else None
    buf = []
    idle = 0
    deadline = time.time() + _TURN_TIMEOUT
    processing_sent = False

    if not internal:
        socketio.emit('processing', {'active': True})
        processing_sent = True

    try:
        while time.time() < deadline:
            info = _answer_by_ts(ts)
            if not info['ok']:
                time.sleep(1.0)
                continue

            text = info['response']
            if text:
                idle = 0
                if internal:
                    buf.append(text)
                else:
                    _dispatch_chunk(text)
            else:
                idle += 1

            state = info['state']
            # status==0 已是「done 且无残留」；终态同样收工
            if info['status'] == 0 or state in ('done', 'expired', 'foreign'):
                if internal or idle >= 1:
                    break
            if state in ('expired', 'foreign'):
                break

            time.sleep(0.3 if text else 1.0)
    finally:
        if internal and holder is not None:
            holder['text'] = ''.join(buf)
            holder['done'].set()
        if processing_sent:
            probe = _probe()
            socketio.emit('processing', {
                'active': bool(probe['worker'] or probe['pending']),
            })


def _start_turn(content):
    """投递一条消息并在后台开始轮询。返回 ts（失败为空串）。"""
    ts = _ask(content)
    if not ts:
        _emit_message('[Error] 后端未连接或未返回时间戳（端口 56700 被占用时主程序会关闭 HTTP）',
                      'system')
        return ''
    threading.Thread(target=_poll_turn, args=(ts,), daemon=True,
                     name='turn-' + ts).start()
    return ts


def _internal_ask(content, timeout=_TURN_TIMEOUT):
    """内部指令查询：输出不上屏，阻塞返回拼好的文本。

    用于节点列表等「需要结果但不该污染对话」的场景。
    """
    ts = _ask(content)
    if not ts:
        return ''
    holder = {'text': '', 'done': threading.Event()}
    with _state_lock:
        _internal[ts] = holder
    try:
        _poll_turn(ts, internal=True)
        holder['done'].wait(timeout=5)
        return holder['text']
    finally:
        with _state_lock:
            _internal.pop(ts, None)


# ================================================================ 节点列表

_NODE_LINE = re.compile(r'^(?P<name>.+?) \[(?P<idx>[0-9,\-]+)\]$')


def _parse_nodes(text):
    """解析 `#node list` 的输出为 [{'name','indices'}]。

    输出形如：
        [U] 节点列表:
        init [0]
        分支A [0-5]
    """
    nodes = []
    seen = set()
    for line in _strip_tags(text).splitlines():
        line = line.rstrip()
        if not line:
            continue
        m = _NODE_LINE.match(line.strip())
        if not m:
            continue
        name = m.group('name').strip()
        if not name or name in seen:
            continue
        seen.add(name)
        nodes.append({'name': name, 'indices': m.group('idx')})
    return nodes


def _fetch_nodes(force=False):
    """查询节点列表（带防抖缓存）。

    仅在刷新按钮 / 节点操作后被调用；正常对话与状态轮询不会触发。
    """
    now = time.time()
    if not force and _node_cache['nodes'] and (now - _node_cache['at']) < _NODE_DEBOUNCE:
        return _node_cache['nodes']
    text = _internal_ask('#node list')
    nodes = _parse_nodes(text)
    if nodes:
        _node_cache['nodes'] = nodes
        _node_cache['at'] = time.time()
    return nodes


# ================================================================ HTTP 路由

@app.route('/')
def index():
    return send_from_directory('static', 'index.html')


@app.route('/api/files')
def list_files():
    path = request.args.get('path', '')
    if not path:
        path = PROJECT_DIR
    try:
        items = []
        for name in sorted(os.listdir(path)):
            full = os.path.join(path, name)
            is_dir = os.path.isdir(full)
            size = 0 if is_dir else os.path.getsize(full)
            items.append({'name': name, 'path': full, 'is_dir': is_dir, 'size': size})
        return jsonify({'path': path, 'items': items})
    except Exception as e:  # noqa: BLE001
        return jsonify({'error': str(e), 'path': path, 'items': []}), 400


@app.route('/api/file')
def read_file():
    path = request.args.get('path', '')
    try:
        size = os.path.getsize(path)
        if size > 2 * 1024 * 1024:
            return jsonify({'error': 'File too large (>2MB)'}), 400
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()
        return jsonify({'path': path, 'content': content, 'size': size})
    except Exception as e:  # noqa: BLE001
        return jsonify({'error': str(e)}), 400


@app.route('/api/file/save', methods=['POST'])
def save_file():
    data = request.json or {}
    path = data.get('path', '')
    content = data.get('content', '')
    try:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return jsonify({'success': True})
    except Exception as e:  # noqa: BLE001
        return jsonify({'error': str(e)}), 400


@app.route('/api/file/raw')
def raw_file():
    path = request.args.get('path', '')
    if not path or not os.path.exists(path):
        return '', 404
    mime = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    return send_from_directory(os.path.dirname(path), os.path.basename(path), mimetype=mime)


@app.route('/api/node/list')
def node_list():
    """节点列表：仅在刷新/节点操作后被调用（内部指令，不上屏）。"""
    nodes = _fetch_nodes()
    return jsonify({'nodes': nodes})


@app.route('/api/node/delete', methods=['POST'])
def node_delete():
    data = request.json or {}
    names = data.get('names', [])
    deleted = []
    for name in names:
        if not name or name == 'init':
            continue
        _internal_ask('#node delete ' + name)
        deleted.append(name)
    _node_cache['at'] = 0.0
    return jsonify({'success': True, 'deleted': deleted})


@app.route('/api/status')
def get_status():
    """工况快照：用假 ts 探测，不产生任何对话动作。"""
    probe = _probe()
    return jsonify({
        'processing': bool(probe['worker'] or probe['pending']),
        'engine_ready': probe['ok'],
        'node_count': len(_node_cache['nodes']),
        'msg_count': 0,
        'queue_len': probe['pending'],
        'allow_reasoning': bool(_settings['allow_reasoning']),
    })


# ================================================================ SocketIO 事件

@socketio.on('connect')
def handle_connect():
    emit('connected', {'client_id': _msg_id()})
    probe = _probe()
    if not probe['ok']:
        emit('system_notice', {
            'type': 'error',
            'msg': '后端未连接：请确认 SynapseAgent 已启动且 56700 端口可用',
        })


@socketio.on('send_message')
def handle_send_message(data):
    message = (data or {}).get('message', '').strip()
    if not message:
        return
    # 本地记录推理开关（后端没有只读查询口）
    if message.startswith('#bot reasoning'):
        arg = message[len('#bot reasoning'):].strip().lower()
        _settings['allow_reasoning'] = arg in ('on', 'true', '1')
    socketio.emit('new_message', {
        'id': _msg_id(), 'user_id': 'user',
        'content': message, 'timestamp': _now(), 'type': 'user',
    })
    _start_turn(message)
    # 节点类指令会改变节点表，稍后刷新一次（内部查询，不上屏）
    if message.startswith('#node ') or message == '#bot reset':
        def _refresh():
            time.sleep(1.0)
            _node_cache['at'] = 0.0
            socketio.emit('nodes_updated', {'nodes': _fetch_nodes(force=True)})
        threading.Thread(target=_refresh, daemon=True, name='node-refresh').start()


@socketio.on('pause')
def handle_pause():
    _ask('#pause')   # #pause 不入队、不产生世代，无需轮询
    socketio.emit('new_message', {
        'id': _msg_id(), 'user_id': 'system',
        'content': '[U] Agent paused', 'timestamp': _now(), 'type': 'system',
    })


@socketio.on('node_action')
def handle_node_action(data):
    data = data or {}
    action = data.get('action', '')
    name = data.get('name', '')
    if action == 'load' and name:
        _start_turn('#node load ' + name)
    elif action == 'save' and name:
        _internal_ask('#node save ' + name)
    elif action == 'delete':
        names = data.get('names') or ([name] if name else [])
        for n in names:
            if n and n != 'init':
                _internal_ask('#node delete ' + n)
    else:
        return
    _node_cache['at'] = 0.0
    socketio.emit('nodes_updated', {'nodes': _fetch_nodes(force=True)})


@socketio.on('reset_engine')
def handle_reset_engine():
    _internal_ask('#bot reset')
    _node_cache['at'] = 0.0
    socketio.emit('nodes_updated', {'nodes': _fetch_nodes(force=True)})
    _emit_message('[U] 已重置引擎', 'system')


# ================================================================ 入口

def _acquire_single_instance(name='SynapseAgent-WebUI-Mutex'):
    """Windows 命名互斥体单实例锁，进程退出自动释放。非 Windows 恒返回 True。"""
    global _INSTANCE_MUTEX
    if sys.platform != 'win32':
        return True
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = (
            wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = k32.CreateMutexW(None, False, 'Global' + chr(92) + name)
        if not handle:
            return True
        if ctypes.get_last_error() == 183:
            k32.CloseHandle(handle)
            return False
        _INSTANCE_MUTEX = handle
        return True
    except Exception:  # noqa: BLE001
        return True


_INSTANCE_MUTEX = None
_OPEN_BROWSER = os.environ.get('SYNAPSE_WEBUI_OPEN', '1').lower() not in ('0', 'false', 'no')


def main():
    # 参数：端口 / --open / --no-open
    port = 5001
    open_browser = _OPEN_BROWSER
    for arg in sys.argv[1:]:
        if arg == '--no-open':
            open_browser = False
        elif arg == '--open':
            open_browser = True
        elif arg.isdigit():
            port = int(arg)

    if not _acquire_single_instance():
        print('  [ADDON] Web UI 已在运行，本次启动退出（避免抢占端口 %d）' % port)
        return

    print()
    print('  ' + '=' * 40)
    print('  SynapseAgent Web UI（网络通道）')
    print('  上游: %s' % UPSTREAM)
    print('  设备: %s' % DEVICE_ID)
    print('  本地: http://localhost:%d' % port)
    print('  ' + '=' * 40)
    print()

    probe = _probe()
    if probe['ok']:
        print('  [OK] 后端在线')
    else:
        print('  [!] 后端未连接：请先启动 SynapseAgent（端口 56700）')

    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open('http://localhost:%d/' % port)).start()
    socketio.run(app, host='0.0.0.0', port=port, debug=False,
                 allow_unsafe_werkzeug=True)


if __name__ == '__main__':
    main()
