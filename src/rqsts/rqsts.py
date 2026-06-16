import json as complexjson
import aiohttp
import asyncio
from urllib.parse import urlparse
import ssl
from datetime import timedelta
import datetime
import re
from typing import Any, Optional, Union, Dict, AsyncGenerator

from . import exceptions
from .structures import CaseInsensitiveDict

try:
    import charset_normalizer
except ImportError:
    charset_normalizer = None  # type: ignore


class PreparedRequest:
    """The fully mutable :class:`PreparedRequest <PreparedRequest>` object,
    containing the exact bytes that will be sent to the server.
    """

    def __init__(self):
        self.method: Optional[str] = None
        self.url: Optional[str] = None
        self.headers: CaseInsensitiveDict = CaseInsensitiveDict()
        self.body: Any = None


def parse_header_links(value: str) -> Dict[str, Dict[str, str]]:
    """Return a dict of parsed link headers proxies."""
    links = {}
    replace_chars = " '\""
    for val in re.split(r", *<", value):
        try:
            url, params = val.split(";", 1)
        except ValueError:
            url, params = val, ""
        link = {"url": url.strip("<> '\"")}
        for param in params.split(";"):
            try:
                kv = param.split("=")
            except ValueError:
                break
            if len(kv) > 1:
                link[kv[0].strip(replace_chars)] = kv[1].strip(replace_chars)
        if "rel" in link:
            links[link["rel"]] = link
    return links


class Response:
    """The :class:`Response <Response>` object, which contains a
    server's response to an HTTP request.
    """

    def __init__(
        self,
        aiohttp_response: aiohttp.ClientResponse,
        stream: bool = False,
        original_request: Optional[PreparedRequest] = None,
    ):
        self._response = aiohttp_response
        self._stream = stream
        self._content: Union[bytes, bool] = False
        self._content_consumed = False

        self.status_code: int = aiohttp_response.status
        self.headers: CaseInsensitiveDict = CaseInsensitiveDict(
            aiohttp_response.headers
        )
        self.url: str = str(aiohttp_response.url)
        self.encoding: Optional[str] = aiohttp_response.get_encoding()
        self.reason: Optional[str] = aiohttp_response.reason
        self.cookies = aiohttp_response.cookies
        self.history = (
            [Response(r, stream=False) for r in aiohttp_response.history]
            if aiohttp_response.history
            else []
        )

        self.request: Optional[PreparedRequest] = original_request
        self.elapsed: timedelta = timedelta(0)

        # Parse links if available
        self.links: Dict[str, Dict[str, str]] = {}
        if "link" in self.headers:
            self.links = parse_header_links(self.headers["link"])

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def _read_content(self):
        """Reads the response into memory and releases the connection."""
        if self._content is False:
            self._content = await self._response.read()
            self._content_consumed = True
            self._response.release()

    @property
    def ok(self) -> bool:
        """Returns True if :attr:`status_code` is less than 400."""
        return self.status_code < 400

    @property
    def is_redirect(self) -> bool:
        """True if this Response is a well-formed HTTP redirect."""
        return "location" in self.headers and self.status_code in (
            301,
            302,
            303,
            307,
            308,
        )

    @property
    def is_permanent_redirect(self) -> bool:
        """True if this Response is a permanent redirect."""
        return "location" in self.headers and self.status_code in (301, 308)

    @property
    def apparent_encoding(self) -> Optional[str]:
        """The apparent encoding, provided by the charset_normalizer or chardet libraries."""
        if charset_normalizer is not None and self.content:
            return charset_normalizer.detect(self.content).get("encoding")  # type: ignore
        return self.encoding

    @property
    def content(self) -> bytes:
        """Content of the response, in bytes."""
        if self._content is False:
            if self._content_consumed:
                raise exceptions.StreamConsumedError(
                    "The content for this response was already consumed"
                )
            raise RuntimeError(
                "Content not read yet. Ensure stream=False or await response._read_content()"
            )
        return self._content  # type: ignore

    @property
    def text(self) -> str:
        """Content of the response, in unicode."""
        content = self.content
        if not content:
            return ""
        # Fallback to apparent_encoding if encoding is not set
        encoding = self.encoding or self.apparent_encoding or "utf-8"
        try:
            return content.decode(encoding, errors="replace")
        except (LookupError, TypeError):
            return content.decode("utf-8", errors="replace")

    def json(self, **kwargs) -> Any:
        """Returns the json-encoded content of a response, if any."""
        if not self.content:
            raise exceptions.JSONDecodeError("Expecting value", "", 0)
        try:
            return complexjson.loads(self.text, **kwargs)
        except complexjson.JSONDecodeError as e:
            raise exceptions.JSONDecodeError(e.msg, e.doc, e.pos)

    def raise_for_status(self) -> None:
        """Raises :class:`HTTPError`, if one occurred."""
        if 400 <= self.status_code < 500:
            raise exceptions.HTTPError(
                f"{self.status_code} Client Error: {self.reason} for url: {self.url}",
                response=self,
            )
        elif 500 <= self.status_code < 600:
            raise exceptions.HTTPError(
                f"{self.status_code} Server Error: {self.reason} for url: {self.url}",
                response=self,
            )

    async def close(self) -> None:
        """Releases the connection back to the pool."""
        self._response.close()

    async def iter_content(
        self, chunk_size: int = 1, decode_unicode: bool = False
    ) -> AsyncGenerator[Union[bytes, str], None]:
        """Iterates over the response data.  When stream=True is set on the
        request, this avoids reading the content at once into memory for
        large responses.
        """
        if self._content_consumed and self._content is not False:
            content_bytes: bytes = self._content  # type: ignore
            for i in range(0, len(content_bytes), chunk_size):
                chunk = content_bytes[i : i + chunk_size]
                if decode_unicode:
                    yield chunk.decode(self.encoding or "utf-8", errors="replace")
                else:
                    yield chunk
            return

        self._content_consumed = True
        try:
            async for chunk in self._response.content.iter_chunked(chunk_size):
                if decode_unicode:
                    yield chunk.decode(self.encoding or "utf-8", errors="replace")
                else:
                    yield chunk
        except aiohttp.ClientError as e:
            raise exceptions.ChunkedEncodingError(e)

    async def iter_lines(
        self,
        chunk_size: int = 512,
        decode_unicode: bool = False,
        delimiter: Optional[bytes] = None,
    ) -> AsyncGenerator[Union[bytes, str], None]:
        """Iterates over the response data, one line at a time.  When
        stream=True is set on the request, this avoids reading the
        content at once into memory for large responses.
        """
        if self._content_consumed and self._content is not False:
            content_bytes: bytes = self._content  # type: ignore
            lines = content_bytes.split(delimiter or b"\n")
            for line in lines:
                if decode_unicode:
                    yield line.decode(self.encoding or "utf-8", errors="replace")
                else:
                    yield line
            return

        self._content_consumed = True
        try:
            async for line in self._response.content:
                if decode_unicode:
                    decoded_line = line.decode(
                        self.encoding or "utf-8", errors="replace"
                    )
                    if delimiter:
                        delimiter_str = (
                            delimiter.decode("utf-8")
                            if isinstance(delimiter, bytes)
                            else delimiter
                        )
                        for part in decoded_line.split(delimiter_str):  # type: ignore
                            yield part
                    else:
                        yield decoded_line
                else:
                    if delimiter:
                        for b_part in line.split(delimiter):
                            yield b_part
                    else:
                        yield line
        except aiohttp.ClientError as e:
            raise exceptions.ChunkedEncodingError(e)


class Session:
    """A Requests session.

    Provides cookie persistence, connection-pooling, and configuration.
    """

    def __init__(self):
        self.session = aiohttp.ClientSession()
        self.headers = CaseInsensitiveDict()
        self.auth = None
        self.proxies = {}
        self.hooks = {}
        self.params = {}
        self.stream = False
        self.verify = True
        self.cert = None
        self.max_redirects = 30
        self.trust_env = True
        self.cookies = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def close(self):
        """Closes all adapters and as such the session"""
        await self.session.close()

    async def request(
        self,
        method: str,
        url: str,
        params: Optional[Union[dict, bytes]] = None,
        data: Optional[Any] = None,
        headers: Optional[dict] = None,
        cookies: Optional[dict] = None,
        files: Optional[dict] = None,
        auth: Optional[Union[tuple, Any]] = None,
        timeout: Optional[Union[float, tuple]] = None,
        allow_redirects: bool = True,
        proxies: Optional[dict] = None,
        hooks: Optional[dict] = None,
        stream: Optional[bool] = None,
        verify: Optional[Union[bool, str]] = None,
        cert: Optional[Union[str, tuple]] = None,
        json: Optional[Any] = None,
    ) -> Response:
        """Constructs a :class:`Request <Request>`, prepares it and sends it."""

        # Merge session-level parameters
        merged_params = self.params.copy()
        if params:
            merged_params.update(params)  # type: ignore

        merged_headers = CaseInsensitiveDict(self.headers)
        if headers:
            merged_headers.update(headers)

        merged_cookies = self.cookies.copy()
        if cookies:
            merged_cookies.update(cookies)

        active_stream = stream if stream is not None else self.stream
        active_verify = verify if verify is not None else self.verify
        active_cert = cert if cert is not None else self.cert
        active_auth = auth if auth is not None else self.auth
        active_proxies = proxies if proxies is not None else self.proxies

        req_kwargs: dict = {
            "params": merged_params,
            "headers": dict(merged_headers),
            "cookies": merged_cookies,
            "allow_redirects": allow_redirects,
        }

        if timeout is not None:
            if isinstance(timeout, tuple):
                req_kwargs["timeout"] = aiohttp.ClientTimeout(
                    sock_connect=timeout[0], sock_read=timeout[1]
                )
            else:
                req_kwargs["timeout"] = aiohttp.ClientTimeout(total=timeout)

        if active_proxies:
            proxy = active_proxies.get(urlparse(url).scheme)
            if proxy:
                req_kwargs["proxy"] = proxy

        if not active_verify:
            req_kwargs["ssl"] = False
        elif isinstance(active_verify, str):
            req_kwargs["ssl"] = ssl.create_default_context(cafile=active_verify)

        if active_cert:
            if isinstance(active_cert, str):
                req_kwargs["ssl"] = ssl.create_default_context(
                    purpose=ssl.Purpose.CLIENT_AUTH
                )
                req_kwargs["ssl"].load_cert_chain(active_cert)
            elif isinstance(active_cert, tuple):
                req_kwargs["ssl"] = ssl.create_default_context(
                    purpose=ssl.Purpose.CLIENT_AUTH
                )
                req_kwargs["ssl"].load_cert_chain(active_cert[0], active_cert[1])  # type: ignore

        if active_auth:
            if isinstance(active_auth, tuple):
                req_kwargs["auth"] = aiohttp.BasicAuth(*active_auth)
            else:
                req_kwargs["auth"] = active_auth

        if files:
            form_data = aiohttp.FormData()
            for key, value in files.items():
                if isinstance(value, tuple):
                    if len(value) == 2:
                        filename, content = value
                        form_data.add_field(key, content, filename=filename)
                    elif len(value) == 3:
                        filename, content, content_type = value
                        form_data.add_field(
                            key, content, filename=filename, content_type=content_type
                        )
                else:
                    form_data.add_field(key, value)
            if data and isinstance(data, dict):
                for k, v in data.items():
                    form_data.add_field(k, v)
            req_kwargs["data"] = form_data
        elif json is not None:
            req_kwargs["json"] = json
        elif data is not None:
            req_kwargs["data"] = data

        prep = PreparedRequest()
        prep.method = method.upper()
        prep.url = url
        prep.headers = merged_headers
        prep.body = req_kwargs.get("data") or req_kwargs.get("json")

        start_time = datetime.datetime.now()

        try:
            aiohttp_response = await self.session.request(method, url, **req_kwargs)
            response = Response(
                aiohttp_response, stream=active_stream, original_request=prep
            )
            response.elapsed = datetime.datetime.now() - start_time
            if not active_stream:
                await response._read_content()
            return response
        except asyncio.TimeoutError as e:
            raise exceptions.Timeout(e)
        except aiohttp.ClientConnectionError as e:
            raise exceptions.ConnectionError(e)
        except aiohttp.ClientPayloadError as e:
            raise exceptions.ChunkedEncodingError(e)
        except aiohttp.ClientResponseError as e:
            raise exceptions.HTTPError(e)
        except aiohttp.ClientError as e:
            raise exceptions.RequestException(e)

    async def get(
        self, url: str, params: Optional[Union[dict, bytes]] = None, **kwargs
    ) -> Response:
        """Sends a GET request. Returns :class:`Response` object."""
        return await self.request("GET", url, params=params, **kwargs)

    async def post(
        self, url: str, data: Optional[Any] = None, json: Optional[Any] = None, **kwargs
    ) -> Response:
        """Sends a POST request. Returns :class:`Response` object."""
        return await self.request("POST", url, data=data, json=json, **kwargs)

    async def put(self, url: str, data: Optional[Any] = None, **kwargs) -> Response:
        """Sends a PUT request. Returns :class:`Response` object."""
        return await self.request("PUT", url, data=data, **kwargs)

    async def delete(self, url: str, **kwargs) -> Response:
        """Sends a DELETE request. Returns :class:`Response` object."""
        return await self.request("DELETE", url, **kwargs)

    async def head(self, url: str, **kwargs) -> Response:
        """Sends a HEAD request. Returns :class:`Response` object."""
        kwargs.setdefault("allow_redirects", False)
        return await self.request("HEAD", url, **kwargs)

    async def options(self, url: str, **kwargs) -> Response:
        """Sends a OPTIONS request. Returns :class:`Response` object."""
        kwargs.setdefault("allow_redirects", True)
        return await self.request("OPTIONS", url, **kwargs)

    async def patch(self, url: str, data: Optional[Any] = None, **kwargs) -> Response:
        """Sends a PATCH request. Returns :class:`Response` object."""
        return await self.request("PATCH", url, data=data, **kwargs)


async def request(method: str, url: str, **kwargs) -> Response:
    """Constructs and sends a :class:`Request <Request>`."""
    async with Session() as session:
        return await session.request(method, url, **kwargs)


async def get(
    url: str, params: Optional[Union[dict, bytes]] = None, **kwargs
) -> Response:
    """Sends a GET request."""
    kwargs.setdefault("allow_redirects", True)
    return await request("GET", url, params=params, **kwargs)


async def post(
    url: str, data: Optional[Any] = None, json: Optional[Any] = None, **kwargs
) -> Response:
    """Sends a POST request."""
    return await request("POST", url, data=data, json=json, **kwargs)


async def put(url: str, data: Optional[Any] = None, **kwargs) -> Response:
    """Sends a PUT request."""
    return await request("PUT", url, data=data, **kwargs)


async def delete(url: str, **kwargs) -> Response:
    """Sends a DELETE request."""
    return await request("DELETE", url, **kwargs)


async def head(url: str, **kwargs) -> Response:
    """Sends a HEAD request."""
    kwargs.setdefault("allow_redirects", False)
    return await request("HEAD", url, **kwargs)


async def options(url: str, **kwargs) -> Response:
    """Sends a OPTIONS request."""
    kwargs.setdefault("allow_redirects", True)
    return await request("OPTIONS", url, **kwargs)


async def patch(url: str, data: Optional[Any] = None, **kwargs) -> Response:
    """Sends a PATCH request."""
    return await request("PATCH", url, data=data, **kwargs)
