"""OpenAI-compatible HTTP endpoints. Never inherit a credential from another route."""
import audioop
import io
import json
import wave
from urllib.parse import urlsplit

import requests
import win32crypt

STAGES = {"asr": "语音识别", "chat": "文字翻译", "tts": "语音合成"}
PATHS = {"asr": "/audio/transcriptions", "chat": "/chat/completions", "tts": "/audio/speech"}


def endpoint(stage, config):
    url = config["url"].strip().rstrip("/")
    parts = urlsplit(url)
    local = parts.hostname in ("127.0.0.1", "localhost", "::1")
    if (not parts.hostname or parts.username is not None or parts.query or parts.fragment
            or parts.port == 0 or "\\" in url or any(c.isspace() for c in url)
            or not (parts.scheme == "https" or (local and parts.scheme == "http"))):
        raise ValueError("请使用 HTTPS 或本机 HTTP 地址，不含凭据、查询参数和片段")
    if not config["model"].strip():
        raise ValueError("请填写模型 ID")
    if config["key"] and not (config["key"].isascii() and config["key"].isprintable()):
        raise ValueError("Key 含非法字符")
    return url if url.endswith(PATHS[stage]) else url + PATHS[stage]


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    blob = win32crypt.CryptProtectData(json.dumps(data).encode(), "Teams models", None, None, None, 0)
    temp = path.with_suffix(".tmp")
    temp.write_bytes(blob)
    temp.replace(path)


def load(path):
    if not path.exists():
        return {"profiles": {}, "active": ""}
    data = json.loads(win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 0)[1])
    if data["active"] and not data["profiles"].get(data["active"]):
        raise ValueError("启用的模型方案不存在")
    for profile in data["profiles"].values():
        for stage, config in profile.items():
            endpoint(stage, config)
    return data


def call(stage, config, payload, files=None):
    headers = {"Authorization": "Bearer " + config["key"]} if config["key"] else {}
    body = dict(model=config["model"], **payload)
    with requests.Session() as session:
        session.trust_env = False
        response = session.post(endpoint(stage, config), headers=headers, allow_redirects=False,
                                timeout=(4, 15), **({"files": files, "data": body} if files else {"json": body}))
        if response.status_code != 200:
            raise ValueError(f"HTTP {response.status_code}")
        return response


def recognize(config, pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(pcm)
    result = call("asr", config, {}, {"file": ("speech.wav", buf.getvalue(), "audio/wav")}).json()
    return result["text"].strip(), result.get("language")


def speak(config, text, target):
    result = call("tts", config, {"input": text, "voice": config[target], "response_format": "wav"})
    try:
        with wave.open(io.BytesIO(result.content), "rb") as f:
            if f.getsampwidth() != 2 or f.getnchannels() not in (1, 2):
                raise ValueError("expected PCM16")
            pcm = f.readframes(f.getnframes())
            if not pcm:
                raise ValueError("empty audio")
            if f.getnchannels() == 2:
                pcm = audioop.tomono(pcm, 2, .5, .5)
            return pcm, f.getframerate()
    except (wave.Error, EOFError) as exc:
        raise ValueError("expected WAV") from exc


class Segmenter:
    def __init__(self):
        self.data = bytearray()
        self.quiet = 0
        self.started = False

    def push(self, pcm):
        self.data.extend(pcm)
        if audioop.rms(pcm, 2) >= 180:
            self.started = True
            self.quiet = 0
        else:
            self.quiet += len(pcm)
        if not self.started:
            del self.data[:-6400]
        elif self.quiet >= 16000 or len(self.data) >= 384000:
            result = bytes(self.data)
            self.__init__()
            return result
