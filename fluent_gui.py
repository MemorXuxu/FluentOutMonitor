"""
Fluent Out Monitor - GUI
Tkinter + Matplotlib 实现
功能：选择文件 -> 解析 -> 选择 X/Y 轴 -> 截断 -> FFT -> 画图 / 监控
"""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import os
from datetime import datetime
import threading

import numpy as np
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
import mplcursors

# ---- Matplotlib 全局字体设置 ----
matplotlib.rcParams["font.family"] = "serif"
matplotlib.rcParams["font.serif"] = ["Times New Roman"]
matplotlib.rcParams["mathtext.fontset"] = "stix"

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from fluent_monitor import parse_fluent_out, find_time_step_col, find_flow_time_col


class FluentMonitorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Fluent Out Monitor")
        self.root.geometry("620x750")
        self.root.resizable(True, True)

        # ---- 数据状态 ----
        self.parsed_result = None       # parse_fluent_out 返回的 dict
        self.x_info = None              # select_x_column 风格的结果
        self.y_check_vars = []          # [(col_idx, var_name, tk.BooleanVar), ...]
        self.plot_windows = []          # 已打开的 Matplotlib 窗口 (fig 列表)
        self.line_artists = {}          # {col_idx: (fig, ax_time, ax_freq, line_old, line_new, line_fft)}
        self._prev_data_len = 0         # 上一次数据行数，用于区分新增点
        self.auto_deltaT = None         # 从 flow-time 自动估算的 deltaT
        self.monitor_job = None         # after() 定时任务 ID
        self.monitoring = False

        self._build_ui()

    # ================================================================
    # UI 构建
    # ================================================================
    def _build_ui(self):
        # ---- 第1行：文件选择 ----
        frm_file = ttk.LabelFrame(self.root, text="文件设置", padding=8)
        frm_file.pack(fill=tk.X, padx=10, pady=(10, 5))

        ttk.Label(frm_file, text="文件:").grid(row=0, column=0, sticky=tk.W)
        self.entry_file = ttk.Entry(frm_file, width=50)
        self.entry_file.grid(row=0, column=1, padx=(5, 5), sticky=tk.EW)
        ttk.Button(frm_file, text="浏览...", command=self._browse_file).grid(row=0, column=2)
        ttk.Button(frm_file, text="解析", command=self._parse_file).grid(row=0, column=3, padx=(5, 0))
        frm_file.columnconfigure(1, weight=1)

        # ---- 第2行：刷新间隔 + 监控按钮 ----
        frm_ctrl = ttk.LabelFrame(self.root, text="监控控制", padding=8)
        frm_ctrl.pack(fill=tk.X, padx=10, pady=5)

        ttk.Label(frm_ctrl, text="刷新间隔(秒):").grid(row=0, column=0, sticky=tk.W)
        self.entry_interval = ttk.Entry(frm_ctrl, width=6)
        self.entry_interval.insert(0, "2")
        self.entry_interval.grid(row=0, column=1, padx=(5, 15))

        self.btn_start = ttk.Button(frm_ctrl, text="开始监控", command=self._start_monitor)
        self.btn_start.grid(row=0, column=2, padx=(0, 5))

        self.btn_pause = ttk.Button(frm_ctrl, text="暂停", command=self._pause_monitor, state=tk.DISABLED)
        self.btn_pause.grid(row=0, column=3)

        # ---- 第3行：X 轴选择 ----
        self.frm_x = ttk.LabelFrame(self.root, text="X 轴变量", padding=8)
        self.frm_x.pack(fill=tk.X, padx=10, pady=5)
        self.x_var = tk.StringVar(value="")
        self.lbl_x_placeholder = ttk.Label(self.frm_x, text="请先解析文件")
        self.lbl_x_placeholder.pack(anchor=tk.W)

        # ---- 第4行：Y 轴选择 ----
        self.frm_y = ttk.LabelFrame(self.root, text="Y 轴变量", padding=8)
        self.frm_y.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        self.lbl_y_placeholder = ttk.Label(self.frm_y, text="请先解析文件")
        self.lbl_y_placeholder.pack(anchor=tk.W)

        # Y 变量 checkbox 区域（可滚动）
        self.y_canvas = tk.Canvas(self.frm_y, height=120, highlightthickness=0)
        self.y_scrollbar = ttk.Scrollbar(self.frm_y, orient=tk.VERTICAL, command=self.y_canvas.yview)
        self.y_inner = ttk.Frame(self.y_canvas)
        self.y_inner.bind("<Configure>", lambda e: self.y_canvas.configure(scrollregion=self.y_canvas.bbox("all")))
        self.y_canvas.create_window((0, 0), window=self.y_inner, anchor="nw")
        self.y_canvas.configure(yscrollcommand=self.y_scrollbar.set)

        # ---- 第5行：截断设置 ----
        frm_cut = ttk.LabelFrame(self.root, text="数据截断 (可选)", padding=8)
        frm_cut.pack(fill=tk.X, padx=10, pady=5)

        ttk.Label(frm_cut, text="前截断 (去掉前N个):").grid(row=0, column=0, sticky=tk.W, padx=(0, 5))
        self.entry_cut_front = ttk.Entry(frm_cut, width=8)
        self.entry_cut_front.insert(0, "0")
        self.entry_cut_front.grid(row=0, column=1, padx=(0, 15))

        ttk.Label(frm_cut, text="后截断 (去掉后N个):").grid(row=0, column=2, sticky=tk.W, padx=(0, 5))
        self.entry_cut_rear = ttk.Entry(frm_cut, width=8)
        self.entry_cut_rear.insert(0, "0")
        self.entry_cut_rear.grid(row=0, column=3)

        # ---- 第6行：FFT 设置 ----
        frm_fft = ttk.LabelFrame(self.root, text="FFT 分析 (可选)", padding=8)
        frm_fft.pack(fill=tk.X, padx=10, pady=5)

        self.fft_enable_var = tk.BooleanVar(value=False)
        self.cb_fft = ttk.Checkbutton(
            frm_fft, text="启用 FFT", variable=self.fft_enable_var,
            command=self._toggle_fft
        )
        self.cb_fft.grid(row=0, column=0, padx=(0, 15))

        ttk.Label(frm_fft, text="deltaT (秒):").grid(row=0, column=1, sticky=tk.W, padx=(0, 5))
        self.entry_deltaT = ttk.Entry(frm_fft, width=8, state=tk.DISABLED)
        self.entry_deltaT.insert(0, "0.0001")
        self.entry_deltaT.grid(row=0, column=2)
        ttk.Label(frm_fft, text="  (采样率 fs = 1/deltaT)").grid(row=0, column=3, sticky=tk.W)

        # ---- 第7行：画图按钮 ----
        frm_btn = ttk.Frame(self.root, padding=8)
        frm_btn.pack(fill=tk.X, padx=10, pady=(5, 10))

        self.btn_plot = ttk.Button(frm_btn, text="立即画图", command=self._plot)
        self.btn_plot.pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(frm_btn, text="退出", command=self._on_close).pack(side=tk.RIGHT)

        # 状态栏
        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W).pack(
            fill=tk.X, side=tk.BOTTOM, padx=10, pady=(0, 5))

    def _toggle_fft(self):
        if self.fft_enable_var.get():
            self.entry_deltaT.config(state=tk.NORMAL)
            # 如果有 flow-time 列，自动填入估算的 deltaT
            if self.auto_deltaT is not None:
                self.entry_deltaT.delete(0, tk.END)
                self.entry_deltaT.insert(0, str(self.auto_deltaT))
        else:
            self.entry_deltaT.config(state=tk.DISABLED)

    def _get_deltaT(self):
        """读取 deltaT，返回 float，无效则返回 None"""
        try:
            val = float(self.entry_deltaT.get().strip())
            if val <= 0:
                raise ValueError
            return val
        except ValueError:
            return None

    # ================================================================
    # 文件浏览 & 解析
    # ================================================================
    def _browse_file(self):
        path = filedialog.askopenfilename(
            title="选择 Fluent 输出文件",
            filetypes=[("OUT 文件", "*.out"), ("文本文件", "*.txt"), ("所有文件", "*.*")]
        )
        if path:
            self.entry_file.delete(0, tk.END)
            self.entry_file.insert(0, path)
            self._parse_file()

    def _parse_file(self):
        filepath = self.entry_file.get().strip()
        if not filepath:
            messagebox.showwarning("提示", "请先选择文件")
            return
        if not os.path.exists(filepath):
            messagebox.showerror("错误", f"文件不存在:\n{filepath}")
            return

        self.parsed_result = parse_fluent_out(filepath, verbose=True)
        ts = datetime.now().strftime("%H:%M:%S")
        if not self.parsed_result["valid"]:
            self.status_var.set(f"[{ts}] 警告: 变量数与列数不匹配")
        else:
            self.status_var.set(f"[{ts}] 解析完成: {self.parsed_result['row_count']}行 x {self.parsed_result['column_count']}列")

        # 从 flow-time 列自动计算 deltaT
        self._compute_auto_deltaT()

        self._build_x_options()
        self._build_y_options()

    def _compute_auto_deltaT(self):
        """从 flow-time 列相邻差值的中位数估算 deltaT"""
        result = self.parsed_result
        ft = find_flow_time_col(result["variables"], result["row_count"], verbose=False)
        if ft["found"] and len(result["data_rows"]) >= 2:
            ft_vals = np.array([row[ft["col_index"]] for row in result["data_rows"]])
            diffs = np.diff(ft_vals)
            # 用中位数抗浮点误差，再保留6位有效数字
            self.auto_deltaT = round(float(np.median(diffs[diffs > 0])), 8)
            print(f"[{datetime.now().strftime('%H:%M:%S')}] flow-time deltaT = {self.auto_deltaT:.6g} s")
        else:
            self.auto_deltaT = None

    # ---- X 轴 Radio ----
    def _build_x_options(self):
        for w in self.frm_x.winfo_children():
            w.destroy()

        result = self.parsed_result
        ts = find_time_step_col(result["variables"], result["row_count"], verbose=False)
        ft = find_flow_time_col(result["variables"], result["row_count"], verbose=False)

        if not ts["found"] and not ft["found"]:
            self.x_info = {"found": False, "col_index": None, "var_name": "row_index", "x_type": "row_index"}
            ttk.Label(self.frm_x, text="未找到 Time Step / flow-time，将使用行序号作为 X 轴").pack(anchor=tk.W)
            return

        self.x_var = tk.StringVar()
        row_frame = ttk.Frame(self.frm_x)
        row_frame.pack(anchor=tk.W, fill=tk.X)

        if ts["found"]:
            ttk.Radiobutton(row_frame, text=f"Time Step (列{ts['col_index']})", variable=self.x_var, value="ts").pack(side=tk.LEFT, padx=(0, 20))
        if ft["found"]:
            ttk.Radiobutton(row_frame, text=f"flow-time (列{ft['col_index']})", variable=self.x_var, value="ft").pack(side=tk.LEFT)

        # 默认选第一个
        if ts["found"]:
            self.x_var.set("ts")
        elif ft["found"]:
            self.x_var.set("ft")

        # 保存引用
        self._ts = ts
        self._ft = ft

    def _resolve_x(self):
        """根据 Radio 选择返回 X 数据"""
        result = self.parsed_result
        ts = self._ts
        ft = self._ft
        choice = self.x_var.get()

        if choice == "ts" and ts["found"]:
            self.x_info = {"found": True, "col_index": ts["col_index"], "var_name": "Time Step", "x_type": "variable"}
            return [row[ts["col_index"]] for row in result["data_rows"]]
        elif choice == "ft" and ft["found"]:
            self.x_info = {"found": True, "col_index": ft["col_index"], "var_name": "flow-time", "x_type": "variable"}
            return [row[ft["col_index"]] for row in result["data_rows"]]
        else:
            self.x_info = {"found": False, "col_index": None, "var_name": "row_index", "x_type": "row_index"}
            return list(range(1, result["row_count"] + 1))

    # ---- Y 轴 Checkbox ----
    def _build_y_options(self):
        for w in self.y_inner.winfo_children():
            w.destroy()

        result = self.parsed_result
        variables = result["variables"]
        row_count = result["row_count"]
        ts = find_time_step_col(variables, row_count, verbose=False)
        ft = find_flow_time_col(variables, row_count, verbose=False)

        exclude = set()
        if ts["found"]:
            exclude.add(ts["col_index"])
        if ft["found"]:
            exclude.add(ft["col_index"])

        self.y_check_vars = []
        for col_idx, var_name in enumerate(variables):
            if col_idx in exclude:
                continue
            var = tk.BooleanVar(value=False)
            cb = ttk.Checkbutton(self.y_inner, text=f"[列{col_idx}] {var_name}", variable=var)
            cb.pack(anchor=tk.W, padx=5, pady=1)
            self.y_check_vars.append((col_idx, var_name, var))

        # 全选 / 清空按钮
        frm_btns = ttk.Frame(self.y_inner)
        frm_btns.pack(anchor=tk.W, pady=(5, 0), padx=5)
        ttk.Button(frm_btns, text="全选", command=self._y_select_all).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(frm_btns, text="清空", command=self._y_select_none).pack(side=tk.LEFT)

        # 显示画布 + 滚动条
        self.y_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.y_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 重新布局 placeholder
        self.lbl_y_placeholder.pack_forget()

    def _y_select_all(self):
        for _, _, var in self.y_check_vars:
            var.set(True)

    def _y_select_none(self):
        for _, _, var in self.y_check_vars:
            var.set(False)

    def _get_selected_y(self):
        """返回选中的 Y 列索引列表"""
        return [col_idx for col_idx, _, var in self.y_check_vars if var.get()]

    # ---- 截断 ----
    def _get_truncation(self):
        try:
            front = int(self.entry_cut_front.get().strip() or "0")
            rear = int(self.entry_cut_rear.get().strip() or "0")
            return max(0, front), max(0, rear)
        except ValueError:
            return 0, 0

    # ================================================================
    # FFT 计算
    # ================================================================
    def _compute_fft(self, y_data, deltaT):
        """去均值后做 FFT，返回 (freq_positive, mag_positive)"""
        N = len(y_data)
        y_demean = y_data - np.mean(y_data)      # 去掉直流分量
        y_fft = np.fft.fft(y_demean)
        freq = np.fft.fftfreq(N, d=deltaT)
        mag = np.abs(y_fft) / N                   # 归一化
        mask = freq >= 0                           # 只取正频率
        return freq[mask], mag[mask]

    # ================================================================
    # 画图（创建新窗口）
    # ================================================================
    def _plot(self, from_monitor=False):
        if self.parsed_result is None:
            messagebox.showwarning("提示", "请先解析文件")
            return

        y_cols = self._get_selected_y()
        if not y_cols:
            messagebox.showwarning("提示", "请至少选择一个 Y 轴变量")
            return

        # FFT 参数检查
        do_fft = self.fft_enable_var.get()
        deltaT = None
        if do_fft:
            deltaT = self._get_deltaT()
            if deltaT is None:
                messagebox.showerror("错误", "FFT 需要有效的 deltaT (正数，单位秒)")
                return

        x_data_all = self._resolve_x()
        data_rows = self.parsed_result["data_rows"]
        variables = self.parsed_result["variables"]
        front, rear = self._get_truncation()

        # 截断
        total = len(data_rows)
        if front + rear >= total:
            messagebox.showerror("错误", f"截断过大: 前{front}+后{rear} >= 总行数{total}")
            return
        x_data = x_data_all[front: total - rear] if rear > 0 else x_data_all[front:]
        y_rows = data_rows[front: total - rear] if rear > 0 else data_rows[front:]

        # 如果已有窗口且是监控刷新 -> 原地更新
        if from_monitor and self.line_artists:
            self._plot_update(x_data, y_rows, y_cols, variables, do_fft, deltaT)
            return

        # ---- 否则创建新窗口 ----
        self.line_artists.clear()
        for fig in self.plot_windows:
            plt.close(fig)
        self.plot_windows.clear()
        self._prev_data_len = len(y_rows)

        for col_idx in y_cols:
            y_data = np.array([row[col_idx] for row in y_rows])
            var_name = variables[col_idx]

            if do_fft:
                fig = plt.figure(figsize=(8, 7))
                fig.canvas.manager.set_window_title(var_name)
                ax_time = fig.add_subplot(211)
                ax_freq = fig.add_subplot(212)
            else:
                fig = plt.figure(figsize=(8, 5))
                fig.canvas.manager.set_window_title(var_name)
                ax_time = fig.add_subplot(111)
                ax_freq = None

            # -- 时域曲线 --
            (line_old,) = ax_time.plot(x_data, y_data, marker=".", markersize=6,
                                        linewidth=0.8, color="steelblue", label="Existing")
            (line_new,) = ax_time.plot([], [], marker=".", markersize=6,
                                        linewidth=0, color="red", label="New")
            ax_time.set_xlabel(self.x_info["var_name"])
            ax_time.set_ylabel(var_name)
            ax_time.set_title(var_name)
            ax_time.grid(True, alpha=0.3)
            ax_time.legend(loc="best", fontsize=8)
            # 可点击取值的交互光标
            mplcursors.cursor([line_old, line_new], hover=False)

            # -- 频域曲线 --
            line_fft = None
            if do_fft:
                freq, mag = self._compute_fft(y_data, deltaT)
                delta_f = 1.0 / (len(y_data) * deltaT)  # 频率分辨率
                (line_fft,) = ax_freq.plot(freq, mag, color="darkorange", linewidth=0.8,
                                            marker=".", markersize=4)
                ax_freq.set_xlabel("Frequency (Hz)")
                ax_freq.set_ylabel("Magnitude")
                ax_freq.set_title(f"{var_name} - FFT (fs={1/deltaT:.1f} Hz, demeaned)")
                ax_freq.grid(True, alpha=0.3)
                ax_freq.text(0.02, 0.95, f"df = {delta_f:.3g} Hz",
                             transform=ax_freq.transAxes, fontsize=9,
                             verticalalignment="top",
                             bbox=dict(boxstyle="round,pad=0.3", facecolor="white", alpha=0.7))
                mplcursors.cursor(line_fft, hover=False)

            fig.tight_layout()
            fig.show()

            self.plot_windows.append(fig)
            self.line_artists[col_idx] = (fig, ax_time, ax_freq, line_old, line_new, line_fft)

        ts = datetime.now().strftime("%H:%M:%S")
        fft_tag = " +FFT" if do_fft else ""
        self.status_var.set(f"[{ts}] 已绘制 {len(y_cols)} 个变量{fft_tag}")
        if not from_monitor:
            print(f"[{ts}] 画图完成: {[variables[c] for c in y_cols]}{fft_tag}")

    # ================================================================
    # 画图更新（监控刷新，原地）
    # ================================================================
    def _plot_update(self, x_data, y_rows, y_cols, variables, do_fft, deltaT):
        """监控模式：原地更新已有曲线 + 可选 FFT"""
        cur_len = len(y_rows)
        prev_len = self._prev_data_len

        for col_idx, (fig, ax_time, ax_freq, line_old, line_new, line_fft) in self.line_artists.items():
            if col_idx not in y_cols:
                continue
            y_data = np.array([row[col_idx] for row in y_rows])

            # -- 时域 --
            if cur_len > prev_len:
                line_old.set_data(x_data[:prev_len], y_data[:prev_len])
                line_new.set_data(x_data[prev_len:], y_data[prev_len:])
                line_new.set_linestyle("-")
                line_new.set_linewidth(0.8)
            else:
                line_old.set_data(x_data, y_data)
                line_new.set_data([], [])

            ax_time.relim()
            ax_time.autoscale_view()

            # -- 频域（FFT 模式）--
            if do_fft and ax_freq is not None and line_fft is not None and deltaT is not None:
                freq, mag = self._compute_fft(y_data, deltaT)
                line_fft.set_data(freq, mag)
                # 更新频率分辨率文本
                delta_f = 1.0 / (len(y_data) * deltaT)
                for txt in ax_freq.texts:
                    txt.set_text(f"df = {delta_f:.3g} Hz")
                ax_freq.relim()
                ax_freq.autoscale_view()

            fig.canvas.draw_idle()

        self._prev_data_len = cur_len

        ts = datetime.now().strftime("%H:%M:%S")
        new_pts = max(0, cur_len - prev_len)
        fft_tag = " +FFT" if do_fft else ""
        self.status_var.set(f"[{ts}] 刷新完成: {len(y_cols)} 个变量, +{new_pts} 个新点{fft_tag}")
        print(f"[{ts}] 刷新完成, 新增 {new_pts} 个数据点{fft_tag}")

    # ================================================================
    # 监控循环
    # ================================================================
    def _start_monitor(self):
        if self.parsed_result is None:
            messagebox.showwarning("提示", "请先解析文件")
            return
        y_cols = self._get_selected_y()
        if not y_cols:
            messagebox.showwarning("提示", "请至少选择一个 Y 轴变量")
            return

        try:
            interval = float(self.entry_interval.get().strip())
            if interval <= 0:
                raise ValueError
            self.interval_ms = int(interval * 1000)
        except ValueError:
            messagebox.showerror("错误", "刷新间隔必须为正数（秒）")
            return

        self.monitoring = True
        self.btn_start.config(state=tk.DISABLED)
        self.btn_pause.config(state=tk.NORMAL)
        ts = datetime.now().strftime("%H:%M:%S")
        self.status_var.set(f"[{ts}] 监控中... 间隔 {interval}s")

        print(f"[{ts}] 开始监控")
        self._monitor_tick()

    def _monitor_tick(self):
        if not self.monitoring:
            return

        filepath = self.entry_file.get().strip()
        if os.path.exists(filepath):
            # 重新解析文件（静默模式，不在 console 打日志）
            self.parsed_result = parse_fluent_out(filepath, verbose=False)
            self._compute_auto_deltaT()        # 更新 deltaT 估算

            # 原地刷新曲线（不再关闭窗口）
            self._plot(from_monitor=True)
        else:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] 文件不存在，跳过刷新")

        # 安排下一次刷新
        self.monitor_job = self.root.after(self.interval_ms, self._monitor_tick)

    def _pause_monitor(self):
        self.monitoring = False
        if self.monitor_job:
            self.root.after_cancel(self.monitor_job)
            self.monitor_job = None
        self.btn_start.config(state=tk.NORMAL)
        self.btn_pause.config(state=tk.DISABLED)
        ts = datetime.now().strftime("%H:%M:%S")
        self.status_var.set(f"[{ts}] 已暂停")
        print(f"[{ts}] 暂停监控")

    # ================================================================
    # 关闭
    # ================================================================
    def _on_close(self):
        self._pause_monitor()
        for fig in self.plot_windows:
            plt.close(fig)
        self.root.destroy()


# ================================================================
# 入口
# ================================================================
if __name__ == "__main__":
    root = tk.Tk()
    app = FluentMonitorApp(root)
    root.protocol("WM_DELETE_WINDOW", app._on_close)
    root.mainloop()
