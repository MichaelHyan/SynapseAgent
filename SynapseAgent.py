import os as _os, sys as _sys
if __name__ == "__main__":
    _ROOT = _os.path.dirname(_os.path.abspath(__file__))
    if _ROOT not in _sys.path:
        _sys.path.insert(0, _ROOT)
    _os.chdir(_ROOT)

import src.tools.guide as guide
import src.main.CNMD as CNMD
import threading, time, copy, os, sys, argparse, queue, json, socket, subprocess, secrets
import ctypes
import unicodedata
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from src.tools import lang
from src.tools import memory
from src.tools.color_utils import Color

# ================================================================ 基础参数
parser = argparse.ArgumentParser()
parser.add_argument('name', nargs='?', default='agent_base')
args = parser.parse_args()

cnm = CNMD.CNMD(args.name)

# 网络参数（单端口）
try:
    HOST = str(cnm.config.get('HOST', '127.0.0.1'))
    PORT = int(cnm.config.get('PORT', 56700))
except Exception:
    HOST = '127.0.0.1'
    PORT = 56700
PATH = "/cnmd"


def _read_dotenv(path='./.env'):
    """极简 .env 解析（KEY=VALUE）。"""
    out = {}
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                k, v = line.split('=', 1)
                k, v = k.strip(), v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                    v = v[1:-1]
                out[k] = v
    except Exception:
        pass
    return out


# 插件访问凭证（可选）：.env 的 PLUGIN_TOKEN，留空即不校验，行为与原来完全一致。
# 启动插件时以 SYNAPSE_TOKEN 注入它们的环境变量。
PLUGIN_TOKEN = (_read_dotenv().get('PLUGIN_TOKEN')
                or os.environ.get('PLUGIN_TOKEN') or '').strip()

# 插件目录
ADDON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'addon')

# 网络端暂停指令：#p / #pause —— 不入队，直接释放 mslock
_PAUSE_CMDS = ("#p", "#pause")

BAR = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'

# Ctrl+P 急停信号的哨兵值（正常输入不可能产生该串）
PAUSE_SIGNAL = '\x00__SYNAPSE_PAUSE__'

# ================================================================ 跨平台终端辅助
#   Windows：msvcrt 逐字符读取 + kernel32 控制台光标定位
#   Linux  ：termios 关闭规范模式/回显/ICRNL + ANSI 转义序列控制光标
IS_WIN = (os.name == 'nt')


def _char_width(c):
    return 2 if unicodedata.east_asian_width(c) in ('W', 'F') else 1


def _display_width(s):
    return sum(_char_width(c) for c in s)


if IS_WIN:
    import msvcrt

    _kernel32 = ctypes.windll.kernel32

    class _COORD(ctypes.Structure):
        _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

    class _SMALL_RECT(ctypes.Structure):
        _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short),
                    ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]

    class _CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
        _fields_ = [("dwSize", _COORD),
                    ("dwCursorPosition", _COORD),
                    ("wAttributes", ctypes.c_ushort),
                    ("srWindow", _SMALL_RECT),
                    ("dwMaximumWindowSize", _COORD)]

    _kernel32.GetStdHandle.argtypes = [ctypes.c_uint32]
    _kernel32.GetStdHandle.restype = ctypes.c_void_p
    _hout = _kernel32.GetStdHandle(0xFFFFFFF5)  # STD_OUTPUT_HANDLE = -11

    _kernel32.GetConsoleScreenBufferInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CONSOLE_SCREEN_BUFFER_INFO)]
    _kernel32.GetConsoleScreenBufferInfo.restype = ctypes.c_int
    _kernel32.SetConsoleCursorPosition.argtypes = [ctypes.c_void_p, _COORD]
    _kernel32.SetConsoleCursorPosition.restype = ctypes.c_int

    def _get_cursor():
        info = _CONSOLE_SCREEN_BUFFER_INFO()
        _kernel32.GetConsoleScreenBufferInfo(_hout, ctypes.byref(info))
        return info.dwCursorPosition.X, info.dwCursorPosition.Y

    def _set_cursor(x, y):
        _kernel32.SetConsoleCursorPosition(_hout, _COORD(x, y))

    # 回调到上一行末尾（跨行退格）
    def _back_to_prev_line_end(prev_line):
        _, y = _get_cursor()
        _set_cursor(_display_width(prev_line), y - 1)

    def _getch():
        return msvcrt.getwch()

    def _flush_escape():
        msvcrt.getwch()

    # Windows 语义：普通回车 \r 换行，Ctrl+Enter（\n）提交
    _KEY_SUBMIT = '\n'
    _KEY_NEWLINE = '\r'

else:
    import termios
    import select
    import atexit

    _stdin_fd = sys.stdin.fileno()
    _term_state = {'saved': None}

    def _enter_cbreak():
        """关闭规范模式/回显，并关闭 ICRNL 以便区分 Enter(\\r) 与 Ctrl+J(\\n)。
        保留 OPOST|ONLCR，保证 print 换行正常；保留 ISIG，Ctrl+C 仍可中断。"""
        if _term_state['saved'] is not None:
            return
        saved = termios.tcgetattr(_stdin_fd)
        _term_state['saved'] = saved
        new = termios.tcgetattr(_stdin_fd)
        new[0] &= ~termios.ICRNL          # iflag
        new[3] &= ~(termios.ICANON | termios.ECHO)  # lflag
        new[6][termios.VMIN] = 1
        new[6][termios.VTIME] = 0
        termios.tcsetattr(_stdin_fd, termios.TCSADRAIN, new)

    def _leave_cbreak():
        saved = _term_state['saved']
        if saved is None:
            return
        try:
            termios.tcsetattr(_stdin_fd, termios.TCSADRAIN, saved)
        except Exception:
            pass
        _term_state['saved'] = None

    atexit.register(_leave_cbreak)

    def _read_bytes(n):
        data = b''
        while len(data) < n:
            r, _, _ = select.select([_stdin_fd], [], [], 0.2)
            if not r:
                continue
            chunk = os.read(_stdin_fd, n - len(data))
            if not chunk:
                break
            data += chunk
        return data

    def _getch():
        """读取一个字符（自动拼接 UTF-8 多字节）"""
        _enter_cbreak()
        b = _read_bytes(1)
        if not b:
            return ''
        lead = b[0]
        if lead < 0x80:
            return b.decode('latin-1')
        if lead >> 5 == 0b110:
            need = 1
        elif lead >> 4 == 0b1110:
            need = 2
        elif lead >> 3 == 0b11110:
            need = 3
        else:
            need = 0
        if need:
            b += _read_bytes(need)
        return b.decode('utf-8', 'replace')

    def _flush_escape():
        """吞掉方向键/功能键的转义序列（ESC [ ... 或 ESC O x）"""
        r, _, _ = select.select([_stdin_fd], [], [], 0.01)
        if not r:
            return
        c1 = os.read(_stdin_fd, 1)
        if c1 in (b'[', b'O'):
            while True:
                r, _, _ = select.select([_stdin_fd], [], [], 0.01)
                if not r:
                    break
                c = os.read(_stdin_fd, 1)
                if c.isalpha() or c == b'~':
                    break

    def _back_to_prev_line_end(prev_line):
        """ANSI：上移一行 + 回到行首 + 右移到上一行末尾"""
        w = _display_width(prev_line)
        sys.stdout.write('\033[1A\r')
        if w > 0:
            sys.stdout.write(f'\033[{w}C')

    # Linux 语义：Enter（\r）提交，Ctrl+J（\n）换行
    _KEY_SUBMIT = '\r'
    _KEY_NEWLINE = '\n'


def read_input_block():
    """逐字符读取：可换行编辑，专用键提交，Ctrl+P 急停。
    Windows：\\r 换行 / Ctrl+Enter(\\n) 提交
    Linux  ：Ctrl+J(\\n) 换行 / Enter(\\r) 提交
    返回提交的文本（含换行）或 PAUSE_SIGNAL。
    """
    text = ''
    while True:
        ch = _getch()
        if ch == '':
            continue
        if ch == '\x1b':                # ESC：功能键/方向键序列，整体吞掉
            _flush_escape()
            continue
        if ch == '\x03':                # Ctrl+C
            raise KeyboardInterrupt
        if ch == '\x10':                # Ctrl+P：急停，立即返回哨兵信号（丢弃半截输入）
            sys.stdout.write('\r\n')
            sys.stdout.flush()
            return PAUSE_SIGNAL
        if ch == _KEY_SUBMIT:           # 提交
            sys.stdout.write('\r\n')
            sys.stdout.flush()
            return text
        if ch == _KEY_NEWLINE:          # 换行
            text += '\n'
            sys.stdout.write('\r\n')
            sys.stdout.flush()
            continue
        if ch in ('\b', '\x7f'):        # 退格（Linux 终端的退格是 0x7f）
            if text == '':
                continue
            if text.endswith('\n'):     # 跨行退格：光标上移回上一行末尾
                prev_line = text[:-1].split('\n')[-1]
                _back_to_prev_line_end(prev_line)
                sys.stdout.flush()
                text = text[:-1]
            else:                       # 行内退格（宽字符占 2 列）
                w = _char_width(text[-1])
                sys.stdout.write('\b' * w + ' ' * w + '\b' * w)
                sys.stdout.flush()
                text = text[:-1]
            continue
        # 普通字符（含中文等宽字符）
        text += ch
        sys.stdout.write(ch)
        sys.stdout.flush()

def print_banner():
    print()
    print(f'{Color.CYAN}{Color.BRIGHT}')
    print(f"{' ' * int((os.get_terminal_size().columns/2-23))}" + r"╭──────────────────────────────────────────╮")
    print(f"{' ' * int((os.get_terminal_size().columns/2-23))}" + r"│     //  \\                               |")
    print(f"{' ' * int((os.get_terminal_size().columns/2-23))}" + r"│     \\  //           SynapseAgent        |")
    print(f"{' ' * int((os.get_terminal_size().columns/2-23))}" + r"│       ||         ────────────────────    |")
    print(f"{' ' * int((os.get_terminal_size().columns/2-23))}" + r"│    //    \\         Think Backward       |")
    print(f"{' ' * int((os.get_terminal_size().columns/2-23))}" + r"│ //  \\  //  \\       And Re:Start!       |")
    print(f"{' ' * int((os.get_terminal_size().columns/2-23))}" + r"│ \\  //  \\  //                           |")
    print(f"{' ' * int((os.get_terminal_size().columns/2-23))}" + r"╰──────────────────────────────────────────╯")
    print(f'{Color.RESET}')
    print(f'{Color.WHITE}{"─" * (os.get_terminal_size().columns-1)}{Color.RESET}')

def _sep():
    try:
        width = os.get_terminal_size().columns - 1
    except OSError:
        width = 60
    return f'{Color.WHITE}{"─" * width}{Color.RESET}'

# ================================================================ 统一任务队列与串行调度
#   两条入口（CLI 输入 / 网络 ask）统一投递到 _pending，元素为 (content, source)
#   全程只有 _queue_worker 一个消费者，保证同一时刻只跑一条任务、共享 cnm 不并发
# ================================================================
_pending = queue.Queue()

# worker 已取走消息、但 cnm.status 尚未变化期间用此标志兜底
_worker_busy = threading.Event()

_POLL = 0.05

# 网络独立缓冲区：模型输出镜像给网络端（与 CLI 各自独立）
#   元素为 (ts, text)：每条输出都归属于产出它的那一次对话
_net_buffer = deque(maxlen=2000)
_net_lock = threading.Lock()

# ===== 时间戳（世代）机制 =====
#   一次对话（一条网络 ask 或一次 CLI 提交）对应一个唯一 ts。
#   worker 取到新任务时把 _current_ts 切到新 ts，旧世代随之封口；
#   _current_ts 不清空，始终保留「最后一次活跃的 ts」。
#   两个结束信号：
#     ① _ts_registry[ts]['done'] == True —— 状态机回到待机（worker 轮末封口）
#     ② _current_ts != ts               —— 时间戳已切换（兜底）
_ts_seq = 0
_ts_lock = threading.RLock()
_current_ts = None
# ts -> {'content', 'source', 'started', 'done', 'created'}
_ts_registry = {}
_TS_MAX = 256

# ===== 设备身份 =====
#   插件启动时随机生成一个 ID，随请求头发来，进程内保持不变。
#   来源优先级：Header X-Device-Id / X-Client-Id > body.device_id > ip:<客户端IP>
#   设备只决定「谁能取走哪条输出」，不参与队列调度。
_DEV_MAX = 256
_DEVICES = {}
_dev_lock = threading.RLock()
_device_local = threading.local()


def _cur_device():
    """当前请求所属设备标识（线程局部，仅 HTTP 处理线程内有值）。"""
    return getattr(_device_local, 'device', None)


def _set_device(device):
    _device_local.device = device


def _clear_device():
    _device_local.device = None


def _touch_device(device, ts=None):
    """登记一次发信，返回该设备是否为本次会话首次出现。"""
    now = time.time()
    with _dev_lock:
        entry = _DEVICES.get(device)
        first = entry is None
        if first:
            entry = {'first_seen': now, 'last_seen': now, 'count': 0, 'last_ts': None}
            _DEVICES[device] = entry
            if len(_DEVICES) > _DEV_MAX:
                stale = sorted(_DEVICES, key=lambda k: _DEVICES[k]['last_seen'])
                for key in stale[:len(_DEVICES) - _DEV_MAX]:
                    if key != device:
                        _DEVICES.pop(key, None)
        entry['last_seen'] = now
        entry['count'] += 1
        if ts is not None:
            entry['last_ts'] = ts
        return first


def _device_busy(device):
    """该设备是否仍有未封口的世代（1=还在跑，0=已待机）。"""
    with _ts_lock:
        for entry in _ts_registry.values():
            if entry.get('device') == device and not entry['done']:
                return 1
    return 0

def _busy():
    """是否还有未完成的工作（用于向网络端汇报 status）。"""
    return (cnm.status != 0
            or _pending.qsize() > 0
            or _worker_busy.is_set()
            or len(_net_buffer) > 0
            or cnm.msg_stack != [])

def _wait_status_0(timeout=None):
    """阻塞等待 cnm.status 回到 0（本轮跑完）。"""
    start = time.time()
    while cnm.status != 0:
        if timeout is not None and (time.time() - start) > timeout:
            return False
        time.sleep(_POLL)
    return True

# ---------------- 时间戳工具 ----------------

def _new_ts():
    """生成单调递增的唯一时间戳：毫秒 + 自增序号。

    不用纯 time.time() 浮点：NTP 回拨会让它倒退，排序就会乱。
    """
    global _ts_seq
    with _ts_lock:
        _ts_seq += 1
        seq = _ts_seq
    return "%d.%d" % (int(time.time() * 1000), seq)

def _register_ts(content, source, device=None):
    """登记一次对话，返回其 ts。超上限时优先淘汰已完成的旧世代。

    device 缺省时：网络来源取当前请求的设备，CLI 来源记为 'cli'。
    """
    if device is None:
        device = 'cli' if source != 'net' else (_cur_device() or 'ip:unknown')
    ts = _new_ts()
    with _ts_lock:
        _ts_registry[ts] = {
            'content': content,
            'source': source,
            'device': device,
            'started': False,
            'done': False,
            'created': time.time(),
        }
        if len(_ts_registry) > _TS_MAX:
            for key in [k for k, v in _ts_registry.items() if v['done']]:
                if len(_ts_registry) <= _TS_MAX:
                    break
                _ts_registry.pop(key, None)
            while len(_ts_registry) > _TS_MAX:
                _ts_registry.pop(next(iter(_ts_registry)), None)
    return ts

def _mark_started(ts):
    with _ts_lock:
        entry = _ts_registry.get(ts)
        if entry is not None:
            entry['started'] = True

def _mark_done(ts):
    with _ts_lock:
        entry = _ts_registry.get(ts)
        if entry is not None:
            entry['done'] = True

def _purge_stale_buffer(new_ts):
    """丢弃已无人认领的残留输出，避免永久阻塞缓冲区。

    只丢两种：
      ① ts 已不在 registry（进程重启 / 被淘汰）—— 谁也取不到；
      ② 已封口（done）且与本世代属于**同一设备** —— 该设备自己开了新一轮，
         它遗留的旧片段已不可能再被它自己认领。
    其它设备的残留一律保留：多设备并行时，别人尚未取完的尾段不能因为
    本设备开了新任务就被清掉（那会丢内容，且它的 status 永远回不到 0）。
    """
    device = None
    with _ts_lock:
        entry = _ts_registry.get(new_ts)
        if entry is not None:
            device = entry.get('device')

    dropped = 0
    with _net_lock:
        for idx in range(len(_net_buffer) - 1, -1, -1):
            item_ts = _net_buffer[idx][0]
            if item_ts == new_ts:
                continue
            with _ts_lock:
                entry = _ts_registry.get(item_ts)
            if entry is None:
                del _net_buffer[idx]
                dropped += 1
                continue
            if entry['done'] and device is not None and entry.get('device') == device:
                del _net_buffer[idx]
                dropped += 1
    if dropped:
        print(f'{Color.YELLOW}[TS]{Color.RESET} 清理了 {dropped} 条陈旧残留输出')

def _backend_snapshot():
    """后端实时工况。仅供诊断，不参与「本轮是否结束」的判定。"""
    return {
        "cnm": int(getattr(cnm, 'status', 0)),
        "worker": _worker_busy.is_set(),
        "pending": _pending.qsize(),
        "msg_stack": len(cnm.msg_stack),
    }

def _wait_idle_full(timeout=None, ignore_worker=False):
    """等待「status 归 0 且 msg_stack 空 且 网络缓冲长度稳定」。

    process_thread 是 0.1s 轮询，status 归 0 时 msg_stack 里可能仍残留
    尚未分发的片段。若不一起等，这些残片会被打成下一个世代的时间戳，
    导致上一世的输出串到下一世。
    """
    start = time.time()
    last_len = -1
    stable = 0
    while True:
        if timeout is not None and (time.time() - start) > timeout:
            return False
        idle = (cnm.status == 0
                and cnm.msg_stack == []
                and (ignore_worker or not _worker_busy.is_set()))
        current = len(_net_buffer)
        if idle and current == last_len:
            stable += 1
            if stable >= 2:
                return True
        else:
            stable = 0
        last_len = current
        time.sleep(_POLL)

def _print_net_input(content):
    """把来自网络端的输入像正常输入一样显示在 CLI。"""
    sys.stdout.write('\r' + ' ' * 30 + '\r')
    sys.stdout.flush()
    print(f'{Color.YELLOW}[NET Input]{Color.RESET} {content}')
    print(_sep())
    sys.stdout.flush()

def _queue_worker():
    """单消费者：串行处理队列中的消息，同一时刻只跑一条。

    每个任务携带自己的 ts：取到即切到新世代（旧世代被时间戳切换所封口），
    本轮跑完后显式把该 ts 标记为 done —— 这是「状态机回到待机」的即时结束信号。
    """
    global _current_ts
    while True:
        content, source, ts = _pending.get()
        _worker_busy.set()
        try:
            # 1) 等上一轮彻底跑完（含 msg_stack 残片）
            _wait_idle_full(ignore_worker=True)
            # 2) 世代切换：本条任务成为当前世代
            _mark_started(ts)
            _current_ts = ts
            # 2.1) 清掉属于「更早已封口世代」的残留输出。
            #      这些输出已无人认领，留在队首会永久阻塞新世代取内容。
            _purge_stale_buffer(ts)
            # 3) 网络来源任务：先在 CLI 显示输入记录
            if source == 'net':
                _print_net_input(content)
            # 4) 投递这一条（同步阻塞直到本轮结束）
            cnm.CNMD(content)
            # 5) 等这一轮真正结束
            _wait_idle_full(ignore_worker=True)
        except Exception as exc:
            print(f'{Color.RED}worker error{Color.RESET}:{exc}')
        finally:
            # 6) 封口：状态机已回到待机，本世代到此为止
            _mark_done(ts)
            _current_ts = ts
            _worker_busy.clear()
            _pending.task_done()

# ================================================================ HTTP 服务（单端口）
_REGISTRY = {}

def method(name=None):
    def deco(func):
        _REGISTRY[name or func.__name__] = func
        return func
    return deco

def dispatch(data):
    if not isinstance(data, dict):
        raise ValueError("Request body has to be a JSON object")

    name = data.get("method")
    func = _REGISTRY.get(name)
    if func is None:
        raise LookupError("Unregistered method: %s" % name)

    params = data.get("params")
    if params is None:
        params = {k: v for k, v in data.items() if k != "method"}

    if isinstance(params, dict):
        return func(**params)
    if isinstance(params, list):
        return func(*params)
    raise ValueError("params must be an object or an array")

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _reply(self, payload, status=200):
        if isinstance(payload, dict):
            payload.setdefault("device", _cur_device())
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _resolve_device(self, data):
        """客户端身份：Header 优先，其次 body / params 的 device_id，最后回落 IP。"""
        for key in ("X-Device-Id", "X-Client-Id"):
            val = (self.headers.get(key) or "").strip()
            if val:
                return val
        if isinstance(data, dict):
            val = data.get("device_id")
            if not val and isinstance(data.get("params"), dict):
                val = data["params"].get("device_id")
            if isinstance(val, str) and val.strip():
                return val.strip()
        ip = self.client_address[0] if self.client_address else "unknown"
        return "ip:" + str(ip)

    def _auth_reject(self, reason, status=401):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
        except Exception:
            pass
        ip = self.client_address[0] if self.client_address else "unknown"
        print(f'{Color.YELLOW}[NET]{Color.RESET} auth failed from {ip}: {reason}')
        self._reply({"ok": False, "error": {"type": "Unauthorized",
                                            "message": reason}}, status)

    def do_POST(self):
        if PLUGIN_TOKEN:
            if (self.headers.get("Origin") or "").strip():
                self._auth_reject("origin not allowed", 403)
                return
            _ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if _ctype != "application/json":
                self._auth_reject("content-type must be application/json", 415)
                return
            _token = (self.headers.get("X-Synapse-Token") or "").strip()
            if not _token or not secrets.compare_digest(_token, PLUGIN_TOKEN):
                self._auth_reject("missing or invalid token", 401)
                return
        if urlparse(self.path).path.rstrip("/") not in ("", PATH):
            self._reply({"ok": False, "error": {"type": "NotFound",
                                                "message": "unknown path: %s" % self.path}}, 404)
            return
        _clear_device()
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            data = json.loads(raw)
            _set_device(self._resolve_device(data))
            self._reply({"ok": True, "result": dispatch(data)})
        except Exception as exc:
            self._reply({"ok": False, "error": {"type": type(exc).__name__,
                                                "message": str(exc)}}, 400)
        finally:
            _clear_device()

    def log_message(self, fmt, *args):
        pass

@method()
def ping():
    return {
        "status": 0,
        "response": ""
    }

@method()
def ask(content: str):
    # #p / #pause：无视是否在跑，直接释放 mslock，且不入队
    if isinstance(content, str) and content.strip().lower() in _PAUSE_CMDS:
        cnm.mslock = False
        return {
            "status": cnm.status,
            "response": "paused",
            "ts": None
        }
    # 设备身份：本次会话内固定，用于取回复时的归属校验
    device = _cur_device() or 'ip:unknown'
    # 登记本次对话，拿到唯一时间戳（source='net' 才会镜像到 _net_buffer）
    ts = _register_ts(content, 'net', device)
    # 记录该设备的活动（含最近一次 ts）；first_time 表示本会话首次发信
    first = _touch_device(device, ts)
    # 投递到统一队列，由唯一 worker 串行执行
    _pending.put((content, 'net', ts))
    return {
        "status": 1,
        "response": "",
        "ts": ts,
        "device": device,
        "first_time": first
    }

@method()
def answer(type='rp'):
    """旧式取回复接口，现在按设备隔离。

    type=rp：只取本设备最早的一条；没有则回 state=idle + empty=true
             （即「无等待消息」，调用方据此不必再轮询等待）。
    type=rl：只收集本设备的全部条目，其它设备的输出原样留在缓冲里。

    status 以本设备视角判定：本设备仍有未封口世代或未取走的片段 → 1。
    """
    dev = _cur_device() or 'ip:unknown'

    if type == 'rp':
        item = _device_take_first(dev)
        if item is not None:
            ts, resp = item
            return {
                "status": 1 if _device_state(dev) else 0,
                "response": resp,
                "ts": ts,
                "device": dev,
                "state": "running",
                "empty": False,
            }
        return {
            "status": _device_state(dev),
            "response": "",
            "ts": None,
            "device": dev,
            "state": "idle",
            "empty": True,
        }

    if type == 'rl':
        items = _device_take_all(dev)
        return {
            "status": _device_state(dev),
            "response": '\n'.join(str(x[1]) for x in items),
            "ts": [x[0] for x in items],
            "device": dev,
            "state": "running" if items else "idle",
            "empty": not items,
        }

    return {
        "status": 0,
        "response": "Unknown type",
        "ts": None,
        "device": dev,
        "state": "error",
        "empty": True,
    }


def _buffer_take(ts):
    """取走该 ts 在输出缓冲中的首条内容；没有则返回空串。

    不再假设命中项一定在队首：多设备并行后，别的设备尚未取走的条目
    会排在前面，只看队首会让后来者永远取不到自己的内容。
    """
    with _net_lock:
        for idx, item in enumerate(_net_buffer):
            if item[0] == ts:
                chunk = item[1]
                del _net_buffer[idx]
                return chunk
    return ""


def _buffer_has(ts):
    """缓冲中是否还留有该 ts 的片段。"""
    with _net_lock:
        for item in _net_buffer:
            if item[0] == ts:
                return True
    return False


def _device_state(device):
    """该设备是否仍在作答（1）或已空闲（0）。

    判据：还有未封口的世代，或缓冲里仍压着它尚未取走的片段。
    """
    if device is None:
        return 0
    if _device_busy(device):
        return 1
    with _ts_lock:
        own = {k for k, v in _ts_registry.items() if v.get('device') == device}
    if not own:
        return 0
    with _net_lock:
        for item in _net_buffer:
            if item[0] in own:
                return 1
    return 0


def _device_own_ts(device):
    """该设备登记过的全部 ts 集合。"""
    with _ts_lock:
        return {k for k, v in _ts_registry.items() if v.get('device') == device}


def _device_take_first(device):
    """取走属于该设备的最早一条输出；没有则返回 None。"""
    own = _device_own_ts(device)
    if not own:
        return None
    with _net_lock:
        for idx, item in enumerate(_net_buffer):
            if item[0] in own:
                hit = _net_buffer[idx]
                del _net_buffer[idx]
                return hit
    return None


def _device_take_all(device):
    """取走该设备当前所有输出，其它设备的条目原样保留。"""
    own = _device_own_ts(device)
    if not own:
        return []
    taken = []
    with _net_lock:
        for idx in range(len(_net_buffer) - 1, -1, -1):
            if _net_buffer[idx][0] in own:
                taken.append(_net_buffer[idx])
                del _net_buffer[idx]
    taken.reverse()
    return taken


@method()
def answer_by_ts(ts: str):
    """按时间戳取该世代的下一条输出，并回报该世代的状态。

    state 取值：
      queued  —— 还没轮到，仍排在队列里
      running —— 正在生成
      done    —— 本轮已跑完（状态机回到待机）
      expired —— registry 中已无该 ts（被淘汰或进程重启）
      foreign —— 不属于当前设备，拒绝取走（不消费内容）

    归属：只有发起该轮对话的设备能取走它的输出。
    status：以该 ts **自身**的状态机为准 —— done 且缓冲中已无该 ts 的残留片段
            时返回 0，即「同 ts 最后一条取出后固定回到待机」。

    current 是「时间戳切换」兜底信号：current != ts 说明已被新生代取代。
    backend 是后端实时工况，仅供诊断。
    """
    with _ts_lock:
        entry = _ts_registry.get(ts)
    if entry is None:
        return {
            "status": 0,
            "response": "",
            "ts": ts,
            "current": _current_ts,
            "state": "expired",
            "empty": True,
            "backend": _backend_snapshot(),
        }

    # 归属校验：别人的世代一律拒取，且不暴露归属方
    owner = entry.get('device')
    dev = _cur_device()
    if owner is not None and dev is not None and owner != dev:
        return {
            "status": 0,
            "response": "",
            "ts": ts,
            "current": _current_ts,
            "state": "foreign",
            "empty": True,
            "backend": _backend_snapshot(),
        }

    chunk = _buffer_take(ts)
    remain = _buffer_has(ts)

    if entry['done']:
        state = "done"
    elif entry['started']:
        state = "running"
    else:
        state = "queued"

    return {
        "status": 0 if (entry['done'] and not remain) else 1,
        "response": chunk,
        "ts": ts,
        "current": _current_ts,
        "state": state,
        "empty": not chunk,
        "backend": _backend_snapshot(),
    }


@method()
def query_ts(ts: str):
    """只读回查：该时间戳对应的那条输入原文（不消费、不影响缓冲）。"""
    with _ts_lock:
        entry = _ts_registry.get(ts)
    if entry is None:
        return {"ts": ts, "found": False}
    return {
        "ts": ts,
        "found": True,
        "content": entry['content'],
        "source": entry['source'],
        "device": entry.get('device'),
        "started": entry['started'],
        "done": entry['done'],
        "created": entry['created'],
    }


@method()
def devices():
    """列出本次运行中所有发过消息的设备及统计（只读，不影响队列）。"""
    with _dev_lock:
        items = [{
            'device': key,
            'first_seen': val['first_seen'],
            'last_seen': val['last_seen'],
            'count': val['count'],
            'last_ts': val.get('last_ts'),
            'busy': _device_busy(key),
        } for key, val in _DEVICES.items()]
    items.sort(key=lambda x: x['last_seen'], reverse=True)
    return {"count": len(items), "devices": items}

class _ExclusiveHTTPServer(ThreadingHTTPServer):
    """关闭 SO_REUSEADDR，确保端口被占用时 bind 会真正失败。"""
    allow_reuse_address = False
    daemon_threads = True

def _port_in_use():
    """connect 探测：能连上说明已有服务在监听该端口。"""
    try:
        with socket.create_connection((HOST, PORT), timeout=0.15):
            return True
    except OSError:
        return False

def _start_server():
    """尝试在单端口启动 HTTP 服务；端口被占用则显式告警，纯 CLI 运行。"""
    if _port_in_use():
        print(f'{Color.YELLOW}[NET]{Color.RESET} 端口 {PORT} 已被占用，网络服务未启动（纯 CLI 运行）')
        print(_sep())
        return None
    try:
        server = _ExclusiveHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        print(f'{Color.YELLOW}[NET]{Color.RESET} 端口 {PORT} 启动失败: {exc}（纯 CLI 运行）')
        print(_sep())
        return None
    t = threading.Thread(target=server.serve_forever, name="http-server", daemon=True)
    t.start()
    print(f'{Color.GREEN}[NET]{Color.RESET} 已开启网络服务: http://{HOST}:{PORT}{PATH}')
    print(_sep())
    return server

# ================================================================ 插件启动
def _start_addons():
    """读取 addon/config.json 的 enabled 列表，逐个以独立进程启动插件。
    Windows 下新开控制台窗口；类 Unix 下以独立进程组启动（不抢占当前终端）。"""
    cfg_path = os.path.join(ADDON_DIR, 'config.json')
    try:
        with open(cfg_path, encoding='utf-8') as f:
            cfg = json.load(f)
        enabled = cfg.get('enabled', [])
    except Exception as exc:
        print(f'{Color.YELLOW}[ADDON]{Color.RESET} 读取 addon/config.json 失败: {exc}')
        return
    if not enabled:
        return
    for name in enabled:
        main_py = os.path.join(ADDON_DIR, name, 'main.py')
        if not os.path.exists(main_py):
            print(f'{Color.YELLOW}[ADDON]{Color.RESET} 跳过插件 {name}: 未找到 main.py')
            continue
        try:
            kwargs = {'cwd': os.path.dirname(main_py)}
            if PLUGIN_TOKEN:
                _env = os.environ.copy()
                _env['SYNAPSE_TOKEN'] = PLUGIN_TOKEN
                kwargs['env'] = _env
            if IS_WIN:
                kwargs['creationflags'] = 0x00000010  # CREATE_NEW_CONSOLE：单开窗口
            else:
                kwargs['start_new_session'] = True    # 独立会话，不干扰当前终端
            subprocess.Popen([sys.executable, main_py], **kwargs)
            print(f'{Color.GREEN}[ADDON]{Color.RESET} 已启动插件: {name}')
        except Exception as exc:
            print(f'{Color.RED}[ADDON]{Color.RESET} 启动插件 {name} 失败: {exc}')
    print(_sep())

# ================================================================ CLI 线程
def input_thread():
    """读取本地输入，投递到统一队列；处理 #exit / #pause。"""
    while True:
        try:
            text = read_input_block()
        except KeyboardInterrupt:
            continue
        except Exception:
            continue
        if text == PAUSE_SIGNAL:        # Ctrl+P 急停
            print(f'{Color.RED}{lang.lang["cnmd.base.pause"]}{Color.RESET}')
            cnm.mslock = False
            continue
        stripped = text.strip()
        normalized = ''.join(text.split())   # 剔除所有空格和换行，用于 #exit / #pause 匹配
        # CLI 提交属于 CLI 世代：worker 切换世代时自然不镜像到网络端，
        # 因此这里不再需要关闭任何会话开关。
        if normalized == '#exit':
            print(_sep())
            try:
                if cnm.config.get('auto_memory', False):
                    _post = []
                    for _i in cnm.msg:
                        _post.append(cnm.messages[_i])
                    if _post:
                        memory.save(_post)
                        memory.analyse()
                    memory.touch_summary()
            except Exception as _exc:
                print(f'{Color.YELLOW}[MEM]{Color.RESET} 退出整理失败: {_exc}')
            os._exit(0)
        elif normalized in ('#pause', '#p'):
            print(f'{Color.RED}{lang.lang["cnmd.base.pause"]}{Color.RESET}')
            cnm.mslock = False
        elif stripped == '':
            continue
        else:
            print(_sep())
            _pending.put((text, 'cli', _register_ts(text, 'cli')))

def process_thread():
    """唯一消费者：把 cnm.msg_stack 分发给 CLI（打印）与网络缓冲（镜像）。"""
    while True:
        if cnm.msg_stack:
            sys.stdout.write('\r' + ' ' * 20 + '\r')
            sys.stdout.flush()
            first_element = cnm.msg_stack.pop(0)
            # 仅当当前世代来自网络（source='net'）才镜像到网络缓存；
            # 每条输出都带上所属世代的时间戳。CLI 世代永不进入网络端。
            with _net_lock:
                cur_ts = _current_ts
                if cur_ts is not None:
                    entry = _ts_registry.get(cur_ts)
                    if entry is not None and entry['source'] == 'net':
                        _net_buffer.append((cur_ts, first_element))
            if cnm.msg_stack:
                pass
            else:
                print(f"{Color.MAGENTA}●{Color.RESET} {Color.CYAN}Assistant{Color.RESET}")
            while '\n\n\n' in first_element:
                first_element = first_element.replace('\n\n\n', '\n\n')
            print(f"{Color.BLUE}{first_element}{Color.RESET}")
            if not cnm.msg_stack:
                print(_sep())
        time.sleep(0.1)

def reasoning_thread():
    i = 0
    prev_running = False

    while True:
        running = (getattr(cnm, 'status', 0) == 1)
        if running:
            sys.stdout.write(f'\r{Color.GREEN}{BAR[i % len(BAR)]}{Color.RESET} {lang.lang["cnmd.bot.reasoning"]}')
            sys.stdout.flush()
            i += 1
            prev_running = True
        elif prev_running:
            sys.stdout.write(f'\r{" " * 30}\r')
            sys.stdout.flush()
            prev_running = False

        time.sleep(0.15)

if __name__ == "__main__":
    print_banner()

    # 统一 worker
    t_worker = threading.Thread(target=_queue_worker, name="queue-worker", daemon=True)
    t_worker.start()
    # 网络服务（占用则静默跳过）
    _start_server()
    # 插件（网络就绪后启动）
    _start_addons()
    # CLI 线程
    t_input = threading.Thread(target=input_thread)
    t_input.daemon = True
    t_process = threading.Thread(target=process_thread)
    t_process.daemon = True
    t_reasoning = threading.Thread(target=reasoning_thread)
    t_reasoning.daemon = True
    t_input.start()
    t_process.start()
    t_reasoning.start()
    try:
        while True:
            time.sleep(1)
    except:
        pass