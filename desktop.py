"""Offline desktop runner. CLI and graphical runs use the same engine."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from albumtrace.cli import main as engine

NAME, TITLE = "AlbumTrace", "相册核对　·　追溯照片与拍摄日期"
ACCENT, WASH = "#90421e", "#ffefe2"
PAPER, BACK, INK, MUTED, LINE = "#ffffff", "#f4f6f5", "#182b2a", "#4b605d", "#d3dfdb"
FONT = "Microsoft YaHei UI" if sys.platform == "win32" else "TkDefaultFont"
PLAIN = (FONT, 10)
BOLD = (FONT, 10, "bold")
STATS = [('matched', '内容匹配'), ('missing', '未精确匹配'), ('date_mismatch', '日期不同')]


def reveal(path: Path):
    if not path.exists():
        raise OSError(f"文件已被移走，请检查 {path}")
    if sys.platform == "win32":
        os.startfile(str(path))
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def value(var: tk.StringVar, name: str, directory: bool = False) -> Path:
    raw = var.get().strip().strip('"')
    if not raw:
        raise ValueError("请选择" + name)
    path = Path(raw).expanduser().resolve()
    if not (path.is_dir() if directory else path.is_file()):
        raise ValueError(f"{name}路径不存在或类型不正确\n{path}")
    return path


def execute(arguments: list[str], dest: Path, replies: queue.Queue):
    # No Tk calls from the worker, including attempts to read StringVar.
    text = io.StringIO()
    try:
        with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            code = engine(arguments + ["-o", str(dest)])
        if code:
            raise ValueError(text.getvalue().strip()[-1200:] or f"运行未完成，退出码 {code}")
        summary = json.loads((dest / "report.json").read_text(encoding="utf-8-sig"))["summary"]
        if not (dest / "report.html").is_file():
            raise ValueError("没有生成报告，请检查输出路径。")
        replies.put((summary, None))
    except (Exception, SystemExit) as exc:
        replies.put((None, str(exc) if not isinstance(exc, SystemExit)
                     else text.getvalue().strip()[-1200:] or "参数有误"))


def label(box, text, bold=False, color=INK, **kw):
    return tk.Label(box, text=text, bg=box["bg"], fg=color, anchor="w",
                    font=BOLD if bold else PLAIN, **kw)


def button(box, text, command, primary=False, **kw):
    bg, fg = (ACCENT, PAPER) if primary else (WASH, ACCENT)
    return tk.Button(box, text=text, command=command, font=BOLD, padx=14, pady=6,
                     bg=bg, fg=fg, bd=0, highlightthickness=1,
                     highlightbackground=box["bg"], highlightcolor=ACCENT,
                     disabledforeground="#79918a" if not primary else "#cbd8d4",
                     relief="flat", activebackground=INK, activeforeground=PAPER,
                     takefocus=True, cursor="hand2", **kw)


def entry(box, variable):
    return tk.Entry(box, font=PLAIN, bg="#fbfcfb", fg=INK, insertbackground=INK,
                    width=18, relief="flat", highlightthickness=1,
                    highlightbackground=LINE, highlightcolor=ACCENT,
                    textvariable=variable)


class Desktop:
    def __init__(self, root: tk.Tk, unattended=False):
        self.root, self.unattended = root, unattended
        self.busy = False
        self.last = None
        self.failure = None
        self.answers = queue.Queue()
        root.title(f"{NAME}  |  {TITLE}")
        root.configure(bg=BACK)
        root.protocol("WM_DELETE_WINDOW", self.close)
        scale = max(1, root.winfo_fpixels("1i") / 96)
        outer = tk.Frame(root, bg=BACK)
        outer.pack(fill="both", expand=True)
        self.canvas = canvas = tk.Canvas(outer, bg=BACK, highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.pack(side="left", fill="both", expand=True)
        canvas.configure(yscrollcommand=bar.set)
        body = tk.Frame(canvas, bg=BACK)
        window = canvas.create_window((0, 0), window=body, anchor="nw")

        def layout(event=None):
            height = body.winfo_reqheight()
            canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), height))
            if height > canvas.winfo_height():
                if not bar.winfo_manager():
                    bar.pack(side="right", fill="y")
            else:
                bar.pack_forget()
                canvas.yview_moveto(0)

        def resize(event):
            canvas.itemconfigure(window, width=event.width)
            layout()

        def wheel(event):
            if (body.winfo_reqheight() > canvas.winfo_height()
                    and not isinstance(event.widget, (tk.Listbox, ttk.Combobox))):
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

        body.bind("<Configure>", layout)
        canvas.bind("<Configure>", resize)
        root.bind("<MouseWheel>", wheel)
        root.bind("<Control-Return>", lambda e: self.start(False))
        head = tk.Frame(body, bg=ACCENT, padx=26, pady=19)
        head.pack(fill="x")
        self.demo_btn = tk.Button(head, text="运行示例", font=BOLD,
                                  command=lambda: self.start(True), fg=ACCENT, bg=PAPER,
                                  padx=17, pady=8, bd=0, relief="flat", cursor="hand2",
                                  activebackground=WASH, activeforeground=INK)
        self.demo_btn.pack(side="right", padx=(14, 0))
        tk.Label(head, text=NAME, fg=PAPER, bg=ACCENT, font=("Segoe UI", 18, "bold")).pack(anchor="w")
        tk.Label(head, text=TITLE, fg=PAPER, bg=ACCENT, font=(FONT, 11)).pack(anchor="w")

        self.form = tk.Frame(body, bg=PAPER, padx=20, pady=13, highlightthickness=1,
                             highlightbackground=LINE)
        self.form.pack(fill="x", padx=21, pady=(17, 12))
        self.fields()
        end = tk.Frame(body, bg=PAPER, padx=20, pady=12, highlightthickness=1, highlightbackground=LINE)
        end.pack(fill="x", padx=21)
        home = Path.home() / "Documents"
        self.base = tk.StringVar(value=str(home if home.is_dir() else Path.home()))
        self.pathline(end, "结果位置", self.base, folder=True)
        bottom = tk.Frame(end, bg=PAPER)
        bottom.pack(fill="x", pady=(7, 3))
        self.run_btn = button(bottom, "开始核对", lambda: self.start(False), True)
        self.run_btn.pack(side="right")
        label(bottom, "每次创建独立子目录，原件保持不变。", color=MUTED).pack(side="left", anchor="w")
        self.progress = ttk.Progressbar(body, mode="indeterminate", length=180)
        self.progress.pack(fill="x", padx=22, pady=(13, 0))
        self.progress.configure(style="Desk.Horizontal.TProgressbar")
        ttk.Style(root).configure("Desk.Horizontal.TProgressbar", thickness=5, background=ACCENT)
        status = tk.Frame(body, bg=BACK)
        status.pack(fill="x", padx=23, pady=(10, 17))
        self.state = label(status, "准备就绪", True, ACCENT)
        self.state.pack(anchor="w")
        self.note = label(status, "首次使用可以先运行示例。所有处理都在本机完成。", color=MUTED,
                          justify="left", wraplength=int(630*scale))
        self.note.pack(fill="x", pady=(4, 6))
        self.links = tk.Frame(status, bg=BACK)
        self.links.pack(fill="x")
        root.update_idletasks()
        width = max(int(755*scale), body.winfo_reqwidth()+23)
        height = min(body.winfo_reqheight()+6, root.winfo_screenheight()-int(94*scale))
        root.geometry(f"{min(width, root.winfo_screenwidth()-24)}x{height}")
        root.minsize(min(int(655*scale), root.winfo_screenwidth()-30), 382)

    def row(self, box, name):
        line = tk.Frame(box, bg=box["bg"])
        line.pack(fill="x", pady=5)
        label(line, name, True, width=10).pack(side="left")
        return line

    def pathline(self, box, name, var, ext=None, folder=False, after=None, extra=None):
        line = self.row(box, name)
        edit = entry(line, var)
        edit.pack(side="left", fill="x", expand=True, ipady=6)

        def browse():
            if folder:
                selected = filedialog.askdirectory(parent=self.root, title="选择" + name, mustexist=True)
            else:
                selected = filedialog.askopenfilename(parent=self.root, title="选择" + name,
                                                      filetypes=[(ext.upper(), "*." + ext)])
            if selected:
                var.set(selected)
                edit.xview_moveto(1)
                if after:
                    after()

        if extra:
            extra(line)
        button(line, "选择", browse).pack(side="right", padx=(8, 0))
        if after:
            edit.bind("<FocusOut>", lambda event: after())
            edit.bind("<Return>", lambda event: after())

    def tip(self, text):
        t = label(self.form, text, color=MUTED, justify="left")
        t.pack(fill="x", pady=(3, 7))
        t.bind("<Configure>", lambda ev: t.config(wraplength=max(260, ev.width-6)))

    def close(self):
        if self.busy:
            messagebox.showinfo("任务正在运行", "为保证输出完整，请等本次处理结束后再关闭。", parent=self.root)
        else:
            self.root.destroy()

    def start(self, demo=False, fixed_output=None):
        if self.busy:
            return
        self.failure = None
        try:
            args = ["demo"] if demo else self.arguments()
            if fixed_output is None:
                base = value(self.base, "结果位置", True)
                stamp = time.strftime("%Y%m%d-%H%M%S")
                fixed_output = base / (NAME + ("-demo-" if demo else "-") + stamp + f"-{time.time_ns()%10000:04d}")
            dest = Path(fixed_output).resolve()
            if dest.exists():
                raise ValueError("目标目录已存在，请换一个位置。")
            self.validate_out(dest, demo)
        except (OSError, ValueError, RuntimeError) as exc:
            self.failure = str(exc)
            if not self.unattended:
                messagebox.showerror("请检查输入", self.failure, parent=self.root)
            return
        self.busy = True
        self.last = None
        for w in self.links.winfo_children():
            w.destroy()
        self.run_btn.configure(state="disabled")
        self.demo_btn.configure(state="disabled")
        self.progress.start(12)
        self.state.config(text="正在运行示例…" if demo else "正在核对，请稍候…", fg=ACCENT)
        self.note.config(text=f"将写入 {dest.name}。当前任务使用点击时的输入。")
        threading.Thread(target=execute, args=(args, dest, self.answers), daemon=True).start()
        started = time.monotonic()

        def poll():
            try:
                summary, error = self.answers.get_nowait()
            except queue.Empty:
                self.state.config(text=f"正在{'运行示例' if demo else '核对'}，已用 {int(time.monotonic()-started)} 秒")
                self.root.after(150, poll)
                return
            self.progress.stop()
            self.busy = False
            self.demo_btn.configure(state="normal")
            self.run_btn.configure(state="normal")
            if error is not None:
                self.failure = error
                self.state.config(text="未完成", fg="#9c3e1d")
                self.note.config(text=error)
                if not self.unattended:
                    messagebox.showerror("未完成", error, parent=self.root)
                return
            self.last = dest
            counts = "    ".join(f"{title} {summary[key]}" for key, title in STATS if key in summary)
            self.state.config(text=("示例完成    " if demo else "核对完成    ") + counts)
            self.note.config(text=str(dest))
            for title, file in [('查看报告', 'report.html'), ('结果目录', '')]:
                target = dest/file
                if target.exists():
                    button(self.links, title, lambda p=target: self.open(p),
                           file=="report.html").pack(side="left", padx=(0, 9))
            if demo:
                self.demo_inputs(dest)
            self.root.after_idle(self.show_end)

        self.root.after(80, poll)

    def show_end(self):
        self.root.update_idletasks()
        self.canvas.yview_moveto(1)

    def open(self, path):
        try:
            reveal(path)
        except OSError as exc:
            messagebox.showerror("无法打开", str(exc), parent=self.root)

    


    def fields(self):
        self.target, self.manifest = tk.StringVar(), tk.StringVar()
        source = self.row(self.form, "原件批次")
        controls = tk.Frame(source, bg=PAPER)
        controls.pack(side="right", padx=(8, 0))
        button(controls, "添加目录", self.add).pack(fill="x", pady=(0, 3))
        button(controls, "移出列表", self.remove).pack(fill="x")
        box = tk.Frame(source, bg=PAPER)
        box.pack(side="left", fill="x", expand=True)
        self.sources = tk.Listbox(box, height=4, font=PLAIN, exportselection=0,
                                  selectmode="extended", selectbackground=ACCENT,
                                  highlightbackground=LINE, highlightcolor=ACCENT, bg="#fbfcfb",
                                  fg=INK, relief="flat", bd=0)
        scroll = ttk.Scrollbar(box, orient="horizontal", command=self.sources.xview)
        vert = ttk.Scrollbar(box, command=self.sources.yview)
        self.sources.configure(xscrollcommand=scroll.set, yscrollcommand=vert.set)
        scroll.pack(side="bottom", fill="x")
        vert.pack(side="right", fill="y")
        self.sources.pack(side="left", fill="x", expand=True)
        self.sources.bind("<Delete>", lambda ev: self.remove())
        self.tip("逐批添加已解压的原件目录，保留同名文件旁的 JSON。移出列表不会删除文件。")
        self.pathline(self.form, "目标相册", self.target, folder=True)
        self.pathline(self.form, "日期清单", self.manifest, "csv")
        self.tip("可选 CSV 含 path、taken_at 两列，填写相对目标路径与带时区的日期。仅凭文件内容无法确认相册显示的日期。")

    def add(self):
        path = filedialog.askdirectory(parent=self.root, title="添加一个原件目录", mustexist=True)
        if path:
            p = Path(path).resolve()
            if p not in [Path(x) for x in self.sources.get(0, "end")]:
                self.sources.insert("end", str(p))
                self.sources.see("end")

    def remove(self):
        for n in reversed(self.sources.curselection()):
            self.sources.delete(n)

    def arguments(self):
        if not self.sources.size():
            raise ValueError("请至少添加一批原件。")
        args = ["run"]
        for path in self.sources.get(0, "end"):
            args.extend(["--source", path])
        args.extend(["--target", str(value(self.target, "目标相册", True))])
        if self.manifest.get().strip():
            args.extend(["--manifest", str(value(self.manifest, "日期清单"))])
        return args

    def demo_inputs(self, dest):
        if not self.sources.size() and not self.target.get() and not self.manifest.get():
            base = dest / "sample"
            for name in ("source-a", "source-b"):
                self.sources.insert("end", str(base/name))
            self.target.set(str(base/"target"))
            self.manifest.set(str(base/"manifest.csv"))

    def validate_out(self, dest, demo):
        paths = list(self.sources.get(0,"end"))
        if self.target.get().strip():
            paths.append(self.target.get().strip().strip('"'))
        if any(dest.is_relative_to(Path(p).expanduser().resolve()) for p in paths):
            raise ValueError("请把结果放在原件和相册目录以外。")


def main():
    # Windowed Windows executables have no console streams.
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()
    args = sys.argv[1:]
    if args and args[0] in {"demo", "run", "--help", "-h"}:
        return engine(args)
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    root.withdraw()
    if len(args) == 2 and args[0] == "--demo-to":
        ui = Desktop(root, unattended=True)
        ui.start(True, Path(args[1]))

        def done():
            if ui.busy:
                root.after(100, done)
            else:
                root.quit()
        root.after(150, done)
        root.mainloop()
        root.destroy()
        return 0 if ui.last else 2
    if args:
        messagebox.showerror(NAME, "直接双击程序即可启动。命令行参数请查看 README。", parent=root)
        return 2
    app = Desktop(root)
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
