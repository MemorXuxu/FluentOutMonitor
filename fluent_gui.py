"""
Fluent Out Monitor - GUI (PyQt5 + PyQtGraph)  v2.0.0
"""
import sys
import os
from datetime import datetime
import numpy as np

from PyQt5 import QtWidgets, QtCore, QtGui
import pyqtgraph as pg

from fluent_monitor import parse_fluent_out, find_time_step_col, find_flow_time_col

# ---- PyQtGraph 全局设置 ----
pg.setConfigOption("background", "w")
pg.setConfigOption("foreground", "k")
pg.setConfigOptions(antialias=True)


# ================================================================
# 单个变量的画图窗口
# ================================================================
class VariablePlotWindow(pg.GraphicsLayoutWidget):
    """一个物理变量的独立画图窗口，支持时域 + 可选 FFT 频域"""

    def __init__(self, var_name, x_label, do_fft=False, parent=None):
        super().__init__(parent=parent, title=var_name, show=True)
        self.var_name = var_name
        self.x_label = x_label
        self.do_fft = do_fft
        self.resize(850, 700 if do_fft else 520)

        # 时域子图
        self.p_time = self.addPlot(row=0, col=0, title=var_name)
        self.p_time.setLabel("bottom", x_label)
        self.p_time.setLabel("left", var_name)
        self.p_time.showGrid(x=True, y=True, alpha=0.3)
        self.p_time.enableAutoRange(axis='xy')
        self.curve_old = self.p_time.plot(pen=pg.mkPen("steelblue", width=1.2),
                                           symbol="o", symbolSize=6, symbolBrush="steelblue",
                                           name="Existing")
        self.curve_new = self.p_time.plot(pen=pg.mkPen("red", width=1.2),
                                           symbol="o", symbolSize=6, symbolBrush="red",
                                           name="New")
        if parent is None:
            self.p_time.addLegend()

        # 十字光标
        self.vline = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("gray", style=QtCore.Qt.DashLine))
        self.hline = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen("gray", style=QtCore.Qt.DashLine))
        self.p_time.addItem(self.vline, ignoreBounds=True)
        self.p_time.addItem(self.hline, ignoreBounds=True)
        self.hover_label = pg.TextItem("", anchor=(1, 1), color="k")
        self.p_time.addItem(self.hover_label)

        # 频域子图
        self.p_freq = None
        self.curve_fft = None
        if do_fft:
            self.p_freq = self.addPlot(row=1, col=0, title=f"{var_name} - FFT (demeaned)")
            self.p_freq.setLabel("bottom", "Frequency (Hz)")
            self.p_freq.setLabel("left", "Magnitude")
            self.p_freq.showGrid(x=True, y=True, alpha=0.3)
            self.p_freq.enableAutoRange(axis='xy')
            self.curve_fft = self.p_freq.plot(pen=pg.mkPen("darkorange", width=1.0),
                                               symbol="o", symbolSize=4, symbolBrush="darkorange")
            self.freq_label = pg.TextItem("", anchor=(0, 1), color="gray")
            self.p_freq.addItem(self.freq_label)

            # 频域十字光标
            self.freq_vline = pg.InfiniteLine(angle=90, movable=False,
                                               pen=pg.mkPen("gray", style=QtCore.Qt.DashLine))
            self.freq_hline = pg.InfiniteLine(angle=0, movable=False,
                                               pen=pg.mkPen("gray", style=QtCore.Qt.DashLine))
            self.p_freq.addItem(self.freq_vline, ignoreBounds=True)
            self.p_freq.addItem(self.freq_hline, ignoreBounds=True)
            self.freq_hover_label = pg.TextItem("", anchor=(1, 1), color="k")
            self.p_freq.addItem(self.freq_hover_label)

        # 鼠标追踪
        self.proxy = pg.SignalProxy(self.scene().sigMouseMoved, rateLimit=30, slot=self._on_mouse_move)

    def _snap_nearest(self, plot_item, x_vals, y_vals, pos):
        """找到距离鼠标最近的数据点"""
        if x_vals is None or len(x_vals) == 0:
            return pos.x(), pos.y()
        idx = np.argmin(np.abs(x_vals - pos.x()))
        return x_vals[idx], y_vals[idx]

    def _on_mouse_move(self, evt):
        pos = evt[0]
        # 时域
        if self.p_time.sceneBoundingRect().contains(pos):
            mp = self.p_time.vb.mapSceneToView(pos)
            xd = self.curve_old.xData
            yd = self.curve_old.yData
            x, y = self._snap_nearest(self.p_time, xd, yd, mp)
            self.vline.setPos(x)
            self.hline.setPos(y)
            self.hover_label.setText(f"({x:.6g}, {y:.6g})")
            self.hover_label.setPos(x, y)
        # 频域
        if self.p_freq is not None and self.p_freq.sceneBoundingRect().contains(pos):
            mp = self.p_freq.vb.mapSceneToView(pos)
            xd = self.curve_fft.xData
            yd = self.curve_fft.yData
            if xd is not None and len(xd) > 0:
                x, y = self._snap_nearest(self.p_freq, xd, yd, mp)
                self.freq_vline.setPos(x)
                self.freq_hline.setPos(y)
                self.freq_hover_label.setText(f"({x:.6g}, {y:.6g})")
                self.freq_hover_label.setPos(x, y)

    def set_data(self, x_data, y_data, deltaT=None, fft_enabled=False):
        """设置时域数据，可选更新频域"""
        self.curve_old.setData(x_data, y_data)
        self.curve_new.setData([], [])
        self.p_time.setXRange(min(x_data), max(x_data), padding=0.05)
        self.p_time.setYRange(min(y_data), max(y_data), padding=0.05)

        if fft_enabled and self.p_freq is not None and deltaT is not None:
            N = len(y_data)
            y_demean = y_data - np.mean(y_data)
            y_fft = np.fft.fft(y_demean)
            freq = np.fft.fftfreq(N, d=deltaT)
            mag = np.abs(y_fft) / N
            mask = freq >= 0
            f_pos, m_pos = freq[mask], mag[mask]
            self.curve_fft.setData(f_pos, m_pos)
            self.p_freq.setXRange(min(f_pos), max(f_pos), padding=0.05)
            self.p_freq.setYRange(min(m_pos), max(m_pos), padding=0.05)
            df = 1.0 / (N * deltaT)
            self.freq_label.setText(f"df = {df:.3g} Hz")

    def update_data(self, x_data, y_data, deltaT=None, fft_enabled=False):
        """监控刷新：旧数据蓝、新数据红，自适应坐标"""
        prev_len = len(self.curve_old.xData) if self.curve_old.xData is not None else 0
        cur_len = len(y_data)

        if cur_len > prev_len:
            self.curve_old.setData(x_data[:prev_len], y_data[:prev_len])
            self.curve_new.setData(x_data[prev_len:], y_data[prev_len:])
        else:
            self.curve_old.setData(x_data, y_data)
            self.curve_new.setData([], [])

        self.p_time.autoRange()

        if fft_enabled and self.p_freq is not None and deltaT is not None:
            N = len(y_data)
            y_demean = y_data - np.mean(y_data)
            y_fft = np.fft.fft(y_demean)
            freq = np.fft.fftfreq(N, d=deltaT)
            mag = np.abs(y_fft) / N
            mask = freq >= 0
            self.curve_fft.setData(freq[mask], mag[mask])
            self.p_freq.autoRange()
            df = 1.0 / (N * deltaT)
            self.freq_label.setText(f"df = {df:.3g} Hz")


# ================================================================
# 主窗口
# ================================================================
class FluentMonitorMain(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Fluent Out Monitor")
        self.setMinimumSize(620, 700)

        # 状态
        self.parsed_result = None
        self.x_info = None
        self.y_checkboxes = []
        self.plot_windows = []
        self.auto_deltaT = None
        self._prev_data_len = 0
        self.monitoring = False
        self.monitor_timer = None

        self._build_ui()
        self._status("就绪")

    def _build_ui(self):
        cw = QtWidgets.QWidget()
        self.setCentralWidget(cw)
        main_layout = QtWidgets.QVBoxLayout(cw)

        # 文件
        gb = QtWidgets.QGroupBox("文件设置")
        gl = QtWidgets.QHBoxLayout(gb)
        self.edit_file = QtWidgets.QLineEdit()
        self.edit_file.setPlaceholderText("选择 .out 文件...")
        btn_browse = QtWidgets.QPushButton("浏览...")
        btn_browse.clicked.connect(self._browse_file)
        btn_parse = QtWidgets.QPushButton("解析")
        btn_parse.clicked.connect(self._parse_file)
        gl.addWidget(QtWidgets.QLabel("文件:"))
        gl.addWidget(self.edit_file, 1)
        gl.addWidget(btn_browse)
        gl.addWidget(btn_parse)
        main_layout.addWidget(gb)

        # 监控
        gb = QtWidgets.QGroupBox("监控控制")
        gl = QtWidgets.QHBoxLayout(gb)
        gl.addWidget(QtWidgets.QLabel("刷新间隔(秒):"))
        self.spin_interval = QtWidgets.QDoubleSpinBox()
        self.spin_interval.setRange(0.5, 999)
        self.spin_interval.setValue(2)
        self.spin_interval.setDecimals(1)
        gl.addWidget(self.spin_interval)
        self.btn_start = QtWidgets.QPushButton("开始监控")
        self.btn_start.clicked.connect(self._start_monitor)
        gl.addWidget(self.btn_start)
        self.btn_pause = QtWidgets.QPushButton("暂停")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self._pause_monitor)
        gl.addWidget(self.btn_pause)
        gl.addStretch()
        main_layout.addWidget(gb)

        # X 轴
        gb = QtWidgets.QGroupBox("X 轴变量")
        self.layout_x = QtWidgets.QHBoxLayout(gb)
        self.label_x_placeholder = QtWidgets.QLabel("请先解析文件")
        self.layout_x.addWidget(self.label_x_placeholder)
        main_layout.addWidget(gb)
        self.group_x = QtWidgets.QButtonGroup(self)

        # Y 轴
        gb = QtWidgets.QGroupBox("Y 轴变量")
        self.layout_y = QtWidgets.QVBoxLayout(gb)

        self.scroll_y = QtWidgets.QScrollArea()
        self.scroll_y.setWidgetResizable(True)
        self.scroll_y.setMaximumHeight(160)
        self.widget_y = QtWidgets.QWidget()
        self.layout_y_inner = QtWidgets.QVBoxLayout(self.widget_y)
        self.layout_y_inner.setContentsMargins(0, 0, 0, 0)
        self.label_y_placeholder = QtWidgets.QLabel("请先解析文件")
        self.layout_y_inner.addWidget(self.label_y_placeholder)
        self.scroll_y.setWidget(self.widget_y)

        y_btns = QtWidgets.QHBoxLayout()
        btn_all = QtWidgets.QPushButton("全选")
        btn_all.clicked.connect(self._y_select_all)
        btn_clear = QtWidgets.QPushButton("清空")
        btn_clear.clicked.connect(self._y_select_none)
        y_btns.addWidget(btn_all)
        y_btns.addWidget(btn_clear)
        y_btns.addStretch()

        self.layout_y.addWidget(self.scroll_y)
        self.layout_y.addLayout(y_btns)
        main_layout.addWidget(gb)

        # 截断
        gb = QtWidgets.QGroupBox("数据截断 (可选)")
        gl = QtWidgets.QHBoxLayout(gb)
        gl.addWidget(QtWidgets.QLabel("前截断 (去掉前N个):"))
        self.spin_front = QtWidgets.QSpinBox()
        self.spin_front.setRange(0, 999999)
        gl.addWidget(self.spin_front)
        gl.addWidget(QtWidgets.QLabel("后截断 (去掉后N个):"))
        self.spin_rear = QtWidgets.QSpinBox()
        self.spin_rear.setRange(0, 999999)
        gl.addWidget(self.spin_rear)
        gl.addStretch()
        main_layout.addWidget(gb)

        # FFT
        gb = QtWidgets.QGroupBox("FFT 分析 (可选)")
        gl = QtWidgets.QHBoxLayout(gb)
        self.cb_fft = QtWidgets.QCheckBox("启用 FFT")
        self.cb_fft.toggled.connect(self._toggle_fft)
        gl.addWidget(self.cb_fft)
        gl.addWidget(QtWidgets.QLabel("deltaT (秒):"))
        self.edit_deltaT = QtWidgets.QLineEdit("0.0001")
        self.edit_deltaT.setMaximumWidth(80)
        self.edit_deltaT.setEnabled(False)
        gl.addWidget(self.edit_deltaT)
        gl.addWidget(QtWidgets.QLabel("(采样率 fs = 1/deltaT)"))
        gl.addStretch()
        main_layout.addWidget(gb)

        # 按钮
        btn_layout = QtWidgets.QHBoxLayout()
        self.btn_plot = QtWidgets.QPushButton("立即画图")
        self.btn_plot.clicked.connect(self._plot)
        btn_layout.addWidget(self.btn_plot)
        btn_layout.addStretch()
        btn_quit = QtWidgets.QPushButton("退出")
        btn_quit.clicked.connect(self.close)
        btn_layout.addWidget(btn_quit)
        main_layout.addLayout(btn_layout)

        self.status_bar = self.statusBar()

    # ---- 文件操作 ----
    def _browse_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "选择 Fluent 输出文件", "",
            "OUT 文件 (*.out);;文本文件 (*.txt);;所有文件 (*.*)"
        )
        if path:
            self.edit_file.setText(path)
            self._parse_file()

    def _parse_file(self):
        filepath = self.edit_file.text().strip()
        if not filepath:
            QtWidgets.QMessageBox.warning(self, "提示", "请先选择文件")
            return
        if not os.path.exists(filepath):
            QtWidgets.QMessageBox.critical(self, "错误", f"文件不存在:\n{filepath}")
            return

        self.parsed_result = parse_fluent_out(filepath, verbose=True)
        ts = datetime.now().strftime("%H:%M:%S")
        if not self.parsed_result["valid"]:
            self._status(f"[{ts}] 警告: 变量数与列数不匹配")
        else:
            self._status(f"[{ts}] 解析完成: {self.parsed_result['row_count']}行 x {self.parsed_result['column_count']}列")

        self._compute_auto_deltaT()
        self._build_x_options()
        self._build_y_options()

    def _compute_auto_deltaT(self):
        result = self.parsed_result
        ft = find_flow_time_col(result["variables"], result["row_count"], verbose=False)
        if ft["found"] and len(result["data_rows"]) >= 2:
            ft_vals = np.array([row[ft["col_index"]] for row in result["data_rows"]])
            diffs = np.diff(ft_vals)
            self.auto_deltaT = round(float(np.median(diffs[diffs > 0])), 8)
        else:
            self.auto_deltaT = None

    def _toggle_fft(self, checked):
        self.edit_deltaT.setEnabled(checked)
        if checked and self.auto_deltaT is not None:
            self.edit_deltaT.setText(str(self.auto_deltaT))

    # ---- X 轴 ----
    def _build_x_options(self):
        self.group_x = QtWidgets.QButtonGroup(self)
        self._clear_layout(self.layout_x)
        result = self.parsed_result
        ts = find_time_step_col(result["variables"], result["row_count"], verbose=False)
        ft = find_flow_time_col(result["variables"], result["row_count"], verbose=False)

        self._ts = ts
        self._ft = ft

        if not ts["found"] and not ft["found"]:
            self.x_info = {"found": False, "col_index": None, "var_name": "row_index", "x_type": "row_index"}
            self.layout_x.addWidget(QtWidgets.QLabel("未找到 Time Step / flow-time，将使用行序号"))
            return

        if ts["found"]:
            rb = QtWidgets.QRadioButton(f"Time Step (列{ts['col_index']})")
            self.group_x.addButton(rb, 0)
            self.layout_x.addWidget(rb)
            rb.setChecked(True)
        if ft["found"]:
            rb = QtWidgets.QRadioButton(f"flow-time (列{ft['col_index']})")
            self.group_x.addButton(rb, 1)
            self.layout_x.addWidget(rb)
            if not ts["found"]:
                rb.setChecked(True)
        self.layout_x.addStretch()

    def _resolve_x(self):
        result = self.parsed_result
        ts = self._ts
        ft = self._ft
        checked = self.group_x.checkedId() if self.group_x else -1

        if checked == 0 and ts["found"]:
            self.x_info = {"found": True, "col_index": ts["col_index"], "var_name": "Time Step", "x_type": "variable"}
            return np.array([row[ts["col_index"]] for row in result["data_rows"]])
        elif checked == 1 and ft["found"]:
            self.x_info = {"found": True, "col_index": ft["col_index"], "var_name": "flow-time", "x_type": "variable"}
            return np.array([row[ft["col_index"]] for row in result["data_rows"]])
        else:
            self.x_info = {"found": False, "col_index": None, "var_name": "row_index", "x_type": "row_index"}
            return np.arange(1, result["row_count"] + 1)

    # ---- Y 轴 ----
    def _build_y_options(self):
        self._clear_layout(self.layout_y_inner)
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

        self.y_checkboxes = []
        for col_idx, var_name in enumerate(variables):
            if col_idx in exclude:
                continue
            cb = QtWidgets.QCheckBox(f"[列{col_idx}] {var_name}")
            self.layout_y_inner.addWidget(cb)
            self.y_checkboxes.append((col_idx, var_name, cb))
        self.layout_y_inner.addStretch()

    def _y_select_all(self):
        for _, _, cb in self.y_checkboxes:
            cb.setChecked(True)

    def _y_select_none(self):
        for _, _, cb in self.y_checkboxes:
            cb.setChecked(False)

    def _get_selected_y(self):
        return [col_idx for col_idx, _, cb in self.y_checkboxes if cb.isChecked()]

    def _get_deltaT(self):
        try:
            val = float(self.edit_deltaT.text().strip())
            return val if val > 0 else None
        except ValueError:
            return None

    # ---- 画图 ----
    def _plot(self, from_monitor=False):
        if self.parsed_result is None:
            QtWidgets.QMessageBox.warning(self, "提示", "请先解析文件")
            return

        y_cols = self._get_selected_y()
        if not y_cols:
            QtWidgets.QMessageBox.warning(self, "提示", "请至少选择一个 Y 轴变量")
            return

        do_fft = self.cb_fft.isChecked()
        deltaT = None
        if do_fft:
            deltaT = self._get_deltaT()
            if deltaT is None:
                QtWidgets.QMessageBox.critical(self, "错误", "FFT 需要有效的 deltaT (正数)")
                return

        x_data_all = self._resolve_x()
        data_rows = self.parsed_result["data_rows"]
        variables = self.parsed_result["variables"]
        front = self.spin_front.value()
        rear = self.spin_rear.value()

        total = len(data_rows)
        if front + rear >= total:
            QtWidgets.QMessageBox.critical(self, "错误", f"截断过大: 前{front}+后{rear} >= 总行数{total}")
            return

        x_data = x_data_all[front: total - rear] if rear > 0 else x_data_all[front:]
        y_rows = data_rows[front: total - rear] if rear > 0 else data_rows[front:]

        # 监控更新：原地刷新
        if from_monitor and self.plot_windows:
            cur_len = len(y_rows)
            prev = self._prev_data_len
            for i, w in enumerate(self.plot_windows):
                if i >= len(y_cols):
                    break
                col = y_cols[i]
                y_data = np.array([row[col] for row in y_rows])
                w.update_data(x_data, y_data, deltaT, do_fft)
            self._prev_data_len = cur_len
            new_pts = max(0, cur_len - prev)
            ts = datetime.now().strftime("%H:%M:%S")
            fft_tag = " +FFT" if do_fft else ""
            self._status(f"[{ts}] 刷新完成: {len(y_cols)} 个变量, +{new_pts} 个新点{fft_tag}")
            print(f"[{ts}] 刷新完成, 新增 {new_pts} 个数据点{fft_tag}")
            return

        # 新建窗口
        for w in self.plot_windows:
            w.close()
        self.plot_windows.clear()
        self._prev_data_len = len(y_rows)

        MAX_COLS = 2
        start_x, start_y = 60, 60
        for i, col_idx in enumerate(y_cols):
            y_data = np.array([row[col_idx] for row in y_rows])
            var_name = variables[col_idx]

            w = VariablePlotWindow(var_name, self.x_info["var_name"], do_fft=do_fft)
            w.set_data(x_data, y_data, deltaT, do_fft)

            col = i % MAX_COLS
            row = i // MAX_COLS
            x_pos = start_x + col * 880
            y_pos = start_y + row * (740 if do_fft else 560)
            w.move(x_pos, y_pos if y_pos + 600 < 1080 else start_y)

            self.plot_windows.append(w)

        ts = datetime.now().strftime("%H:%M:%S")
        fft_tag = " +FFT" if do_fft else ""
        self._status(f"[{ts}] 已绘制 {len(y_cols)} 个变量{fft_tag}")

    # ---- 监控 ----
    def _start_monitor(self):
        if self.parsed_result is None:
            QtWidgets.QMessageBox.warning(self, "提示", "请先解析文件")
            return
        if not self._get_selected_y():
            QtWidgets.QMessageBox.warning(self, "提示", "请至少选择一个 Y 轴变量")
            return

        interval = int(self.spin_interval.value() * 1000)
        self.monitoring = True
        self.btn_start.setEnabled(False)
        self.btn_pause.setEnabled(True)

        for w in self.plot_windows:
            w.close()
        self.plot_windows.clear()
        self._prev_data_len = 0
        self._plot()

        if self.monitor_timer is None:
            self.monitor_timer = QtCore.QTimer()
            self.monitor_timer.timeout.connect(self._monitor_tick)
        self.monitor_timer.start(interval)

        ts = datetime.now().strftime("%H:%M:%S")
        self._status(f"[{ts}] 监控中... 间隔 {self.spin_interval.value()}s")

    def _monitor_tick(self):
        if not self.monitoring:
            return
        filepath = self.edit_file.text().strip()
        if os.path.exists(filepath):
            self.parsed_result = parse_fluent_out(filepath, verbose=False)
            self._compute_auto_deltaT()
            self._plot(from_monitor=True)

    def _pause_monitor(self):
        self.monitoring = False
        if self.monitor_timer:
            self.monitor_timer.stop()
        self.btn_start.setEnabled(True)
        self.btn_pause.setEnabled(False)
        ts = datetime.now().strftime("%H:%M:%S")
        self._status(f"[{ts}] 已暂停")

    def closeEvent(self, event):
        self._pause_monitor()
        for w in self.plot_windows:
            w.close()
        event.accept()

    # ---- 工具 ----
    def _status(self, msg):
        self.status_bar.showMessage(msg)

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                FluentMonitorMain._clear_layout(item.layout())


# ================================================================
# 入口
# ================================================================
if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    window = FluentMonitorMain()
    window.show()
    sys.exit(app.exec_())
