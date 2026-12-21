import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox

import win32crypt
import pywintypes
import openai_voice as oa
import custom_models
import model_editor
from engine import Leg, VOICES, devices, pa, virtual, incoming_device

KEYFILE = Path(os.environ["LOCALAPPDATA"]) / "SokujiTeams" / "key.bin"
OPENAI_FILE = KEYFILE.with_name("openai.bin")
CHANNELS = {"自动切换 · 百炼优先": "自动", "仅百炼": "百炼", "仅 OpenAI": "OpenAI"}
MODES = {"普通话原声": "zh", "粤语译音": "yue", "英语译音": "en"}
PREFS = KEYFILE.with_name("routing.json")


def load_routing():
    try:
        data = json.loads(PREFS.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if isinstance(v, str)}
    except (OSError, ValueError):
        pass
    return {}


class App:
    def __init__(self, root):
        self.root = root
        root.title("Sokuji · Teams 桌面声译 · 自定义模型")
        self.model_path = KEYFILE.with_name("models.bin")
        try:
            self.models = custom_models.load(self.model_path)
        except Exception:
            messagebox.showerror("无法读取自定义配置", "为避免误发音频，已停止启动。请检查当前 Windows 用户和 models.bin。")
            raise
        root.geometry(f"820x{min(860, root.winfo_screenheight()-100)}")
        root.minsize(660, 600)
        root.configure(bg="#f4f6fa")
        root.option_add("*Font", ("Microsoft YaHei UI", 10))
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 10), background="#f4f6fa", foreground="#172840")
        style.configure("TCombobox", padding=5)
        style.map("TCombobox", fieldbackground=[("readonly", "white")])
        style.configure("TProgressbar", background="#088174", troughcolor="#e1e7ef")
        style.configure("Go.TButton", background="#12665e", foreground="white", padding=8)
        style.map("Go.TButton", background=[("active", "#084943")])
        panel = ttk.Frame(root, padding=20)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(1, weight=1)
        panel.rowconfigure(12, weight=1)
        self.events = queue.Queue()
        self.stop = None
        self.controls = []
        self.status = tk.StringVar(value="待开始 · 加入 Teams 后请点击「开始声译」")
        self.hint = tk.StringVar()
        self.keep = tk.BooleanVar(value=KEYFILE.exists() or OPENAI_FILE.exists())
        self.speech = tk.BooleanVar(value=True)
        self.pin = tk.BooleanVar()
        def label(row, text):
            ttk.Label(panel, text=text).grid(row=row, column=0, sticky="w", pady=5, padx=(0, 12))

        def combo(row, name, options, default=0):
            label(row, name)
            box = ttk.Combobox(panel, values=options, state="readonly")
            box.grid(row=row, column=1, columnspan=2, sticky="ew", pady=3)
            if options:
                box.current(default)
            self.controls.append(box)
            return box

        ttk.Label(panel, text="Teams  /  桌面声译", font=("Microsoft YaHei UI", 17, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        ttk.Checkbutton(panel, text="窗口置顶", variable=self.pin,
                        command=lambda: root.attributes("-topmost", self.pin.get())).grid(row=0, column=2)
        keys = ttk.Frame(panel)
        keys.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(0, 5))
        keys.columnconfigure(1, weight=1)
        keys.columnconfigure(3, weight=1)
        def credential(name, path, variable, col):
            ttk.Label(keys, text=name).grid(row=0, column=col, padx=(0, 6))
            field = ttk.Entry(keys, show="●", width=17)
            field.grid(row=0, column=col+1, sticky="ew", padx=(0, 12))
            try:
                value = win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 0)[1].decode()
            except (OSError, pywintypes.error, UnicodeError):
                value = os.getenv(variable, "")
            field.insert(0, value)
            return field
        self.key = credential("百炼 Key", KEYFILE, "DASHSCOPE_API_KEY", 0)
        self.openai = credential("OpenAI Key", OPENAI_FILE, "OPENAI_API_KEY", 2)
        self.remember = ttk.Checkbutton(keys, text="本机记住", variable=self.keep)
        self.remember.grid(row=0, column=4)
        ttk.Label(keys, text="渠道").grid(row=1, column=0, sticky="w")
        self.channel = ttk.Combobox(keys, state="readonly", values=list(CHANNELS), width=21)
        self.channel.grid(row=1, column=1, sticky="ew", padx=(0, 12), pady=6)
        self.channel.current(0 if self.key.get() and self.openai.get() else (2 if self.openai.get() else 1))
        self.controls.append(self.channel)
        self.channel.bind("<<ComboboxSelected>>", lambda _: self.update())
        self.notice = tk.StringVar()
        ttk.Label(keys, textvariable=self.notice, width=1, foreground="#12665e").grid(row=1, column=2, columnspan=2, sticky="ew")
        self.edit_models = ttk.Button(keys, text="自定义模型", command=lambda: model_editor.edit(self))
        self.edit_models.grid(row=1, column=4)
        self.mode = combo(2, "我说普通话，对方听到", list(MODES), 1)
        self.outvoice = combo(3, "对方听到的音色", [])
        self.mic = combo(4, "我的实体麦克风", [])
        self.hear = ttk.Checkbutton(panel, text="对方说粤语或英语时，播放普通话译音     ·     普通话只显示字幕",
                                    variable=self.speech, command=self.update)
        self.hear.grid(row=5, column=0, columnspan=3, sticky="w", pady=6)
        self.invoice = combo(6, "我听到的音色", self.voices("zh"))
        self.phones = combo(7, "我的耳机 / 扬声器", [])
        ttk.Label(panel, textvariable=self.hint, background="#e0f2ee", foreground="#085c54",
                  padding=10, justify="left").grid(row=8, column=0, columnspan=3, sticky="ew", pady=8)
        self.levels = {}
        self.partials = {}
        self.signal = {}
        for i, side in enumerate(("对方", "我")):
            label(9+i, side)
            self.levels[side] = ttk.Progressbar(panel, length=94)
            self.levels[side].grid(row=9+i, column=0, sticky="e", padx=7)
            self.partials[side] = tk.StringVar()
            ttk.Label(panel, textvariable=self.partials[side], width=1).grid(row=9+i, column=1, columnspan=2, sticky="ew")
        label(11, "实时字幕")
        ttk.Button(panel, text="清空字幕", command=self.clear).grid(row=11, column=2)
        self.log = tk.Text(panel, height=2, wrap="char", state="disabled", padx=13, pady=8,
                           relief="flat", bg="#152339", fg="#ffffff", font=("Microsoft YaHei UI", 12))
        self.log.tag_configure("translated", foreground="#78e5cc")
        self.log.grid(row=12, column=0, columnspan=3, sticky="nsew", pady=5)
        ttk.Label(panel, textvariable=self.status, wraplength=445).grid(row=13, column=0, columnspan=2, sticky="w")
        self.go = ttk.Button(panel, text="开始声译", style="Go.TButton", command=self.toggle)
        self.go.grid(row=13, column=2, sticky="ew", pady=6)
        ttk.Label(panel, text="音频和文字将发送给所选服务。自定义环节优先，其余沿用主渠道。请先征得参会人同意。", foreground="#586a7b").grid(
            row=14, column=0, columnspan=3, sticky="w")
        self.refresh_audio()
        self.mode.bind("<<ComboboxSelected>>", lambda _: self.update())
        saved = load_routing()
        if saved.get("mode") in MODES:
            self.mode.set(saved["mode"])
        channel = saved.get("channel", "仅百炼")
        if channel in CHANNELS and (self.key.get() or channel == "仅 OpenAI") and (
                self.openai.get() or channel == "仅百炼"):
            self.channel.set(channel)
        self.update()
        for name, default in (("outvoice", "Rocky"), ("invoice", "Ethan"), ("mic", ""), ("phones", "")):
            box = getattr(self, name)
            for value in box["values"]:
                if value == saved.get(name) or (name not in saved and default and value.split()[0] == default):
                    box.set(value)
                    break
        self.delivery = tk.StringVar()
        ttk.Label(panel, textvariable=self.delivery, foreground="#085c54").grid(row=11, column=1, sticky="w")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(80, self.poll)

    def refresh_audio(self):
        self.audio = pa.PyAudio()
        self.listed = devices(self.audio)
        for box, channel, prefer in [(self.mic, "maxInputChannels", "Microphone Array"),
                                     (self.phones, "maxOutputChannels", "Headphones")]:
            names = [d["name"] for d in self.listed if d[channel] and not d["isLoopbackDevice"] and not virtual(d["name"])]
            box.configure(values=names)
            if box.get() in names:
                continue
            box.set("")
            if names:
                box.current(next((i for i, n in enumerate(names) if prefer in n), 0))

    def voices(self, lang):
        channel = CHANNELS[self.channel.get()]
        choices = oa.VOICES if channel == "OpenAI" else VOICES[lang]
        return [v + ("  ·  女声" if v in oa.FEMALE else "  ·  男声") for v in choices]

    def update(self):
        channel = CHANNELS[self.channel.get()]
        name = self.models["active"]
        routes = self.models["profiles"].get(name, {})
        self.notice.set(name + " · " + "、".join(custom_models.STAGES[k] for k in routes) if name else
                        ("百炼优先，故障切换 OpenAI" if channel == "自动" else f"仅使用 {channel}"))
        self.edit_models.configure(state="disabled" if self.stop else "normal")
        incoming = self.voices("zh")
        self.invoice.configure(values=incoming)
        if self.invoice.get() not in incoming:
            self.invoice.current(0)
        target = MODES[self.mode.get()]
        send = target != "zh"
        options = self.voices(target) if send else ["由 Teams 直接收音"]
        self.outvoice.configure(values=options)
        if self.outvoice.get() not in options:
            self.outvoice.current(0)
        for box in self.controls:
            active = (send if box in (self.outvoice, self.mic) else
                      self.speech.get() if box in (self.phones, self.invoice) else True)
            if "tts" in routes and box in (self.outvoice, self.invoice):
                active = False
            box.configure(state="readonly" if active and not self.stop else "disabled")
        for w in (self.key, self.openai, self.remember, self.hear):
            w.configure(state="disabled" if self.stop else "normal")
        self.hint.set("Teams 客户端  →  设置  →  设备\n扬声器选 Hi-Fi Cable Input      麦克风选 " +
                      ("CABLE Output" if send else "实体麦克风（选 CABLE Output 会无声）") + "\n停止后，请把 Teams 扬声器和麦克风切回原设备。")

    def clear(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def toggle(self):
        if self.stop:
            self.stop.set()
            for event in self.leg_stops:
                event.set()
            self.status.set("正在关闭音频…")
            self.go.configure(state="disabled")
            return
        key = self.key.get().strip()
        openai_key = self.openai.get().strip()
        channel = CHANNELS[self.channel.get()]
        routes = self.models["profiles"].get(self.models["active"], {})
        complete = len(routes) == 3
        for name, secret in (("百炼", key), ("OpenAI", openai_key)):
            if not complete and channel in ("自动", name) and (not secret or not secret.isascii() or not secret.isprintable()
                    or (name == "百炼" and secret.startswith("sk-proj-"))
                    or (name == "OpenAI" and (not secret.startswith("sk-") or secret.startswith("sk-ws-")))):
                messagebox.showinfo("渠道设置", f"请检查{name}密钥，或切换到单一渠道。")
                return
        if not complete and channel == "自动" and key == openai_key:
            messagebox.showerror("渠道设置", "两家服务商需使用不同的密钥。")
            return
        target = MODES[self.mode.get()]
        previous = self.mic.get(), self.phones.get()
        self.audio.terminate()
        self.refresh_audio()
        if ((target != "zh" and previous[0] != self.mic.get()) or
                (self.speech.get() and previous[1] != self.phones.get())):
            messagebox.showinfo("音频设备已更换", "设备列表已刷新，请核对麦克风及扬声器后再次点击开始。")
            return
        def device(name):
            return next(d for d in self.listed if d["name"] == name)
        def cable(prefix):
            return next(d for d in self.listed if d["name"].startswith(prefix) and not d["isLoopbackDevice"])
        try:
            paths = [(incoming_device(self.listed), device(self.phones.get()) if self.speech.get() else None,
                      "zh", self.invoice.get().split()[0])]
            if target != "zh":
                paths.append((device(self.mic.get()), cable("CABLE Input"), target, self.outvoice.get().split()[0]))
        except StopIteration:
            messagebox.showerror("设备不完整", "请检查 Hi-Fi Cable、VB-CABLE 和实体音频设备，然后重新打开工具。")
            return
        try:
            if self.keep.get():
                KEYFILE.parent.mkdir(exist_ok=True, parents=True)
                for path, secret in ((KEYFILE, key), (OPENAI_FILE, openai_key)):
                    if secret:
                        path.write_bytes(win32crypt.CryptProtectData(secret.encode(), "Sokuji", None, None, None, 0))
            else:
                KEYFILE.unlink(missing_ok=True)
                OPENAI_FILE.unlink(missing_ok=True)
        except (OSError, pywintypes.error):
            messagebox.showerror("设置", "无法更新本机密钥，请检查用户目录。")
            return
        self.stop = threading.Event()
        try:
            PREFS.parent.mkdir(exist_ok=True, parents=True)
            routing = {name: getattr(self, name).get() for name in
                       ("mode", "channel", "outvoice", "invoice", "mic", "phones")}
            PREFS.write_text(json.dumps(routing, ensure_ascii=False), encoding="utf-8")
        except OSError:
            self.events.put(("line", "设置", "本次音频选择未能保存"))
        self.sent = 0
        self.delivery.set("普通话原声 · 不生成译音" if target == "zh" else self.mode.get() + " · 等待发言")
        self.update()
        self.status.set(f"正在连接 · {channel}…")
        self.states = {}
        self.signal.clear()
        self.leg_stops = []
        self.go.configure(text="停止声译")
        self.threads = []
        for path in paths:
            local_stop = threading.Event()
            self.leg_stops.append(local_stop)
            leg = Leg(self.audio, key, *path, local_stop, lambda *args: self.events.put(args),
                      channel=channel, openai_key=openai_key, routes=routes)
            self.states[leg.side] = "连接中"
            t = threading.Thread(target=leg.worker, args=(leg.connect,), daemon=True)
            self.threads.append(t)
            t.start()

    def poll(self):
        while not self.events.empty():
            kind, side, value = self.events.get()
            if kind in ("status", "retry", "error"):
                if self.stop and self.stop.is_set():
                    continue
                self.states[side] = value + " 收音中" if kind == "status" else value
                if kind != "status":
                    self.levels[side]["value"] = 0
                    self.partials[side].set("")
                elif side == "对方":
                    self.partials[side].set(self.signal.get(side, "已连接，等待对方说话"))
                if len(self.states) == 1 and kind == "status":
                    self.status.set(value + " 仅接收 · Teams 麦克风需选实体设备")
                else:
                    self.status.set("  |  ".join(f"{s} {v}" for s, v in self.states.items()))
            elif kind == "level":
                if self.states.get(side, "").endswith("收音中"):
                    self.levels[side]["value"] = value
            elif kind == "signal":
                self.signal[side] = value
                if self.states.get(side, "").endswith("收音中"):
                    self.partials[side].set(value)
            elif kind == "partial":
                self.partials[side].set(value[-48:] or self.signal.get(side, ""))
            elif kind == "delivered":
                self.sent += 1
                self.delivery.set(f"{self.mode.get()} · 已写入 CABLE Input 共 {self.sent} 句")
            elif kind == "line":
                self.log.configure(state="normal")
                self.log.insert("end", side + "   " + value + "\n", "translated" if value.startswith("→") else "source")
                self.log.delete("1.0", "end - 400 lines")
                self.log.see("end")
                self.log.configure(state="disabled")
            else:
                self.status.set(side + " · " + value)
        if self.stop and not any(t.is_alive() for t in self.threads):
            self.delivery.set("")
            self.stop = None
            self.go.configure(text="开始声译", state="normal")
            if self.status.get().startswith("正在关闭"):
                self.status.set("已停止，请恢复 Teams 设备")
            for side in self.levels:
                self.levels[side]["value"] = 0
                self.partials[side].set("")
            self.update()
        self.root.after(80, self.poll)

    def close(self):
        if self.stop:
            self.stop.set()
            for event in self.leg_stops:
                event.set()
            self.go.configure(state="disabled")
            self.status.set("正在关闭音频…")
            self.root.after(150, self.close)
        else:
            self.audio.terminate()
            self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    App(window)
    window.mainloop()

