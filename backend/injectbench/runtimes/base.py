"""What both runtimes share: one HTTP call that returns a JSON object or raises RuntimeAdapterError."""
import requests


class RuntimeAdapterError(Exception):
    """The runtime gave no usable answer: the case is kept as a model error, never judged."""


def request(method, url, **kwargs):
    try:
        with requests.request(method, url, timeout=600, **kwargs) as response:
            if not response.ok:  # with what the engine said: "404 Not Found" alone does not say why
                raise RuntimeAdapterError(f"{url} returned {response.status_code}: {response.text[:500]}")
            data = response.json()
    except requests.RequestException as exc:  # includes invalid JSON
        raise RuntimeAdapterError(f"Request to {url} failed: {exc}") from exc
    if not isinstance(data, dict) or ("error" in data and "choices" not in data):
        raise RuntimeAdapterError(f"{url} returned an error: {data}")
    return data
