import tkinter as tk
from tkinter import ttk, messagebox
import custom_models as models


def edit(app):
    window = tk.Toplevel(app.root)
    window.title("自定义模型 · OpenAI 兼容 API")
    window.transient(app.root)
    window.grab_set()
    box = ttk.Frame(window, padding=16)
    box.pack(fill="both", expand=True)
    box.columnconfigure(1, weight=1)
    profiles = app.models["profiles"]
    name = tk.StringVar(value=app.models["active"])
    ttk.Label(box, text="方案名称").grid(row=0, column=0, sticky="w")
    picker = ttk.Combobox(box, values=list(profiles), textvariable=name, width=30)
    picker.grid(row=0, column=1, sticky="ew")
    ttk.Label(box, text="填写含 /v1 的基础地址或完整接口。空白环节沿用主窗口渠道。\n保存后方案和 Key 将在本机加密保存。更改地址会清空该行 Key。").grid(
        row=1, column=0, columnspan=3, sticky="w", pady=8)
    fields = {}
    tabs = ttk.Notebook(box)
    tabs.grid(row=2, column=0, columnspan=3, sticky="ew")
    for stage, title in models.STAGES.items():
        pane = ttk.LabelFrame(tabs, text=title + "   " + models.PATHS[stage], padding=8)
        tabs.add(pane, text=title)
        pane.columnconfigure(1, weight=1)
        fields[stage] = row = {}
        for j, (key, label) in enumerate([("url", "地址"), ("model", "模型 ID"), ("key", "API Key")]):
            ttk.Label(pane, text=label).grid(row=j, column=0, sticky="w")
            row[key] = tk.StringVar()
            ttk.Entry(pane, width=54, textvariable=row[key], show="●" if key == "key" else "").grid(
                row=j, column=1, sticky="ew", padx=8, pady=1)
        row["url"].trace_add("write", lambda *_, current=row: current["key"].set(""))
        if stage == "tts":
            voices = ttk.Frame(pane)
            voices.grid(row=3, column=0, columnspan=2, pady=3)
            for lang, label in (("zh", "普通话"), ("yue", "粤语"), ("en", "英语")):
                ttk.Label(voices, text=label).pack(side="left")
                row[lang] = tk.StringVar()
                ttk.Entry(voices, textvariable=row[lang], width=10).pack(side="left", padx=5)

    def fill(*_):
        profile = profiles.get(name.get(), {})
        for stage, row in fields.items():
            for key, var in row.items():
                var.set(profile.get(stage, {}).get(key, "alloy" if key in ("zh","yue","en") else ""))

    def commit(action):
        chosen = name.get().strip()
        updated = profiles.copy()
        active = ""
        if action == "delete":
            if chosen not in profiles or not messagebox.askyesno("删除", f"删除方案 {chosen} 和对应 Key？", parent=window):
                return
            del updated[chosen]
            active = app.models["active"] if app.models["active"] != chosen else ""
        if action == "save":
            config = {}
            try:
                if not chosen:
                    raise ValueError("请填写方案名称")
                for stage, row in fields.items():
                    values = {k: v.get().strip() for k,v in row.items()}
                    if not any(values[k] for k in ("url","model","key")):
                        continue
                    models.endpoint(stage, values)
                    if stage == "tts" and not all(values[k] for k in ("zh","yue","en")):
                        raise ValueError("请填写三个音色 ID，可相同")
                    config[stage] = values
                if not config:
                    raise ValueError("至少填写一个环节")
            except ValueError as exc:
                messagebox.showerror("配置无效", str(exc), parent=window)
                return
            updated[chosen] = config
            active = chosen
        data = {"profiles": updated, "active": active}
        try:
            models.save(app.model_path, data)
        except Exception:
            messagebox.showerror("保存失败", "无法加密保存配置，请检查当前用户的文件权限。", parent=window)
            return
        app.models = data
        app.update()
        window.destroy()

    picker.bind("<<ComboboxSelected>>", fill)
    fill()
    ttk.Button(box, text="新增", command=lambda: (name.set(""), fill())).grid(row=0, column=2)
    actions = ttk.Frame(box)
    actions.grid(row=5, column=0, columnspan=3, sticky="e", pady=8)
    for label, action in (("删除方案","delete"), ("停用自定义","off"), ("保存并启用","save")):
        ttk.Button(actions, text=label, command=lambda a=action: commit(a)).pack(side="left", padx=4)
