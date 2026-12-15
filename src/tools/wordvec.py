import json

VECTOR_PATH = "database/vector.txt"
VECTOR_BINARY = False
DEFAULT_THRESHOLD = 0.5

_np_module = None


def _np():
    global _np_module
    if _np_module is None:
        import numpy as _numpy
        _np_module = _numpy
    return _np_module


def load_wv(path, binary=False):
    if binary:
        return _load_binary(path)
    return _load_text(path)


def _load_text(path):
    np = _np()
    word2idx = {}
    with open(path, "r", encoding="utf-8") as f:
        first = f.readline().strip().split()
        vocab_size, dim = int(first[0]), int(first[1])
        vectors = np.zeros((vocab_size, dim), dtype=np.float32)
        idx = 0
        for line in f:
            parts = line.split()
            if len(parts) < dim + 1:
                continue
            word = parts[0]
            vectors[idx] = np.array(parts[1:1 + dim], dtype=np.float32)
            word2idx[word] = idx
            idx += 1
    return word2idx, vectors[:idx]


def _load_binary(path):
    np = _np()
    word2idx = {}
    with open(path, "rb") as f:
        first = f.readline().decode("utf-8").strip().split()
        vocab_size, dim = int(first[0]), int(first[1])
        vectors = np.zeros((vocab_size, dim), dtype=np.float32)
        for idx in range(vocab_size):
            word_bytes = b""
            while True:
                ch = f.read(1)
                if ch == b" " or ch == b"":
                    break
                word_bytes += ch
            word = word_bytes.decode("utf-8", errors="ignore")
            vec = np.fromfile(f, dtype=np.float32, count=dim)
            if vec.shape[0] != dim:
                break
            vectors[idx] = vec
            word2idx[word] = idx
    return word2idx, vectors[:idx]


def cosine_sim(a, b):
    np = _np()
    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)


def edit_distance(a, b):
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)

    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            insert = curr[j - 1] + 1
            delete = prev[j] + 1
            replace = prev[j - 1] + (ca != cb)
            curr.append(min(insert, delete, replace))
        prev = curr
    return prev[-1]


def get_word_vector(wv, word):
    word2idx, vectors = wv
    if word in word2idx:
        return vectors[word2idx[word]]

    if not word2idx:
        return None

    best_word = None
    best_dist = None
    for vocab_word in word2idx:
        dist = edit_distance(word, vocab_word)
        if best_dist is None or dist < best_dist:
            best_dist = dist
            best_word = vocab_word

    if best_word is not None:
        return vectors[word2idx[best_word]]
    return None


def match(target_word, candidate_words, matchs=1, threshold=None):
    """返回 [(候选词, 相似度)]，按相似度降序；threshold 以下过滤掉。"""
    np = _np()
    global wv
    if wv == '':
        wv = load_wv(VECTOR_PATH, VECTOR_BINARY)
    target_vector = get_word_vector(wv, target_word)

    valid_words = []
    cand_vectors = []
    for cand in candidate_words:
        cand_vector = get_word_vector(wv, cand)
        if cand_vector is None:
            continue
        valid_words.append(cand)
        cand_vectors.append(cand_vector)

    if target_vector is None or not valid_words:
        return []

    target_vector = np.asarray(target_vector, dtype=np.float32)
    target_norm_val = float(np.linalg.norm(target_vector))
    if target_norm_val == 0:
        return []
    target_norm = target_vector / target_norm_val

    cand_matrix = np.stack(cand_vectors).astype(np.float32)
    cand_norms = np.linalg.norm(cand_matrix, axis=1)
    denom = cand_norms * target_norm_val
    scores = np.zeros(len(valid_words), dtype=np.float32)
    mask = denom > 0
    scores[mask] = (cand_matrix[mask] @ target_norm) / cand_norms[mask]

    results = sorted(zip(valid_words, [float(s) for s in scores]),
                     key=lambda x: x[1], reverse=True)
    if threshold is not None:
        results = [r for r in results if r[1] >= threshold]
    return results[:matchs]


def _threshold():
    try:
        with open('./config/config.json', encoding='utf-8') as f:
            return float(json.load(f).get('memory_threshold', DEFAULT_THRESHOLD))
    except Exception:
        return DEFAULT_THRESHOLD


def target(target, threshold=None, matchs=1):
    if threshold is None:
        threshold = _threshold()
    try:
        with open('database/mem.json', 'r', encoding='utf-8') as f:
            dat = json.load(f)
    except Exception:
        return []
    if not isinstance(dat, dict):
        return []
    candidate_words = list(dat.keys())
    if not candidate_words:
        return []
    result = []
    for word in target:
        compare = match(word, candidate_words, matchs=matchs, threshold=threshold)
        for c, _score in compare:
            if c not in result:
                result.append(c)
    return result


wv = ''