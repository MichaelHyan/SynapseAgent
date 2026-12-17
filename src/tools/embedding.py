# -*- coding: utf-8 -*-
"""句向量后端（bge-small-zh-v1.5 / ONNX）。

按需加载：解析/编码失败或模型缺失时静默返回 None，调用方回退到 wordvec。
向量缓存存 database/mem_vectors.json：
  按 mem.json 的 key: value 文本算 md5，hash 变了才重算该条（懒更新）。
"""

import hashlib
import json
import os

MODEL_DIR = './models/bge-small-zh-v1.5'
CACHE_PATH = './database/mem_vectors.json'
MODEL_NAME = 'bge-small-zh-v1.5'
DIM = 512
DEFAULT_THRESHOLD = 0.62
# bge-small 的位置编码上限为 512，超长必须截断，否则 Add 广播直接报错
MAX_TOKENS = 512

_state = {'tried': False, 'ok': False, 'np': None, 'tokenizer': None, 'session': None}


def _init():
    if _state['tried']:
        return _state['ok']
    _state['tried'] = True
    try:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        tok_path = os.path.join(MODEL_DIR, 'tokenizer.json')
        onnx_path = os.path.join(MODEL_DIR, 'model.onnx')
        if not (os.path.exists(tok_path) and os.path.exists(onnx_path)):
            return False
        _state['np'] = np
        _state['tokenizer'] = Tokenizer.from_file(tok_path)
        _state['session'] = ort.InferenceSession(onnx_path,
                                                 providers=['CPUExecutionProvider'])
        _state['ok'] = True
    except Exception:
        _state['ok'] = False
    return _state['ok']


def available():
    return _init()


def embed(text):
    """单条文本向量（CLS pooling + L2 归一化）。失败返回 None。"""
    if not _init():
        return None
    try:
        np = _state['np']
        enc = _state['tokenizer'].encode(text)
        _ids = enc.ids[:MAX_TOKENS]
        _mask = enc.attention_mask[:MAX_TOKENS]
        ids = np.array([_ids], dtype=np.int64)
        mask = np.array([_mask], dtype=np.int64)
        feed = {
            'input_ids': ids,
            'attention_mask': mask,
            'token_type_ids': np.zeros_like(ids),
        }
        out = _state['session'].run(None, feed)
        v = out[0][0][0].astype(np.float32)   # CLS token
        n = float(np.linalg.norm(v))
        if n == 0:
            return None
        return (v / n).tolist()
    except Exception:
        return None


def _md5(text):
    return hashlib.md5(text.encode('utf-8')).hexdigest()


def _load_cache():
    try:
        with open(CACHE_PATH, encoding='utf-8') as f:
            d = json.load(f)
        if isinstance(d, dict) and d.get('model') == MODEL_NAME \
                and isinstance(d.get('items'), dict):
            return d
    except Exception:
        pass
    return {'model': MODEL_NAME, 'dim': DIM, 'items': {}}


def _save_cache(cache):
    try:
        with open(CACHE_PATH, 'w', encoding='utf-8') as f:
            json.dump(cache, f, ensure_ascii=False)
    except Exception:
        pass


def retrieve(query, mem_data, threshold=None, top_k=None):
    """在 mem_data（dict: key -> value）里按句向量检索。

    返回 [(key, score)]，无命中返回 []；后端不可用时返回 None（供上层回退）。
    """
    if not mem_data:
        return []
    qv = embed(query)
    if qv is None:
        return None
    if threshold is None:
        threshold = DEFAULT_THRESHOLD
    if top_k is None:
        top_k = 3
    np = _state['np']
    q = np.asarray(qv, dtype=np.float32)

    cache = _load_cache()
    items = cache['items']
    changed = False
    scored = []

    for key, value in mem_data.items():
        text = f'{key}: {value}'
        h = _md5(text)
        entry = items.get(key)
        if not isinstance(entry, dict) or entry.get('hash') != h \
                or not isinstance(entry.get('vec'), list):
            v = embed(text)
            if v is None:
                continue
            items[key] = {'text': text, 'hash': h, 'vec': v}
            entry = items[key]
            changed = True
        try:
            cv = np.asarray(entry['vec'], dtype=np.float32)
            score = float(np.dot(q, cv))     # 两侧都已归一化
        except Exception:
            continue
        scored.append((key, score))

    for k in list(items.keys()):
        if k not in mem_data:
            del items[k]
            changed = True

    if changed:
        _save_cache(cache)

    scored.sort(key=lambda x: -x[1])
    out = [(k, s) for k, s in scored if s >= threshold]
    return out[:top_k]