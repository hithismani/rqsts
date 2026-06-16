# rqsts

[![Test rqsts](https://github.com/hithismani/rqsts/actions/workflows/test.yml/badge.svg)](https://github.com/hithismani/rqsts/actions/workflows/test.yml)
[![PyPI version](https://badge.fury.io/py/rqsts.svg)](https://badge.fury.io/py/rqsts)
[![Python Versions](https://img.shields.io/pypi/pyversions/rqsts.svg)](https://pypi.org/project/rqsts/)

`rqsts` is an async, drop-in replacement for the `requests` library, leveraging `aiohttp` for asynchronous HTTP requests. It provides the exact familiar API, exceptions, and properties that you are accustomed to in `requests`, while offering the performance benefits of asynchronous I/O.

## Why `rqsts`?

While `aiohttp` is a fantastic and powerful async HTTP library, its syntax is notoriously verbose for simple requests. You are forced to manually manage connection pools using nested `async with` context managers, and you must explicitly `await` reading the response body.

`rqsts` solves this by pre-managing the session and connection lifecycle for you, just like `requests` does!

**The `aiohttp` way (Verbose & Tricky):**
```python
import aiohttp
import asyncio

async def fetch():
    # Forced to manage the session context manually
    async with aiohttp.ClientSession() as session:
        # Forced to manage the response context manually
        async with session.get('https://api.github.com/events') as response:
            # Forced to explicitly await the body
            data = await response.json()
            return data
```

**The `rqsts` way (Clean & Simple):**
```python
import rqsts
import asyncio

async def fetch():
    # One line. Just like `requests`.
    response = await rqsts.get('https://api.github.com/events')
    
    # Body is already pre-fetched and synchronous!
    data = response.json() 
    return data
```

## Installation

You can install `rqsts` using pip:

```bash
pip install rqsts
```

## Migration Guide from `requests`

Migrating from `requests` to `rqsts` is designed to be as painless as possible. `rqsts` supports the identical exception hierarchy, status codes, and `kwargs` signature. 

The only changes required are:
1. Ensure you are running Python 3.7+ which supports `async`/`await` natively.
2. Make the function enclosing the request an `async def`.
3. Prefix all requests with `await`.
4. Change `with requests.Session()` to `async with rqsts.Session()`.

*Note: You do NOT need to `await response.json()` or `await response.text`. Because `rqsts` pre-fetches the body into memory by default, these properties remain completely synchronous just like standard `requests`! (Unless you explicitly pass `stream=True`)*

### Before (`requests`)

```python
import requests
from requests.exceptions import Timeout

def fetch_data():
    try:
        response = requests.get('https://api.github.com/events', timeout=5)
        print(response.status_code)
        if response.ok:
            return response.json()
    except Timeout:
        print("Request timed out")

    with requests.Session() as session:
        session.get("https://httpbin.org/get")
```

### After (`rqsts`)

```python
import asyncio
import rqsts
from rqsts.exceptions import Timeout

async def fetch_data():
    try:
        # 1. Add `await`
        response = await rqsts.get('https://api.github.com/events', timeout=5)
        print(response.status_code)
        if response.ok:
            # Look ma, no await! `json()` is synchronous because
            # rqsts pre-fetches the body automatically.
            return response.json()
    except Timeout:
        print("Request timed out")

    # 2. Add `async with`
    async with rqsts.Session() as session:
        await session.get("https://httpbin.org/get")

asyncio.run(fetch_data())
```

## Streaming

If you need to stream a large response without loading it into memory, set `stream=True`. The iteration methods become asynchronous generators:

```python
import rqsts

async def download_file():
    async with rqsts.Session() as session:
        response = await session.get('https://example.com/large-file', stream=True)
        async for chunk in response.iter_content(chunk_size=1024):
            print(f"Received chunk of size {len(chunk)}")
        await response.close()
```

## Advanced `aiohttp` Features Supported

Because `rqsts` passes `**kwargs` directly down to the underlying `aiohttp.ClientSession.request()`, any specific `aiohttp` argument is natively supported! This includes:
- `ssl_context`
- `chunked`
- `compress`
- Custom `aiohttp.ClientTimeout` objects
- ...and more.

### Optional Dependencies
To achieve 100% feature parity with the `requests` library's `response.apparent_encoding` feature, you can optionally install `charset_normalizer`:
```bash
pip install charset_normalizer
```
If installed, `rqsts` will automatically use it to guess the encoding of binary payloads, exactly as `requests` does. If not installed, it safely falls back to the HTTP header encoding.

## Limitations (What isn't supported)

`rqsts` is designed to cover the 99% use-case of `requests`. Because it is ultimately a wrapper around `aiohttp`, there are a few deep internal `requests` architectures that are not supported:
- **Mutable `PreparedRequest` objects**: In `requests`, you can construct a request, mutate its headers/body, and then send it. In `rqsts`, the `Response.request` object is provided for inspection, but it is not meant to be heavily mutated and sent manually.
- **`HTTPAdapter` Mounts**: `requests` allows you to mount custom `HTTPAdapter` classes to specific URL prefixes to define custom transport logic. This is not supported.
- **Advanced Cookie Jars**: While basic session cookies work perfectly, `rqsts` does not implement `requests`'s exact cross-domain `RequestsCookieJar` persistence logic. 

## Features
- True Asynchronous HTTP requests
- 100% Identical exception mappings (e.g. `rqsts.exceptions.ConnectionError`)
- Synchronous attribute access (`response.text`, `response.content`, `response.ok`)
- Support for sessions (`async with`)
- Automatic handling of JSON data
- Custom headers and cookies
- File uploads
- SSL Verification
- Proxy support
- Timeout handling

## Requirements

- Python 3.7+
- aiohttp 3.7.0+

## Contributing

Contributions are welcome! We use `pipenv` for environment management. 
Please run tests and type checking via:
```bash
pipenv sync --dev
pipenv run pytest tests/
pipenv run mypy src/rqsts
```

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
