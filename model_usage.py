"""Per-task request limits and provider-reported token counts. No credentials or page contents."""

from dataclasses import dataclass


def _number(value):
    # Negative sentinel values and fractions are not authoritative usage counts.
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        return None
    try:
        count = int(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return count if count >= 0 else None


def _mapping(data):
    return data if isinstance(data, dict) else {}


def normalize_usage(data):
    data = _mapping(data)
    inp = _number(data.get("prompt_tokens", data.get("input_tokens")))
    out = _number(data.get("completion_tokens", data.get("output_tokens")))
    hit = _number(data.get("prompt_cache_hit_tokens"))
    miss = _number(data.get("prompt_cache_miss_tokens"))
    if hit is None:
        detail = _mapping(data.get("prompt_tokens_details") or data.get("input_tokens_details"))
        hit = _number(detail.get("cached_tokens"))
    if inp is None and hit is not None and miss is not None:
        inp = hit + miss
    if miss is None and inp is not None and hit is not None and hit <= inp:
        miss = inp - hit
    total = _number(data.get("total_tokens"))
    if total is None and inp is not None and out is not None:
        total = inp + out
    detail = _mapping(data.get("completion_tokens_details") or data.get("output_tokens_details"))
    return dict(
        input_tokens=inp,
        output_tokens=out,
        total_tokens=total,
        reasoning_tokens=_number(detail.get("reasoning_tokens")),
        cache_hit_tokens=hit,
        cache_miss_tokens=miss,
    )


@dataclass
class RunMeter:
    requests: int = 0
    images: int = 0
    total_tokens: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hits: int = 0
    unknown: int = 0
    pending: dict | None = None

    def reason(self, cfg):
        limit = cfg.max_requests or cfg.max_steps
        if self.requests >= limit:
            return f"已达到 API 请求上限（{limit} 次），不再发起请求"
        if cfg.token_budget:
            if self.unknown:
                return "服务商未返回完整 Token 用量，无法核对上限，已停止继续请求"
            if self.total_tokens >= cfg.token_budget:
                return f"已达到 Token 上限（{self.total_tokens} / {cfg.token_budget}），不再发起请求"
        return ""

    def begin(self, step, model, mode, messages, retry):
        count = sum(
            item.get("type") == "image_url"
            for msg in messages
            if isinstance(msg.get("content"), list)
            for item in msg["content"]
        )
        self.requests += 1
        self.images += count
        self.pending = dict(
            request=self.requests, step=step, model=model, mode=mode, images=count, retry=bool(retry)
        )

    def finish(self, usage=None, status="response"):
        if self.pending is None:
            return None
        row, self.pending = self.pending, None
        row.update(normalize_usage(usage), status=status)
        if row["total_tokens"] is None:
            self.unknown += 1
        self.total_tokens += row["total_tokens"] or 0
        self.input_tokens += row["input_tokens"] or 0
        self.output_tokens += row["output_tokens"] or 0
        self.cache_hits += row["cache_hit_tokens"] or 0
        return row

    def summary(self):
        suffix = f"（另有 {self.unknown} 次用量未知）" if self.unknown else ""
        return f"请求 {self.requests} 次 · 图片 {self.images} 张 · 已知 {self.total_tokens:,} Token{suffix}"
