import json
import urllib.error
import urllib.request


def post_json(url: str, payload: dict, headers: dict, timeout: int = 15) -> tuple[int, dict | str]:
    data = json.dumps(payload).encode()
    request = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (fixed https provider URLs)
            body = response.read().decode() or "{}"
            return response.status, _parse(body)
    except urllib.error.HTTPError as error:
        return error.code, _parse(error.read().decode() or "{}")
    except (urllib.error.URLError, TimeoutError) as error:
        return 0, str(error)


def _parse(body):
    try:
        return json.loads(body)
    except ValueError:
        return body
