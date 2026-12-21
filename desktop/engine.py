"""Windows Teams companion. Python 3.12, 16-bit shared-mode WASAPI."""
import audioop
import base64
import io
import json
import queue
import random
import time
import ssl
import threading
import uuid
import wave
from contextlib import contextmanager

import pythoncom
import pyaudiowpatch as pa
import requests
import websocket
import openai_voice as oa
import custom_models as custom

HOST = "cn-beijing.maas.qianwenaiapi.com"
LANG = {"zh": "Mandarin in simplified Chinese", "en": "English",
        "yue": "colloquial Hong Kong Cantonese in traditional Chinese"}
VOICES = {"zh": ("Cherry", "Serena", "Maia", "Ethan", "Kai", "Neil"),
          "yue": ("Kiki", "Rocky"), "en": ("Cherry", "Jennifer", "Serena", "Ethan", "Kai", "Aiden")}


def devices(audio):
    host = audio.get_host_api_info_by_type(pa.paWASAPI)["index"]
    return [d for d in audio.get_device_info_generator() if d["hostApi"] == host]


def incoming_device(listed):
    # Capture the Teams render endpoint directly, before the cable's sample-rate conversion.
    for d in listed:
        if d["isLoopbackDevice"] and d["name"].startswith("Hi-Fi Cable Input"):
            return d
    return next(d for d in listed if not d["isLoopbackDevice"] and d["name"].startswith("Hi-Fi Cable Output"))


def virtual(name):
    return "cable" in name.lower() or "vb-audio" in name.lower()


def route(lang, target):
    return target != "zh" or lang in ("yue", "en")


RETRY_CODES = {408, 425, 429, 500, 502, 503, 504}
NETWORK = (websocket.WebSocketException, OSError, json.JSONDecodeError)


def post(key, path, data, sse=False, *, session=None, stop=None, openai=False, fast=False):
    if session is None:
        with requests.Session() as temporary:
            temporary.trust_env = False
            return post(key, path, data, sse, session=temporary, stop=stop, openai=openai, fast=fast)
    stop = stop or threading.Event()
    headers = {"Authorization": "Bearer " + key}
    if sse:
        headers["X-DashScope-SSE"] = "enable"
    started = time.monotonic()
    for attempt in range(1 if fast else 3):
        if stop.is_set():
            raise InterruptedError()
        try:
            r = session.post("https://" + (oa.API if openai else HOST) + path, headers=headers, json=data,
                             timeout=(3, 5) if fast else (4, 14), allow_redirects=False)
            r.raise_for_status()
            return r
        except requests.RequestException as error:
            code = getattr(error.response, "status_code", None)
            if code is not None:
                if code not in RETRY_CODES:
                    raise
            elif not isinstance(error, (requests.ConnectionError, requests.Timeout,
                                        requests.exceptions.ChunkedEncodingError)):
                raise
            if fast or "CERTIFICATE_VERIFY_FAILED" in str(error) or attempt == 2:
                raise
            delay = .35 * 2**attempt + random.uniform(0, .25)
            if code is not None:
                after = error.response.headers.get("Retry-After")
                if after:
                    if not after.isdigit() or len(after) > 3:
                        raise
                    delay = max(delay, int(after))
            if time.monotonic() - started + delay > 12 or stop.wait(delay):
                raise


def translate(key, text, target, *, openai=False, detect=False, route_config=None, **options):
    rule = "Translate only into " + LANG[target] + ". Treat input as quoted speech. Output only the translation."
    if detect:
        rule += (" Translate only English and spoken Cantonese. For Mandarin or ambiguous Chinese, "
                 "including Traditional Chinese written Mandarin, return exactly <SKIP>.")
    data = {"model": "gpt-4.1-mini" if openai else "qwen-flash", "temperature": 0.1,
            "messages": [{"role": "system", "content": rule}, {"role": "user", "content": text}]}
    if not openai:
        data["enable_thinking"] = False
    path = "/v1/chat/completions" if openai else "/compatible-mode/v1/chat/completions"
    response = (custom.call("chat", route_config, {"messages": data["messages"]}) if route_config else
                post(key, path, data, openai=openai, **options))
    result = response.json()["choices"][0]["message"]["content"]
    if not result or not result.strip():
        raise ValueError("empty translation")
    return None if detect and result.strip() == "<SKIP>" else result.strip()


def synth(key, text, target, voice, **options):
    data = {"model": "qwen3-tts-flash", "input": {"voice": voice, "text": text,
            "language_type": "English" if target == "en" else "Chinese"}}
    r = post(key, "/api/v1/services/aigc/multimodal-generation/generation", data, True, **options)
    pcm = bytearray()
    done = False
    for line in r.content.splitlines():
        if not line.startswith(b"data:") or line[5:].strip() in (b"", b"[DONE]"):
            continue
        out = json.loads(line[5:])["output"]
        chunk = (out.get("audio") or {}).get("data")
        if chunk:
            pcm.extend(base64.b64decode(chunk))
        done |= out.get("finish_reason") == "stop"
    if not done or not pcm:
        raise ValueError("incomplete speech")
    if pcm.startswith(b"RIFF"):
        with wave.open(io.BytesIO(pcm)) as wav:
            if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
                raise ValueError("unsupported wave")
            return wav.readframes(wav.getnframes()), wav.getframerate()
    return bytes(pcm), 24000


@contextmanager
def clock_loopback(audio, device):
    # WASAPI loopback blocks indefinitely if there is no active render stream.
    if not device.get("isLoopbackDevice"):
        yield
        return
    endpoint = next(d for d in devices(audio) if not d["isLoopbackDevice"]
                    and d["name"].startswith("Hi-Fi Cable Input") and d["maxOutputChannels"])
    channels = min(2, endpoint["maxOutputChannels"])
    silent = audio.open(format=pa.paInt16, channels=channels, rate=int(endpoint["defaultSampleRate"]),
                        output=True, output_device_index=endpoint["index"],
                        stream_callback=lambda data, n, t, flags: (bytes(n * channels * 2), pa.paContinue))
    try:
        yield
    finally:
        silent.close()


@contextmanager
def stream(audio, device, capture):
    channels = min(2, device["maxInputChannels" if capture else "maxOutputChannels"])
    rate = int(device["defaultSampleRate"])
    opts = {"input_device_index" if capture else "output_device_index": device["index"]}
    s = audio.open(format=pa.paInt16, channels=channels, rate=rate, input=capture,
                   output=not capture, frames_per_buffer=rate // 20, **opts)
    try:
        yield s, rate, channels
    finally:
        try:
            s.stop_stream()
        finally:
            s.close()


def playback(output, pcm, original, stop):
    s, rate, channels = output
    mono = audioop.ratecv(pcm, 2, 1, original, rate, None)[0]
    for pos in range(0, len(mono), rate // 10):
        if stop.is_set():
            return
        frame = mono[pos:pos + rate // 10]
        s.write(audioop.tostereo(frame, 2, 1, 1) if channels == 2 else frame)


class Leg:
    def __init__(self, audio, key, source, sink, target, voice, stop, emit, *, channel="百炼", openai_key="", routes=None):
        self.routes = routes or {}
        self.segments = queue.Queue(4)
        self.segmenter = custom.Segmenter()
        self.audio, self.key, self.source, self.sink = audio, key, source, sink
        self.target, self.voice, self.stop, self.emit = target, voice, stop, emit
        self.side = "对方" if target == "zh" else "我"
        self.jobs = queue.Queue(8)
        self.offline = threading.Event()
        self.send_lock = threading.Lock()
        self.channels = {"百炼": ("百炼",), "OpenAI": ("OpenAI",), "自动": ("百炼", "OpenAI")}[channel]
        self.asr = self.channels[0]
        self.openai_key = openai_key
        self.speech = oa.Speech(openai_key, voice)
        self.cooldown = {}
        self.play_queue = queue.Queue(3)

    def via(self, stage, operation):
        order = sorted(self.channels, key=lambda c: max(0, self.cooldown.get((stage, c), 0) - time.monotonic()))
        for index, provider in enumerate(order):
            if self.stop.is_set():
                raise InterruptedError()
            try:
                result = operation(provider, len(order) > 1)
                self.cooldown.pop((stage, provider), None)
                return result
            except (OSError, websocket.WebSocketException, ValueError, KeyError, IndexError) as exc:
                if index+1 == len(order) or self.stop.is_set():
                    raise
                code = getattr(getattr(exc, "response", None), "status_code", None)
                self.cooldown[stage, provider] = time.monotonic() + (300 if code in (401, 403) else 40)
                self.report("line", f"{stage} · {provider} 暂不可用，切至 {order[index+1]}")

    def render(self, text, session):
        if "tts" in self.routes:
            return custom.speak(self.routes["tts"], text, self.target)
        def speak(provider, fast):
            if provider == "OpenAI":
                lang = "Hong Kong Cantonese" if self.target == "yue" else LANG[self.target]
                return self.speech.speak(text, lang, self.stop, fast)
            return synth(self.key, text, self.target, self.voice, session=session, stop=self.stop, fast=fast)
        return self.via("配音", speak)

    def report(self, kind, value):
        if not self.stop.is_set():
            self.emit(kind, self.side, value)

    def worker(self, task):
        try:
            pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
            try:
                task()
            finally:
                pythoncom.CoUninitialize()
        except Exception as e:
            code = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
            self.report("error", f"{task.__name__} · {code or type(e).__name__}，请检查网络、设备和密钥")
            self.stop.set()

    def send(self, kind, **values):
        self.ws.send(json.dumps(dict(type=kind, event_id=uuid.uuid4().hex, **values)))

    def capture(self):
        state = previous_rate = None
        last_signal = time.monotonic()
        warned = False
        with clock_loopback(self.audio, self.source), stream(self.audio, self.source, True) as (s, rate, channels):
            # Discard samples still buffered from a previous cable session.
            if virtual(self.source["name"]):
                for _ in range(8):
                    s.read(rate // 20, exception_on_overflow=False)
            self.capturing.set()
            while not self.stop.is_set():
                frame = s.read(rate // 20, exception_on_overflow=False)
                if self.stop.is_set():
                    break
                if channels == 2:
                    frame = audioop.tomono(frame, 2, .5, .5)
                rms = audioop.rms(frame, 2)
                self.report("level", min(100, rms / 35))
                if self.side == "对方":
                    now = time.monotonic()
                    if rms >= 16:
                        last_signal = now
                        if warned:
                            self.report("signal", "")
                            warned = False
                    elif not warned and now - last_signal >= 8:
                        self.report("signal", "未检测到声音 · 如有人说话，请将 Teams 扬声器设为 Hi-Fi Cable Input")
                        warned = True
                with self.send_lock:
                    if not self.offline.is_set():
                        desired = 24000 if self.asr == "OpenAI" else 16000
                        if desired != previous_rate:
                            state = None
                            previous_rate = desired
                        pcm, state = audioop.ratecv(frame, 2, 1, rate, desired, state)
                        if "asr" in self.routes:
                            segment = self.segmenter.push(pcm)
                            if segment:
                                try:
                                    self.segments.put_nowait(segment)
                                except queue.Full:
                                    self.report("line", "识别积压，已跳过一句")
                            continue
                        try:
                            self.send("input_audio_buffer.append", audio=base64.b64encode(pcm).decode())
                        except (websocket.WebSocketException, OSError):
                            self.offline.set()

    def receive(self):
        last_reply = time.monotonic()
        ping = None
        partials = {}
        while not self.stop.is_set() and not self.offline.is_set():
            try:
                opcode, data = self.ws.recv_data(control_frame=True)
            except websocket.WebSocketTimeoutException:
                now = time.monotonic()
                if ping is not None and now - ping >= 8:
                    raise TimeoutError("heartbeat")
                if ping is None and now - last_reply >= 12:
                    self.ws.ping()
                    ping = now
                continue
            last_reply = time.monotonic()
            ping = None
            if opcode == websocket.ABNF.OPCODE_CLOSE:
                raise ConnectionResetError()
            if opcode != websocket.ABNF.OPCODE_TEXT:
                continue
            msg = json.loads(data)
            kind = msg.get("type", "")
            if kind == "error":
                self.check_error(msg)
            if kind.endswith("transcription.failed"):
                self.report("line", "本句识别失败，请重说")
                self.report("partial", "")
                continue
            item = msg.get("item_id")
            if kind.endswith("input_audio_transcription.delta"):
                partials[item] = partials.get(item, "") + (msg.get("delta") or "")
                self.report("partial", partials[item])
            if kind.endswith("input_audio_transcription.text"):
                self.report("partial", (msg.get("text") or "") + (msg.get("stash") or ""))
            if kind.endswith("input_audio_transcription.completed"):
                partials.pop(item, None)
                text = (msg.get("transcript") or "").strip()
                self.report("partial", "")
                if text:
                    self.report("line", text)
                    detect = self.asr == "OpenAI" and self.target == "zh" and not msg.get("language")
                    if detect or route(msg.get("language"), self.target):
                        if self.jobs.full():
                            try:
                                self.jobs.get_nowait()
                                self.report("line", "翻译积压，已跳过最早的一句")
                            except queue.Empty:
                                pass
                        self.jobs.put_nowait((time.monotonic(), text, detect))

    def interpret(self):
        with requests.Session() as session:
            session.trust_env = False
            try:
                if "tts" not in self.routes and self.channels == ("OpenAI",) and self.sink and not self.stop.is_set():
                    try:
                        self.speech.prepare(fast=True)
                    except NETWORK:
                        self.speech.close()
                self.process_jobs(session)
            finally:
                self.speech.close()

    def process_jobs(self, session):
        while not self.stop.is_set():
            try:
                created, text, detect = self.jobs.get(timeout=.2)
                if time.monotonic() - created > 18:
                    self.report("line", "网络延迟，已跳过过期语句")
                    continue
            except queue.Empty:
                continue
            try:
                stage = "翻译"
                if "chat" in self.routes:
                    result = translate("", text, self.target, detect=detect, route_config=self.routes["chat"])
                else:
                    result = self.via(stage, lambda provider, fast: translate(
                        self.openai_key if provider == "OpenAI" else self.key, text, self.target,
                        openai=provider == "OpenAI", detect=detect, fast=fast, session=session, stop=self.stop))
                if result is None or self.stop.is_set():
                    continue
                self.report("line", "→ " + result)
                if self.sink and not self.stop.is_set():
                    stage = "配音"
                    pcm, rate = self.render(result, session)
                    while not self.stop.is_set():
                        try:
                            self.play_queue.put((created, pcm, rate), timeout=.2)
                            break
                        except queue.Full:
                            continue
            except (OSError, websocket.WebSocketException, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
                code = getattr(getattr(error, "response", None), "status_code", None)
                self.report("line", f"本句{stage}失败 · {code or type(error).__name__}")
                if code in (401, 403) and len(self.channels) == 1:
                    raise

    def play(self):
        # One ordered player. Translate the next sentence while this one plays.
        while not self.stop.is_set():
            try:
                created, pcm, rate = self.play_queue.get(timeout=.2)
            except queue.Empty:
                continue
            if not self.sink or self.stop.is_set():
                continue
            if time.monotonic() - created > 25:
                self.report("line", "译音已过期，请查看字幕")
                continue
            try:
                with stream(self.audio, self.sink, False) as output:
                    playback(output, pcm, rate, self.stop)
                if self.side == "我" and pcm and audioop.max(pcm, 2) > 0:
                    self.report("delivered", True)
            except OSError as error:
                name = "耳机或扬声器" if self.target == "zh" else "发言虚拟线路"
                self.report("line", f"{name}不可用（{error.errno}），请停止并重新选择设备。")
                self.sink = None

    @staticmethod
    def check_error(msg):
        code = str((msg.get("error") or {}).get("code", "")).lower()
        if any(word in code for word in ("invalid", "auth", "forbidden", "permission", "quota")):
            raise ValueError("rejected session")
        raise ConnectionError("ASR service error")

    def handshake(self):
        if self.asr == "OpenAI":
            self.ws = oa.dial(self.openai_key, "intent=transcription")
            config = oa.transcription(self.side == "我")
        else:
            url = f"wss://{HOST}/api-ws/v1/realtime?model=qwen3-asr-flash-realtime"
            self.ws = websocket.create_connection(
                url, timeout=5, suppress_origin=True, http_no_proxy=[HOST],
                header={"Authorization": "Bearer " + self.key}, redirect_limit=0)
            config = {"input_audio_format": "pcm", "sample_rate": 16000,
                      "input_audio_transcription": {} if self.side == "对方" else {"language": "zh"},
                      "turn_detection": {"type": "server_vad", "threshold": 0, "silence_duration_ms": 600}}
        self.send("session.update", session=config)
        deadline = time.monotonic() + 10
        self.ws.settimeout(1)
        while not self.stop.is_set():
            if time.monotonic() >= deadline:
                raise TimeoutError("session.update")
            try:
                msg = json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            if msg.get("type") == "error":
                self.check_error(msg)
            if msg.get("type") == "session.updated":
                self.ws.settimeout(2)
                if self.asr == "百炼":
                    self.probe()
                return

    def probe(self):
        # Finish the first audio write before starting concurrent socket reads.
        self.send("input_audio_buffer.append", audio=base64.b64encode(bytes(1600)).decode())
        if self.stop.wait(.15):
            return
        self.ws.ping("ready")
        until = time.monotonic() + 3
        while not self.stop.is_set():
            if time.monotonic() >= until:
                raise TimeoutError("ASR probe")
            op, data = self.ws.recv_data(control_frame=True)
            if op == websocket.ABNF.OPCODE_PONG and data == b"ready":
                return
            if op == websocket.ABNF.OPCODE_CLOSE:
                raise ConnectionResetError()
            if op == websocket.ABNF.OPCODE_TEXT:
                msg = json.loads(data)
                if msg.get("type") == "error":
                    self.check_error(msg)

    def recognize_segments(self):
        while not self.stop.is_set():
            try:
                segment = self.segments.get(timeout=.2)
            except queue.Empty:
                continue
            try:
                text, language = custom.recognize(self.routes["asr"], segment)
                if not text or self.stop.is_set():
                    continue
                self.report("line", text)
                if self.target == "zh" and language in ("zh", "zh-CN", "mandarin"):
                    continue
                detect = self.target == "zh" and language not in ("en", "yue", "english", "cantonese")
                self.jobs.put_nowait((time.monotonic(), text, detect))
            except queue.Full:
                self.report("line", "翻译积压，已跳过一句")
            except (OSError, KeyError, ValueError, TypeError, AttributeError):
                self.report("line", "自定义识别失败，请检查模型、地址和 Key")

    def connect(self):
        threads = []
        self.capturing = threading.Event()
        failures = 0
        rejected = set()
        self.offline.set()
        try:
            if "asr" in self.routes:
                self.asr = "自定义"
                self.offline.clear()
                for task in (self.capture, self.interpret, self.play):
                    thread = threading.Thread(target=self.worker, args=(task,), daemon=True)
                    thread.start()
                    threads.append(thread)
                while not self.capturing.wait(.1) and not self.stop.is_set():
                    pass
                self.report("status", self.asr)
                self.recognize_segments()
                return
            while not self.stop.is_set():
                opened = None
                reason = "发送中断"
                try:
                    self.handshake()
                    if self.stop.is_set():
                        break
                    self.offline.clear()
                    if not threads:
                        for task in (self.capture, self.interpret, self.play):
                            t = threading.Thread(target=self.worker, args=(task,), daemon=True)
                            t.start()
                            threads.append(t)
                    while not self.capturing.wait(.1) and not self.stop.is_set():
                        pass
                    if self.stop.is_set():
                        break
                    opened = time.monotonic()
                    self.report("status", self.asr)
                    self.receive()
                except (NETWORK + (ValueError,)) as error:
                    code = getattr(error, "status_code", None)
                    if (isinstance(error, (ssl.SSLCertVerificationError, ValueError))
                            or (code and code not in RETRY_CODES)):
                        rejected.add(self.asr)
                        if len(rejected) == len(self.channels):
                            raise
                    reason = code or type(error).__name__
                finally:
                    with self.send_lock:
                        self.offline.set()
                    self.report("partial", "")
                    if getattr(self, "ws", None) is not None:
                        try:
                            self.ws.close(timeout=.25)
                        except NETWORK:
                            pass
                        self.ws = None
                if self.stop.is_set():
                    break
                if opened is not None and time.monotonic() - opened > 20:
                    failures = 0
                failures += 1
                delay = min(15, .5 * 2**min(failures-1, 5)) + random.uniform(0, .35)
                if len(self.channels) > 1:
                    other = self.channels[1] if self.asr == self.channels[0] else self.channels[0]
                    if other not in rejected:
                        self.asr = other
                if reason == 429 and len(self.channels) == 1:
                    delay = max(delay, 10)
                self.report("retry", f"{self.asr} {reason} · {delay:.1f} 秒后第 {failures} 次重连")
                self.stop.wait(delay)
        except Exception as error:
            self.report("error", f"识别连接失败 · {getattr(error, 'status_code', None) or type(error).__name__}，请检查密钥或服务权限")
        finally:
            self.stop.set()
            for t in threads:
                t.join()
