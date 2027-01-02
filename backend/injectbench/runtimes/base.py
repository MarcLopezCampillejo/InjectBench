"""What the engines share. Each engine is a module of this folder with the same functions: load, chat, models..."""
import requests


class RuntimeAdapterError(Exception):
    """The runtime gave no usable answer: the case is kept as a model error, never judged."""


def online(url, **kwargs):
    """The answer of a public page, False if it is not there (or is private), None if it cannot be told now."""
    try:
        response = requests.get(url, timeout=10, **kwargs)
    except requests.RequestException:
        return None
    if response.ok:
        return response
    busy = response.status_code == 429 or response.status_code >= 500
    return None if busy else False


def origin(source, version, page, same):
    """What a deleted model is downloaded again from: source is what pull takes; version, which one it was. status:
    same, other (online there is another version now), gone or unknown (not checked: no connection)."""
    if page is None:
        status = "unknown"
    elif page is False:
        status = "gone"
    elif same(page):
        status = "same"
    else:
        status = "other"
    return {"source": source, "version": version, "status": status}


def without_none(options):
    """Only the options that were set: the rest are the engine's to decide."""
    return {name: value for name, value in options.items() if value is not None}


def request(method, url, **kwargs):
    """One HTTP call that returns a JSON object or raises RuntimeAdapterError."""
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
