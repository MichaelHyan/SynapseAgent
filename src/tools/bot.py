import json
import os
import time

config = {}
config_model = {}
client = None


def _load_dotenv(path='./.env'):
    """极简 .env 解析（KEY=VALUE），不引入额外依赖。"""
    out = {}
    if not os.path.exists(path):
        return out
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                k, v = line.split('=', 1)
                k = k.strip()
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                    v = v[1:-1]
                out[k] = v
    except Exception:
        return out
    return out


def _resolve_api_key(cfg):
    env = _load_dotenv()
    return env.get('API_KEY') or os.environ.get('API_KEY') or cfg.get('API_KEY', '')


def _load_config():
    global config, config_model
    with open('./config/config.json', encoding='utf-8') as f:
        config = json.load(f)
    config['API_KEY'] = _resolve_api_key(config)
    with open('./config/config_model.json', encoding='utf-8') as f:
        config_model = json.load(f)


def _ensure_client():
    global client
    if client is None:
        from openai import OpenAI
        _load_config()
        client = OpenAI(
            api_key=config['API_KEY'],
            base_url=config['BASE_URL']
        )
    return client


def reload():
    global client
    from openai import OpenAI
    _load_config()
    client = OpenAI(
        api_key=config['API_KEY'],
        base_url=config['BASE_URL']
    )


def reply(message):
    """调用模型。空内容/空 choices/异常都重试，重试耗尽后返回带诊断信息的 error dict。"""
    try:
        _ensure_client()
    except Exception as e:
        err = {'type': type(e).__name__, 'message': str(e)}
        return {
            'content': f"[D] response failed: {err['type']}: {err['message']}",
            'reasoning_content': None,
            'error': err,
        }

    try:
        retries = int(config.get('max_retry', 2))
    except Exception:
        retries = 2
    if retries < 0:
        retries = 0

    last_error = {'type': 'Unknown', 'message': '未获得任何响应'}

    for attempt in range(retries + 1):
        try:
            response = client.chat.completions.create(
                model=config['MODEL'],
                messages=message,
                stream=False,
                **config_model
            )
            if not response.choices:
                last_error = {'type': 'EmptyChoices', 'message': 'response.choices 为空'}
                print(f"[bot] attempt {attempt + 1} failed: response.choices 为空")
            else:
                msg = response.choices[0].message
                content = getattr(msg, 'content', None)
                reasoning_content = getattr(msg, 'reasoning_content', None)
                if content is None or (isinstance(content, str) and content.strip() == ''):
                    last_error = {'type': 'EmptyContent', 'message': f'模型返回空内容: {content!r}'}
                    print(f"[bot] attempt {attempt + 1} failed: 模型返回空内容")
                else:
                    return {
                        'content': content,
                        'reasoning_content': reasoning_content,
                        'error': None,
                    }
        except Exception as e:
            last_error = {'type': type(e).__name__, 'message': str(e)}
            print(f"[bot] attempt {attempt + 1} failed: {type(e).__name__}: {e}")

        if attempt < retries:
            time.sleep(min(2.0, 0.5 * (2 ** attempt)))

    text = f"[D] response failed: {last_error['type']}: {last_error['message']}"
    return {
        'content': text,
        'reasoning_content': None,
        'error': last_error,
    }