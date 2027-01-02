"""What both runtimes share: one HTTP call that returns a JSON object or raises RuntimeAdapterError."""
import requests


class RuntimeAdapterError(Exception):
    """The runtime gave no usable answer: the case is kept as a model error, never judged."""


def online(url, **kwargs):
    """The answer of a public page, False if it is not there (or is private), None if it cannot be told now."""
    try:
        response = requests.get(url, timeout=10, **kwargs)
    except requests.RequestException:
        return None
    return response if response.ok else None if response.status_code == 429 or response.status_code >= 500 else False


def origin(source, version, page, same):
    """What a deleted model is downloaded again from: source is what pull takes; version, which one it was. status:
    same, other (online there is another version now), gone or unknown (not checked: no connection)."""
    return {"source": source, "version": version,
            "status": "unknown" if page is None else "gone" if page is False else "same" if same(page) else "other"}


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
