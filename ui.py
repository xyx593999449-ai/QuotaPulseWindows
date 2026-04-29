from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, Dict, List, Optional

from quota_client import (
    AppConfig,
    ConfigStore,
    HistoryPoint,
    MetricSegment,
    ModelDetail,
    QuotaMetric,
    QuotaService,
    Snapshot,
    format_compact_value,
)


BG = "#0C111B"
PANEL = "#121A27"
CARD = "#162131"
CARD_ALT = "#1B2840"
TEXT = "#EFF5FF"
SUBTEXT = "#91A1BC"
MUTED = "#5C6B86"
GRID = "#26354E"
ACCENT = "#3DD2FF"
GOLD = "#F7B955"
RED = "#FF6A70"
GREEN = "#4BDD9D"
ORANGE = "#FFB35C"


def quota_color(percentage: float) -> str:
    if percentage < 0.2:
        return RED
    if percentage < 0.5:
        return ORANGE
    return GREEN


def segment_color(style: str, percentage: float) -> str:
    if style == "remaining":
        return quota_color(percentage)
    if style == "accent":
        return ACCENT
    if style == "info":
        return "#87C7FF"
    if style == "warning":
        return GOLD
    return "#51627D"


class RingMeter(tk.Canvas):
    def __init__(self, master: tk.Widget, size: int = 132, **kwargs: object) -> None:
        super().__init__(
            master,
            width=size,
            height=size,
            bg=CARD,
            highlightthickness=0,
            bd=0,
            **kwargs,
        )
        self.size = size

    def render(self, metric: QuotaMetric) -> None:
        self.delete("all")
        padding = 14
        width = 12
        percentage = max(0.0, min(1.0, metric.percentage))
        self.create_oval(
            padding,
            padding,
            self.size - padding,
            self.size - padding,
            outline="#273449",
            width=width,
        )

        segments = metric.segments
        if segments:
            cursor = 0.0
            for segment in segments:
                fraction = max(0.0, min(1.0, segment.fraction))
                if fraction <= 0:
                    continue
                extent = -360 * fraction
                self.create_arc(
                    padding,
                    padding,
                    self.size - padding,
                    self.size - padding,
                    start=90 - (cursor * 360),
                    extent=extent,
                    style="arc",
                    outline=segment_color(segment.style, percentage),
                    width=width,
                    capstyle=tk.ROUND,
                )
                cursor += fraction
        else:
            self.create_arc(
                padding,
                padding,
                self.size - padding,
                self.size - padding,
                start=90,
                extent=-360 * percentage,
                style="arc",
                outline=quota_color(percentage),
                width=width,
                capstyle=tk.ROUND,
            )

        self.create_text(
            self.size / 2,
            self.size / 2 - 7,
            text=f"{int(round(percentage * 100))}%",
            fill=quota_color(percentage),
            font=("Bahnschrift", 22, "bold"),
        )
        self.create_text(
            self.size / 2,
            self.size / 2 + 18,
            text="剩余",
            fill=SUBTEXT,
            font=("Times New Roman", 10, "normal"),
        )


class MiniChart(tk.Canvas):
    def __init__(self, master: tk.Widget, width: int = 460, height: int = 170, **kwargs: object) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=CARD_ALT,
            highlightthickness=0,
            bd=0,
            **kwargs,
        )
        self.chart_width = width
        self.chart_height = height

    def render(self, points: List[HistoryPoint], tint: str) -> None:
        self.delete("all")
        if not points:
            self.create_text(
                self.chart_width / 2,
                self.chart_height / 2,
                text="正在收集数据以构建趋势图...",
                fill=SUBTEXT,
                font=("Times New Roman", 11, "normal"),
            )
            return

        left = 16
        right = self.chart_width - 16
        top = 18
        bottom = self.chart_height - 28

        values = [point.value for point in points]
        min_value = min(values)
        max_value = max(values)
        if max_value - min_value < 1e-6:
            max_value = min_value + 1.0

        for line_index in range(4):
            y = top + (bottom - top) * (line_index / 3.0)
            self.create_line(left, y, right, y, fill=GRID, width=1)

        for index, point in enumerate(points):
            if len(points) == 1:
                x = (left + right) / 2
            else:
                x = left + ((right - left) * index / (len(points) - 1))
            y = bottom - ((point.value - min_value) / (max_value - min_value)) * (bottom - top)
            point._canvas_x = x  # type: ignore[attr-defined]
            point._canvas_y = y  # type: ignore[attr-defined]

        coords: List[float] = []
        for point in points:
            coords.extend([point._canvas_x, point._canvas_y])  # type: ignore[attr-defined]
        polygon = [left, bottom, *coords, right, bottom]
        self.create_polygon(polygon, fill="#163D5A", outline="", smooth=True)
        self.create_line(*coords, fill=tint, width=3, smooth=True)

        last = points[-1]
        self.create_oval(
            last._canvas_x - 4,  # type: ignore[attr-defined]
            last._canvas_y - 4,  # type: ignore[attr-defined]
            last._canvas_x + 4,  # type: ignore[attr-defined]
            last._canvas_y + 4,  # type: ignore[attr-defined]
            fill=tint,
            outline="",
        )

        self.create_text(
            left,
            self.chart_height - 12,
            anchor="w",
            text=points[0].time.strftime("%m-%d %H:%M"),
            fill=SUBTEXT,
            font=("Times New Roman", 9, "normal"),
        )
        self.create_text(
            right,
            self.chart_height - 12,
            anchor="e",
            text=points[-1].time.strftime("%m-%d %H:%M"),
            fill=SUBTEXT,
            font=("Times New Roman", 9, "normal"),
        )
        self.create_text(
            right,
            top - 6,
            anchor="e",
            text=format_compact_value(max_value),
            fill=SUBTEXT,
            font=("Bahnschrift", 9, "bold"),
        )


class SourceCard(tk.Frame):
    def __init__(
        self,
        master: tk.Widget,
        name: str,
        category_getter: Callable[[], str],
        category_setter: Callable[[str], None],
    ) -> None:
        super().__init__(master, bg=CARD, bd=0, highlightthickness=0)
        self.name = name
        self.category_getter = category_getter
        self.category_setter = category_setter

        self.header = tk.Frame(self, bg=CARD)
        self.header.pack(fill="x", padx=20, pady=(18, 10))

        self.title_label = tk.Label(
            self.header,
            text=name,
            bg=CARD,
            fg=TEXT,
            font=("Georgia", 20, "bold"),
        )
        self.title_label.pack(side="left")

        self.tag_label = tk.Label(
            self.header,
            text="API",
            bg="#20324A",
            fg="#C5D8F8",
            padx=10,
            pady=4,
            font=("Bahnschrift", 9, "bold"),
        )
        self.tag_label.pack(side="left", padx=(12, 0))

        self.refresh_label = tk.Label(
            self.header,
            text="--:--",
            bg=CARD,
            fg=SUBTEXT,
            font=("Times New Roman", 11, "italic"),
        )
        self.refresh_label.pack(side="right")

        self.status_label = tk.Label(
            self,
            text="等待刷新",
            bg=CARD,
            fg=SUBTEXT,
            font=("Times New Roman", 11, "normal"),
        )
        self.status_label.pack(fill="x", padx=20)

        self.rings_frame = tk.Frame(self, bg=CARD)
        self.rings_frame.pack(fill="x", padx=16, pady=(12, 12))

        self.chart_header = tk.Frame(self, bg=CARD)
        self.chart_header.pack(fill="x", padx=20, pady=(0, 8))

        self.chart_title = tk.Label(
            self.chart_header,
            text="近 24 小时趋势",
            bg=CARD,
            fg=TEXT,
            font=("Georgia", 14, "bold"),
        )
        self.chart_title.pack(side="left")

        self.category_box = ttk.Combobox(self.chart_header, width=18, state="readonly")
        self.category_box.pack(side="right")
        self.category_box.bind("<<ComboboxSelected>>", self._on_category_changed)

        self.chart = MiniChart(self)
        self.chart.pack(fill="x", padx=20, pady=(0, 20))

    def render(self, snapshot: Snapshot) -> None:
        self.title_label.config(text=snapshot.display_name)
        tag_text = snapshot.headline_tag or snapshot.source_kind_label
        self.tag_label.config(text=tag_text)
        self.refresh_label.config(text=f"刷新窗口 {snapshot.refresh_text}")

        if snapshot.error_message:
            self.status_label.config(text=snapshot.error_message, fg="#FFB4B9")
        else:
            self.status_label.config(text="数据同步成功", fg=SUBTEXT)

        for child in self.rings_frame.winfo_children():
            child.destroy()

        metrics = snapshot.ring_metrics or [snapshot.primary_metric]
        if snapshot.secondary_metric and len(metrics) == 1:
            metrics = [snapshot.primary_metric, snapshot.secondary_metric]

        for metric in metrics:
            outer = tk.Frame(self.rings_frame, bg=CARD)
            outer.pack(side="left", padx=8, pady=4)

            ring = RingMeter(outer)
            ring.pack()
            ring.render(metric)

            title = tk.Label(
                outer,
                text=metric.title,
                bg=CARD,
                fg=TEXT,
                font=("Georgia", 12, "bold"),
            )
            title.pack(pady=(10, 2))

            detail = tk.Label(
                outer,
                text=metric.detail_text,
                bg=CARD,
                fg=SUBTEXT,
                font=("Bahnschrift", 11, "bold"),
            )
            detail.pack()

            if metric.extra_info:
                extra = tk.Label(
                    outer,
                    text=metric.extra_info,
                    bg=CARD,
                    fg=MUTED,
                    font=("Times New Roman", 10, "italic"),
                )
                extra.pack(pady=(4, 0))

        categories = snapshot.available_categories or []
        if categories:
            self.category_box["values"] = categories
            current = self.category_getter()
            if current not in categories:
                current = categories[0]
                self.category_setter(current)
            self.category_box.set(current)
            selected = current
        else:
            self.category_box["values"] = ()
            self.category_box.set("")
            selected = ""

        chart_points = snapshot.history_series.get(selected) if selected else None
        if chart_points is None and snapshot.history_series:
            chart_points = next(iter(snapshot.history_series.values()))
        self.chart.render(chart_points or [], tint=quota_color(snapshot.summary_percentage))

    def _on_category_changed(self, _event: object) -> None:
        value = self.category_box.get().strip()
        if value:
            self.category_setter(value)


class QuotaPulseWindowsApp:
    def __init__(self, root: tk.Tk, config_store: ConfigStore, service: QuotaService) -> None:
        self.root = root
        self.config_store = config_store
        self.service = service
        self.config = self.config_store.load()
        self.snapshots: Dict[str, Snapshot] = {}
        self.selected_categories = {"MiniMax": "5h Summary", "Zhipu": "Total Tokens"}
        self.refresh_job: Optional[str] = None
        self.is_refreshing = False

        self.root.title("QuotaPulse for Windows")
        self.root.geometry("1320x860")
        self.root.minsize(1180, 760)
        self.root.configure(bg=BG)

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "TCombobox",
            fieldbackground="#0F1725",
            background="#0F1725",
            foreground=TEXT,
            bordercolor=GRID,
            arrowcolor=TEXT,
            lightcolor="#0F1725",
            darkcolor="#0F1725",
        )

        self._build_layout()
        self._load_config_into_form()
        self.schedule_refresh()
        self.refresh_now()

    def _build_layout(self) -> None:
        shell = tk.Frame(self.root, bg=BG)
        shell.pack(fill="both", expand=True, padx=18, pady=18)

        sidebar = tk.Frame(shell, bg=PANEL, width=320)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        content = tk.Frame(shell, bg=BG)
        content.pack(side="left", fill="both", expand=True, padx=(18, 0))

        hero = tk.Frame(sidebar, bg=PANEL)
        hero.pack(fill="x", padx=22, pady=(24, 10))
        tk.Label(hero, text="QuotaPulse", bg=PANEL, fg=TEXT, font=("Georgia", 26, "bold")).pack(anchor="w")
        tk.Label(
            hero,
            text="Windows 版 MVP\n只支持 MiniMax + 智谱 API 能力",
            bg=PANEL,
            fg=SUBTEXT,
            justify="left",
            font=("Times New Roman", 12, "italic"),
        ).pack(anchor="w", pady=(8, 0))

        self.status_badge = tk.Label(
            sidebar,
            text="等待首轮刷新",
            bg="#1C2940",
            fg="#D9EAFF",
            padx=12,
            pady=8,
            font=("Bahnschrift", 10, "bold"),
        )
        self.status_badge.pack(anchor="w", padx=22, pady=(6, 18))

        form = tk.Frame(sidebar, bg=PANEL)
        form.pack(fill="x", padx=22)

        self.refresh_interval_var = tk.StringVar()
        self.default_source_var = tk.StringVar()
        self.minimax_api_var = tk.StringVar()
        self.minimax_model_var = tk.StringVar()
        self.zhipu_api_var = tk.StringVar()

        self._add_label(form, "刷新间隔")
        self.refresh_box = ttk.Combobox(form, state="readonly", textvariable=self.refresh_interval_var)
        self.refresh_box["values"] = ("60", "300", "600", "900")
        self.refresh_box.pack(fill="x", pady=(0, 14))

        self._add_label(form, "默认焦点来源")
        self.default_source_box = ttk.Combobox(form, state="readonly", textvariable=self.default_source_var)
        self.default_source_box["values"] = ("MiniMax", "Zhipu")
        self.default_source_box.pack(fill="x", pady=(0, 14))

        self._add_label(form, "MiniMax API Key")
        self.minimax_entry = tk.Entry(
            form,
            textvariable=self.minimax_api_var,
            show="*",
            bg="#0F1725",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=GRID,
            highlightcolor=ACCENT,
        )
        self.minimax_entry.pack(fill="x", ipady=8, pady=(0, 14))

        self._add_label(form, "MiniMax 默认模型")
        self.minimax_model_box = ttk.Combobox(form, textvariable=self.minimax_model_var, state="readonly")
        self.minimax_model_box["values"] = ("MiniMax-M*", "minimax-m2.7")
        self.minimax_model_box.pack(fill="x", pady=(0, 14))

        self._add_label(form, "智谱 API Key")
        self.zhipu_entry = tk.Entry(
            form,
            textvariable=self.zhipu_api_var,
            show="*",
            bg="#0F1725",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=GRID,
            highlightcolor=ACCENT,
        )
        self.zhipu_entry.pack(fill="x", ipady=8, pady=(0, 18))

        actions = tk.Frame(sidebar, bg=PANEL)
        actions.pack(fill="x", padx=22, pady=(8, 0))

        self.save_button = tk.Button(
            actions,
            text="保存配置",
            command=self.save_settings,
            bg=ACCENT,
            fg="#08111F",
            relief="flat",
            font=("Bahnschrift", 11, "bold"),
            padx=14,
            pady=10,
            activebackground="#58DBFF",
            activeforeground="#08111F",
        )
        self.save_button.pack(fill="x")

        self.refresh_button = tk.Button(
            actions,
            text="立即刷新",
            command=self.refresh_now,
            bg="#24354F",
            fg=TEXT,
            relief="flat",
            font=("Bahnschrift", 11, "bold"),
            padx=14,
            pady=10,
            activebackground="#2F4667",
            activeforeground=TEXT,
        )
        self.refresh_button.pack(fill="x", pady=(10, 0))

        footer = tk.Label(
            sidebar,
            text="设计方向：深色编辑部仪表盘\n保留现有双圆环 / 趋势图阅读方式",
            bg=PANEL,
            fg=MUTED,
            justify="left",
            font=("Times New Roman", 11, "italic"),
        )
        footer.pack(anchor="w", padx=22, pady=(24, 0))

        headline = tk.Frame(content, bg=BG)
        headline.pack(fill="x", pady=(6, 14))
        tk.Label(
            headline,
            text="Windows Dashboard",
            bg=BG,
            fg=TEXT,
            font=("Georgia", 28, "bold"),
        ).pack(side="left")
        self.last_refresh_label = tk.Label(
            headline,
            text="最近同步 --:--",
            bg=BG,
            fg=SUBTEXT,
            font=("Times New Roman", 12, "italic"),
        )
        self.last_refresh_label.pack(side="right")

        self.cards_container = tk.Frame(content, bg=BG)
        self.cards_container.pack(fill="both", expand=True)

        self.cards: Dict[str, SourceCard] = {
            "MiniMax": SourceCard(
                self.cards_container,
                "MiniMax",
                lambda: self.selected_categories["MiniMax"],
                lambda value: self._set_category("MiniMax", value),
            ),
            "Zhipu": SourceCard(
                self.cards_container,
                "智谱 AI",
                lambda: self.selected_categories["Zhipu"],
                lambda value: self._set_category("Zhipu", value),
            ),
        }

        self.cards["MiniMax"].pack(fill="x", pady=(0, 14))
        self.cards["Zhipu"].pack(fill="x")

    def _add_label(self, parent: tk.Widget, text: str) -> None:
        tk.Label(
            parent,
            text=text,
            bg=PANEL,
            fg=SUBTEXT,
            anchor="w",
            font=("Bahnschrift", 10, "bold"),
        ).pack(fill="x", pady=(0, 6))

    def _load_config_into_form(self) -> None:
        self.refresh_interval_var.set(str(self.config.refresh_interval_seconds))
        self.default_source_var.set(self.config.default_source)
        self.minimax_api_var.set(self.config.minimax_api_key)
        self.minimax_model_var.set(self.config.minimax_selected_model)
        self.zhipu_api_var.set(self.config.zhipu_api_key)

    def save_settings(self) -> None:
        self.config.refresh_interval_seconds = int(self.refresh_interval_var.get() or "300")
        self.config.default_source = self.default_source_var.get() or "MiniMax"
        self.config.minimax_api_key = self.minimax_api_var.get().strip()
        self.config.minimax_selected_model = self.minimax_model_var.get().strip() or "MiniMax-M*"
        self.config.zhipu_api_key = self.zhipu_api_var.get().strip()
        self.config_store.save(self.config)
        self.schedule_refresh()
        self.status_badge.config(text="配置已保存", bg="#204231", fg="#D7F8E8")
        self.refresh_now()

    def refresh_now(self) -> None:
        if self.is_refreshing:
            return
        self.is_refreshing = True
        self.status_badge.config(text="正在拉取最新额度...", bg="#203B58", fg="#D9EAFF")
        self.refresh_button.config(state="disabled")

        self.config.refresh_interval_seconds = int(self.refresh_interval_var.get() or "300")
        self.config.default_source = self.default_source_var.get() or "MiniMax"
        self.config.minimax_api_key = self.minimax_api_var.get().strip()
        self.config.minimax_selected_model = self.minimax_model_var.get().strip() or "MiniMax-M*"
        self.config.zhipu_api_key = self.zhipu_api_var.get().strip()

        def worker() -> None:
            try:
                snapshots = self.service.refresh_all(self.config)
                self.root.after(0, lambda: self._on_refresh_complete(snapshots))
            except Exception as exc:
                self.root.after(0, lambda: self._on_refresh_failed(str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_refresh_complete(self, snapshots: Dict[str, Snapshot]) -> None:
        self.is_refreshing = False
        self.refresh_button.config(state="normal")
        self.snapshots = snapshots

        minimax = snapshots.get("MiniMax")
        if minimax and minimax.model_details:
            models = [detail.name for detail in minimax.model_details]
            self.minimax_model_box["values"] = models
            recommended = next((item.name for item in minimax.model_details if item.is_recommended), None)
            if recommended:
                self.minimax_model_var.set(recommended)

        ordered = [self.config.default_source, "Zhipu" if self.config.default_source == "MiniMax" else "MiniMax"]
        for name in ordered:
            card = self.cards[name]
            snapshot = snapshots.get(name)
            if snapshot:
                card.render(snapshot)
            card.pack_forget()
            card.pack(fill="x", pady=(0, 14) if name != ordered[-1] else 0)

        any_error = any(snapshot.error_message for snapshot in snapshots.values())
        if any_error:
            self.status_badge.config(text="部分来源刷新失败", bg="#4A2A32", fg="#FFD3D8")
        else:
            self.status_badge.config(text="双来源刷新完成", bg="#204231", fg="#D7F8E8")

        latest = max(
            (snapshot.updated_at for snapshot in snapshots.values() if snapshot.updated_at),
            default=None,
        )
        if latest:
            self.last_refresh_label.config(text=f"最近同步 {latest.strftime('%m-%d %H:%M:%S')}")
        else:
            self.last_refresh_label.config(text="最近同步 --:--")

        self.config_store.save(self.config)
        self.schedule_refresh()

    def _on_refresh_failed(self, message: str) -> None:
        self.is_refreshing = False
        self.refresh_button.config(state="normal")
        self.status_badge.config(text="刷新失败", bg="#4A2A32", fg="#FFD3D8")
        messagebox.showerror("刷新失败", message)
        self.schedule_refresh()

    def schedule_refresh(self) -> None:
        if self.refresh_job:
            self.root.after_cancel(self.refresh_job)
            self.refresh_job = None
        delay = max(30, int(self.config.refresh_interval_seconds)) * 1000
        self.refresh_job = self.root.after(delay, self.refresh_now)

    def _set_category(self, source: str, value: str) -> None:
        self.selected_categories[source] = value
        snapshot = self.snapshots.get(source)
        if snapshot:
            self.cards[source].render(snapshot)

