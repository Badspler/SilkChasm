"""Small client for the OSRS Wiki API, with an on-disk cache of raw responses.

Each distinct query is fetched once and saved under data/raw/. Rerunning a
fetch reads from the cache instead of the wiki. Delete a file to refetch it.
"""

import hashlib
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

API_URL = "https://oldschool.runescape.wiki/api.php"
USER_AGENT = "SilkChasm/0.1 (+https://github.com/Badspler/SilkChasm)"
REQUEST_DELAY = 1.0  # seconds between live requests
PAGE_SIZE = 5000  # largest page the Bucket API has been seen to return

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"

_last_request = 0.0


def _get(params: dict) -> dict:
    """Make one live GET request to the API, spaced out from the last one."""
    global _last_request
    wait = REQUEST_DELAY - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    url = API_URL + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read()
    _last_request = time.monotonic()
    return json.loads(body)


def _cached(kind: str, key: str, fetch) -> dict:
    """Return the cached response for key, or fetch and cache it."""
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    path = RAW_DIR / kind / f"{digest}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["response"]
    response = fetch()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"key": key, "response": response}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return response


def lua_string(value: str) -> str:
    """Quote a value as a Lua string literal for a bucket query."""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def bucket_query(bucket: str, fields: list[str], field: str, values: list[str]) -> list[dict]:
    """Return every row of bucket where field equals any of values.

    Pages through the results PAGE_SIZE rows at a time.
    """
    select = ",".join(lua_string(f) for f in fields)
    if len(values) == 1:
        where = f"{lua_string(field)},{lua_string(values[0])}"
    else:
        where = "bucket.Or(" + ",".join(
            "{" + lua_string(field) + "," + lua_string(v) + "}" for v in values
        ) + ")"

    rows: list[dict] = []
    offset = 0
    while True:
        query = (
            f"bucket({lua_string(bucket)}).select({select}).where({where})"
            f".limit({PAGE_SIZE}).offset({offset}).run()"
        )
        response = _cached(
            bucket,
            query,
            lambda: _get({"action": "bucket", "format": "json", "query": query}),
        )
        if "error" in response:
            raise RuntimeError(f"Bucket query failed: {response['error']}\n{query}")
        page = response.get("bucket", [])
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows
        offset += PAGE_SIZE


def category_members(category: str) -> list[str]:
    """Return the titles of the main-namespace pages in a wiki category."""
    titles: list[str] = []
    cont: dict = {}
    while True:
        params = {
            "action": "query",
            "format": "json",
            "list": "categorymembers",
            "cmtitle": f"Category:{category}",
            "cmnamespace": "0",
            "cmlimit": "500",
            **cont,
        }
        key = json.dumps(params, sort_keys=True)
        response = _cached("category", key, lambda: _get(params))
        titles.extend(m["title"] for m in response["query"]["categorymembers"])
        if "continue" not in response:
            return titles
        cont = response["continue"]
