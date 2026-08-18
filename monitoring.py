"""请求监控和指标记录模块."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class RequestMetric:
    tenant_id: str
    region: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class RequestMetricRecorder:
    def __init__(self, log_path: str | Path | None = None):
        self.records: list[RequestMetric] = []
        self.log_path = Path(log_path) if log_path else None

        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, *, tenant_id: str, region: str, provider: str, model: str, prompt_tokens: int, completion_tokens: int) -> RequestMetric:
        metric = RequestMetric(
            tenant_id=tenant_id,
            region=region,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )
        self.records.append(metric)

        if self.log_path is not None:
            payload = json.dumps(asdict(metric), ensure_ascii=False)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(payload + "\n")

        return metric
