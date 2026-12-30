from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter(
    "shortener_http_requests_total",
    "HTTP requests handled",
    ["method", "route", "status"],
)
HTTP_LATENCY = Histogram(
    "shortener_http_request_duration_seconds",
    "Request latency in seconds",
    ["route"],
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)
CACHE_LOOKUPS = Counter(
    "shortener_cache_lookups_total",
    "Redirect cache lookups",
    ["result"],
)
RATE_LIMITED = Counter(
    "shortener_rate_limited_total",
    "Create requests rejected with 429",
)