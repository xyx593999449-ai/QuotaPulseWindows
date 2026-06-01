from __future__ import annotations

import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional


SHANGHAI_TZ = datetime.now().astimezone().tzinfo


@dataclass
class MetricSegment:
    label: str
    fraction: float
    style: str


@dataclass
class QuotaMetric:
    title: str
    percentage: float
    detail_text: str
    extra_info: Optional[str] = None
    segments: List[MetricSegment] = field(default_factory=list)
    hover_detail: Optional[str] = None


@dataclass
class ModelDetail:
    name: str
    percentage: float = 0.0
    reset_text: Optional[str] = None
    is_recommended: bool = False


@dataclass
class HistoryPoint:
    time: datetime
    value: float

    def to_dict(self) -> Dict[str, Any]:
        return {"time": self.time.isoformat(), "value": self.value}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "HistoryPoint":
        return cls(time=datetime.fromisoformat(data["time"]), value=float(data["value"]))


@dataclass
class Snapshot:
    source_id: str
    display_name: str
    primary_metric: QuotaMetric
    secondary_metric: Optional[QuotaMetric]
    summary_percentage: float
    refresh_text: str
    source_kind_label: str
    headline_tag: Optional[str] = None
    ring_metrics: List[QuotaMetric] = field(default_factory=list)
    model_details: List[ModelDetail] = field(default_factory=list)
    history_series: Dict[str, List[HistoryPoint]] = field(default_factory=dict)
    available_categories: List[str] = field(default_factory=list)
    error_message: Optional[str] = None
    status: str = "ready"
    updated_at: Optional[datetime] = None


@dataclass
class AppConfig:
    refresh_interval_seconds: int = 300
    default_source: str = "MiniMax"
    minimax_api_key: str = ""
    minimax_selected_model: str = "MiniMax-M*"
    zhipu_api_key: str = ""
    minimax_history: List[Dict[str, Any]] = field(default_factory=list)

    def minimax_history_points(self) -> List[HistoryPoint]:
        points: List[HistoryPoint] = []
        for item in self.minimax_history:
            try:
                points.append(HistoryPoint.from_dict(item))
            except Exception:
                continue
        return points


class ConfigStore:
    def __init__(self) -> None:
        self.config_dir = self._resolve_config_dir()
        self.config_path = self.config_dir / "config.json"

    def load(self) -> AppConfig:
        if not self.config_path.exists():
            return AppConfig()
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            config = AppConfig()
            for field_name in config.__dataclass_fields__:
                if field_name in data:
                    setattr(config, field_name, data[field_name])
            return config
        except Exception:
            return AppConfig()

    def save(self, config: AppConfig) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(asdict(config), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _resolve_config_dir(self) -> Path:
        override = os.environ.get("QUOTAPULSE_CONFIG_DIR")
        if override:
            return Path(override).expanduser()
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "QuotaPulseWindows"
        return Path.home() / ".quota_pulse_windows"


class MiniMaxClient:
    endpoint = "https://www.minimaxi.com/v1/api/openplatform/coding_plan/remains"
    credit_endpoint = "https://www.minimaxi.com/backend/account/token_plan_credit"

    def fetch(self, api_key: str, selected_model: str, history: List[HistoryPoint]) -> Snapshot:
        trimmed = api_key.strip()
        if not trimmed:
            return unavailable_snapshot("MiniMax", "MiniMax", "API Key 未设置")

        request = urllib.request.Request(self.endpoint)
        request.add_header("Authorization", f"Bearer {trimmed}")
        request.add_header("Content-Type", "application/json")
        payload = self._request_json(request)

        base_resp = payload.get("base_resp") or {}
        if base_resp.get("status_code") not in (None, 0):
            raise RuntimeError(f"API 报错: {base_resp.get('status_msg') or '未知错误'}")

        remains = payload.get("model_remains") or []
        if not remains:
            raise RuntimeError("未获取到模型配额数据")

        available_models = [item.get("model_name") for item in remains if item.get("model_name")]
        if selected_model not in available_models:
            selected_model = available_models[0]

        target = next((item for item in remains if item.get("model_name") == selected_model), None)
        if not target:
            raise RuntimeError("未找到选中模型数据")

        primary_metric = self._parse_window_quota(
            title="5h 剩余",
            total=target.get("current_interval_total_count"),
            remaining=target.get("current_interval_usage_count"),
            remaining_percent=target.get("current_interval_remaining_percent"),
            reset_time_ms=target.get("end_time"),
        )
        secondary_metric = self._parse_window_quota(
            title="本周剩余",
            total=target.get("current_weekly_total_count"),
            remaining=target.get("current_weekly_usage_count"),
            remaining_percent=target.get("current_weekly_remaining_percent"),
            reset_time_ms=target.get("weekly_end_time"),
        )
        interval_pct = primary_metric.percentage
        refresh_text = format_epoch_milliseconds(target.get("end_time"))

        model_details = [
            ModelDetail(
                name=name,
                percentage=self._parse_window_quota(
                    title=name,
                    total=item.get("current_interval_total_count"),
                    remaining=item.get("current_interval_usage_count"),
                    remaining_percent=item.get("current_interval_remaining_percent"),
                    reset_time_ms=item.get("end_time"),
                ).percentage,
                reset_text=format_epoch_milliseconds(item.get("end_time")),
                is_recommended=(name == selected_model),
            )
            for item in remains
            if (name := item.get("model_name"))
        ]

        new_history = list(history)
        new_history.append(HistoryPoint(time=datetime.now(), value=interval_pct))
        if len(new_history) > 96:
            new_history = new_history[-96:]

        chart_series = {"5h Summary": new_history}
        ring_metrics = [primary_metric, secondary_metric]
        credit_balance = self._fetch_credit_balance(trimmed)
        if credit_balance is not None:
            ring_metrics.append(
                QuotaMetric(
                    title="积分余额",
                    percentage=1.0 if credit_balance > 0 else 0.0,
                    detail_text=f"{format_compact_value(credit_balance)} 积分",
                )
            )

        return Snapshot(
            source_id="MiniMax",
            display_name="MiniMax",
            primary_metric=primary_metric,
            secondary_metric=secondary_metric,
            summary_percentage=interval_pct,
            refresh_text=refresh_text,
            source_kind_label="API",
            ring_metrics=ring_metrics,
            model_details=model_details,
            history_series=chart_series,
            available_categories=["5h Summary"],
            updated_at=datetime.now(),
        )

    def _parse_window_quota(
        self,
        title: str,
        total: Any,
        remaining: Any,
        remaining_percent: Any,
        reset_time_ms: Any,
    ) -> QuotaMetric:
        reset_text = format_epoch_milliseconds(reset_time_ms)
        extra_info = f"{reset_text} 刷新" if reset_text != "--:--" else None
        total_count = safe_float(total)

        if total_count > 0:
            remaining_count = max(0.0, min(safe_float(remaining), total_count))
            percentage = clamp01(remaining_count / total_count)
            return QuotaMetric(
                title=title,
                percentage=percentage,
                detail_text=f"{int(remaining_count)} / {int(total_count)}",
                extra_info=extra_info,
            )

        if remaining_percent is not None:
            percentage_value = safe_float(remaining_percent)
            percentage = clamp01(percentage_value / 100)
            return QuotaMetric(
                title=title,
                percentage=percentage,
                detail_text=f"剩余 {int(round(percentage_value))}%",
                extra_info=extra_info,
            )

        return QuotaMetric(title=title, percentage=0.0, detail_text="--", extra_info=extra_info)

    def _fetch_credit_balance(self, api_key: str) -> Optional[float]:
        request = urllib.request.Request(self.credit_endpoint)
        request.add_header("Authorization", f"Bearer {api_key}")
        request.add_header("Content-Type", "application/json")
        try:
            payload = self._request_json(request)
        except Exception:
            return None

        base_resp = payload.get("base_resp") or {}
        if base_resp.get("status_code") not in (None, 0):
            return None

        breakdown = payload.get("balance_breakdown") or {}
        if breakdown.get("total_balance") is not None:
            return safe_float(breakdown.get("total_balance"))
        if payload.get("remaining_credits") is not None:
            return safe_float(payload.get("remaining_credits"))
        return None

    def _request_json(self, request: urllib.request.Request) -> Dict[str, Any]:
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            raise RuntimeError(detail or f"HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"网络请求失败: {exc.reason}") from exc
        return json.loads(data)


class ZhipuClient:
    quota_endpoint = "https://open.bigmodel.cn/api/monitor/usage/quota/limit"
    history_endpoint = "https://open.bigmodel.cn/api/monitor/usage/model-usage"

    def fetch(self, api_key: str) -> Snapshot:
        trimmed = api_key.strip()
        if not trimmed:
            return unavailable_snapshot("Zhipu", "智谱 AI", "API Key 未设置")

        auth_key = trimmed if trimmed.lower().startswith("bearer ") else f"Bearer {trimmed}"
        quota = self._fetch_quota(auth_key)
        history_result = self._fetch_history(auth_key)

        history_series = history_result["series"]
        refresh_text = self._resolve_refresh_text(quota, history_result)
        token_windows = self._build_token_windows(quota.get("limits") or [])
        mcp_metric = self._build_mcp_metric(quota.get("limits") or [])

        ring_metrics = [
            QuotaMetric(
                title=item["title"],
                percentage=item["percentage_remaining"],
                detail_text=item["detail_text"],
                extra_info=item.get("extra_info"),
            )
            for item in token_windows
        ]
        if mcp_metric:
            ring_metrics.append(mcp_metric)

        primary_metric = ring_metrics[0] if ring_metrics else QuotaMetric("Token 剩余", 0, "--")
        secondary_metric = ring_metrics[1] if len(ring_metrics) > 1 else None
        summary_percentage = token_windows[0]["percentage_remaining"] if token_windows else (
            mcp_metric.percentage if mcp_metric else 0
        )

        categories = sorted(history_series.keys())
        if "Total Tokens" in categories:
            categories.remove("Total Tokens")
            categories.insert(0, "Total Tokens")

        return Snapshot(
            source_id="Zhipu",
            display_name="智谱 AI",
            primary_metric=primary_metric,
            secondary_metric=secondary_metric,
            summary_percentage=summary_percentage,
            refresh_text=refresh_text,
            source_kind_label="API",
            headline_tag=(quota.get("level") or "").upper() or None,
            ring_metrics=ring_metrics,
            history_series=history_series,
            available_categories=categories,
            updated_at=datetime.now(),
        )

    def _fetch_quota(self, auth_key: str) -> Dict[str, Any]:
        request = urllib.request.Request(self.quota_endpoint)
        request.add_header("Authorization", auth_key)
        request.add_header("Content-Type", "application/json")
        request.add_header("Accept-Language", "en-US,en")
        payload = self._request_json(request)
        if payload.get("error"):
            raise RuntimeError(payload["error"].get("message") or "未知错误")
        return payload.get("data") or payload

    def _fetch_history(self, auth_key: str) -> Dict[str, Any]:
        now = datetime.now()
        start = (now - timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
        end = now.replace(minute=59, second=59, microsecond=0)
        query = urllib.parse.urlencode(
            {
                "startTime": start.strftime("%Y-%m-%d %H:%M:%S"),
                "endTime": end.strftime("%Y-%m-%d %H:%M:%S"),
            }
        )
        request = urllib.request.Request(f"{self.history_endpoint}?{query}")
        request.add_header("Authorization", auth_key)

        try:
            payload = self._request_json(request)
        except RuntimeError:
            return {"series": {}, "last_update_time": None, "total_tokens_usage": 0}

        data = payload.get("data") or payload
        times = data.get("x_time") or []
        if not times:
            return {"series": {}, "last_update_time": None, "total_tokens_usage": 0}

        dates: List[datetime] = []
        for raw in times:
            try:
                dates.append(datetime.strptime(raw, "%Y-%m-%d %H:%M"))
            except ValueError:
                continue

        series: Dict[str, List[HistoryPoint]] = {}
        tokens_usage = data.get("tokensUsage") or []
        if len(tokens_usage) == len(dates):
            series["Total Tokens"] = [
                HistoryPoint(time=date, value=float(value))
                for date, value in zip(dates, tokens_usage)
            ]

        call_counts = data.get("modelCallCount") or []
        if len(call_counts) == len(dates):
            series["API Calls"] = [
                HistoryPoint(time=date, value=float(value))
                for date, value in zip(dates, call_counts)
            ]

        for item in data.get("modelDataList") or []:
            name = item.get("modelName")
            values = item.get("tokensUsage") or []
            if name and len(values) == len(dates):
                series[name] = [
                    HistoryPoint(time=date, value=float(value))
                    for date, value in zip(dates, values)
                ]

        total_usage = (data.get("totalUsage") or {}).get("totalTokensUsage") or 0
        return {
            "series": series,
            "last_update_time": times[-1],
            "total_tokens_usage": total_usage,
        }

    def _build_token_windows(self, limits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        token_limits = [item for item in limits if item.get("type") == "TOKENS_LIMIT"]
        if not token_limits:
            return []

        result: List[Dict[str, Any]] = []
        for index, item in enumerate(token_limits):
            percentage_used = normalize_percentage(item.get("percentage"))
            title = self._resolve_token_window_title(item, len(token_limits), index)
            extra_info = None
            if item.get("nextResetTime"):
                extra_info = f"{format_epoch_milliseconds(item.get('nextResetTime'))} 重置"
            result.append(
                {
                    "title": title,
                    "percentage_remaining": clamp01(1.0 - percentage_used),
                    "detail_text": f"已用 {int(round(percentage_used * 100))}%",
                    "extra_info": extra_info,
                    "sort_priority": self._token_window_priority(item, len(token_limits), index),
                }
            )

        return sorted(result, key=lambda item: (item["sort_priority"], item["title"]))

    def _build_mcp_metric(self, limits: List[Dict[str, Any]]) -> Optional[QuotaMetric]:
        time_limit = next((item for item in limits if item.get("type") == "TIME_LIMIT"), None)
        if not time_limit:
            return None

        total = max(
            float(time_limit.get("usage") or 0),
            float(time_limit.get("currentValue") or 0) + float(time_limit.get("remaining") or 0),
        )
        used = float(time_limit.get("currentValue") or 0)
        remaining = float(time_limit.get("remaining") or max(0.0, total - used))
        percentage_used = normalize_percentage(time_limit.get("percentage"))

        segments: List[MetricSegment] = []
        if total > 0:
            segments.append(MetricSegment(label="剩余", fraction=remaining / total, style="remaining"))
            detail_segments: List[MetricSegment] = []
            for detail in time_limit.get("usageDetails") or []:
                usage = float(detail.get("usage") or 0)
                if usage <= 0:
                    continue
                detail_segments.append(
                    MetricSegment(
                        label=detail.get("modelCode") or "other",
                        fraction=usage / total,
                        style=self._style_for_mcp_tool(detail.get("modelCode")),
                    )
                )
            segments.extend(detail_segments)
            detail_total = sum(item.fraction for item in detail_segments)
            other_used_fraction = max(0.0, min(1.0, (used / total) - detail_total))
            if other_used_fraction > 0.0001:
                segments.append(MetricSegment(label="other", fraction=other_used_fraction, style="muted"))

        detail_text = (
            f"{format_compact_value(used)} / {format_compact_value(remaining)}"
            if total > 0
            else f"已用 {int(round(percentage_used * 100))}%"
        )
        extra_info = None
        if time_limit.get("nextResetTime"):
            extra_info = f"{format_epoch_milliseconds(time_limit.get('nextResetTime'))} 重置"

        return QuotaMetric(
            title="MCP 月度",
            percentage=clamp01(1.0 - percentage_used),
            detail_text=detail_text,
            extra_info=extra_info,
            segments=segments,
            hover_detail=self._build_mcp_hover_detail(time_limit.get("usageDetails") or []),
        )

    def _build_mcp_hover_detail(self, details: List[Dict[str, Any]]) -> Optional[str]:
        items: List[str] = []
        for detail in details:
            usage = float(detail.get("usage") or 0)
            if usage <= 0:
                continue
            code = detail.get("modelCode")
            if code == "search-prime":
                title = "联网搜索"
            elif code == "web-reader":
                title = "网页读取"
            elif code == "zread":
                title = "ZRead"
            else:
                title = code or "其他"
            items.append(f"{title}: {format_compact_value(usage)}")
        if not items:
            return None
        return "\n".join(["MCP 分项用量", *items])

    def _resolve_refresh_text(self, quota: Dict[str, Any], history_result: Dict[str, Any]) -> str:
        reset_times = [
            item.get("nextResetTime")
            for item in quota.get("limits") or []
            if item.get("nextResetTime")
        ]
        if reset_times:
            return format_epoch_milliseconds(min(reset_times))

        raw = history_result.get("last_update_time")
        if raw:
            try:
                parsed = datetime.strptime(raw, "%Y-%m-%d %H:%M")
                return parsed.strftime("%m-%d %H:%M")
            except ValueError:
                return raw
        return datetime.now().strftime("%m-%d %H:%M")

    def _resolve_token_window_title(self, item: Dict[str, Any], total_count: int, index: int) -> str:
        if total_count <= 1:
            return "5h Token"
        unit = safe_int(item.get("unit"))
        number = safe_int(item.get("number"))
        if unit is None or number is None:
            return f"Token 窗口 {index + 1}"
        if unit == 3:
            return f"{number}h Token"
        if unit == 6:
            return f"{number}w Token"
        return f"{number}x Token"

    def _token_window_priority(self, item: Dict[str, Any], total_count: int, index: int) -> int:
        if total_count <= 1:
            return 0
        unit = safe_int(item.get("unit"))
        number = safe_int(item.get("number"))
        if unit is None or number is None:
            return 100 + index
        if unit == 3 and number == 5:
            return 0
        if unit == 6 and number == 1:
            return 10
        return unit * 100 + number

    def _style_for_mcp_tool(self, code: Optional[str]) -> str:
        if code == "search-prime":
            return "accent"
        if code == "web-reader":
            return "info"
        if code == "zread":
            return "warning"
        return "muted"

    def _request_json(self, request: urllib.request.Request) -> Dict[str, Any]:
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            raise RuntimeError(detail or f"HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"网络请求失败: {exc.reason}") from exc
        return json.loads(data)


class QuotaService:
    def __init__(self, config_store: ConfigStore) -> None:
        self.config_store = config_store
        self.minimax_client = MiniMaxClient()
        self.zhipu_client = ZhipuClient()

    def refresh_all(self, config: AppConfig) -> Dict[str, Snapshot]:
        snapshots: Dict[str, Snapshot] = {}

        minimax_history = config.minimax_history_points()
        try:
            minimax = self.minimax_client.fetch(
                config.minimax_api_key,
                config.minimax_selected_model,
                minimax_history,
            )
            config.minimax_selected_model = recommended_model_name(minimax.model_details, config.minimax_selected_model)
            config.minimax_history = [
                point.to_dict()
                for point in minimax.history_series.get("5h Summary", [])
            ]
            snapshots["MiniMax"] = minimax
        except Exception as exc:
            snapshots["MiniMax"] = error_snapshot("MiniMax", "MiniMax", str(exc))

        try:
            snapshots["Zhipu"] = self.zhipu_client.fetch(config.zhipu_api_key)
        except Exception as exc:
            snapshots["Zhipu"] = error_snapshot("Zhipu", "智谱 AI", str(exc))

        self.config_store.save(config)
        return snapshots


def recommended_model_name(models: List[ModelDetail], fallback: str) -> str:
    for item in models:
        if item.is_recommended:
            return item.name
    return fallback


def unavailable_snapshot(source_id: str, display_name: str, message: str) -> Snapshot:
    return Snapshot(
        source_id=source_id,
        display_name=display_name,
        primary_metric=QuotaMetric(title="暂无数据", percentage=0, detail_text="--"),
        secondary_metric=None,
        summary_percentage=0,
        refresh_text="--:--",
        source_kind_label="API",
        error_message=message,
        status="unavailable",
        updated_at=None,
    )


def error_snapshot(source_id: str, display_name: str, message: str) -> Snapshot:
    return Snapshot(
        source_id=source_id,
        display_name=display_name,
        primary_metric=QuotaMetric(title="额度剩余", percentage=0, detail_text="--"),
        secondary_metric=None,
        summary_percentage=0,
        refresh_text="--:--",
        source_kind_label="API",
        error_message=message,
        status="error",
        updated_at=datetime.now(),
    )


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def safe_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def normalize_percentage(raw: Any) -> float:
    try:
        return clamp01(float(raw or 0) / 100.0)
    except (TypeError, ValueError):
        return 0.0


def safe_int(value: Any) -> Optional[int]:
    try:
        if value is None:
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def format_epoch_milliseconds(value: Any) -> str:
    try:
        if value is None:
            return "--:--"
        return datetime.fromtimestamp(float(value) / 1000.0).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "--:--"


def format_compact_value(value: float) -> str:
    abs_value = abs(value)
    if abs_value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f}B"
    if abs_value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if abs_value >= 1_000:
        return f"{value / 1_000:.1f}K"
    return f"{value:.0f}"
