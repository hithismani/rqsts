import json as complexjson
import aiohttp
import asyncio
from urllib.parse import urlparse
import ssl
from datetime import timedelta
import datetime

from . import exceptions
from .structures import CaseInsensitiveDict
from .status_codes import codes

class Response:
    def __init__(self, aiohttp_response: aiohttp.ClientResponse, stream: bool = False, original_request=None):
        self._response = aiohttp_response
        self._stream = stream
        self._content = False
        self._content_consumed = False
        
        self.status_code = aiohttp_response.status
        self.headers = CaseInsensitiveDict(aiohttp_response.headers)
        self.url = str(aiohttp_response.url)
        self.encoding = aiohttp_response.get_encoding()
        self.apparent_encoding = self.encoding # Best effort for now
        self.reason = aiohttp_response.reason
        
        self.cookies = aiohttp_response.cookies
        self.history = [Response(r, stream=False) for r in aiohttp_response.history] if aiohttp_response.history else []
        self.links = {} # We'd parse Link headers here ideally
        self.request = original_request
        self.elapsed = timedelta(0) # We'd need to measure this
        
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
    def ok(self):
        return self.status_code < 400
        
    @property
    def is_redirect(self):
        return "location" in self.headers and self.status_code in (301, 302, 303, 307, 308)

    @property
    def is_permanent_redirect(self):
        return "location" in self.headers and self.status_code in (301, 308)

    @property
    def content(self):
        if self._content is False:
            if self._content_consumed:
                raise exceptions.StreamConsumedError("The content for this response was already consumed")
            # If not consumed and not populated, user didn't pre-read it, which shouldn't happen unless stream=True 
            # and they call response.content without waiting. In requests, this blocks. We can't block here.
            # We will return the internal coroutine warning the user they should have read it or awaited it.
            raise RuntimeError("Content not read yet. Ensure stream=False or await response._read_content()")
        return self._content

    @property
    def text(self):
        content = self.content
        if not content:
            return ""
        # simple decoding
        try:
            return content.decode(self.encoding or 'utf-8', errors='replace')
        except (LookupError, TypeError):
            return content.decode('utf-8', errors='replace')

    def json(self, **kwargs):
        if not self.content:
            raise exceptions.JSONDecodeError("Expecting value", "", 0)
        try:
            return complexjson.loads(self.text, **kwargs)
        except complexjson.JSONDecodeError as e:
            raise exceptions.JSONDecodeError(e.msg, e.doc, e.pos)

    def raise_for_status(self):
        if 400 <= self.status_code < 500:
            raise exceptions.HTTPError(f"{self.status_code} Client Error: {self.reason} for url: {self.url}", response=self)
        elif 500 <= self.status_code < 600:
            raise exceptions.HTTPError(f"{self.status_code} Server Error: {self.reason} for url: {self.url}", response=self)

    async def close(self):
        self._response.close()

    async def iter_content(self, chunk_size=1, decode_unicode=False):
        """Iterates over the response data in chunks."""
        if self._content_consumed and self._content is not False:
            # yield from memory
            for i in range(0, len(self._content), chunk_size):
                chunk = self._content[i:i+chunk_size]
                if decode_unicode:
                    yield chunk.decode(self.encoding or 'utf-8', errors='replace')
                else:
                    yield chunk
            return

        self._content_consumed = True
        try:
            async for chunk in self._response.content.iter_chunked(chunk_size):
                if decode_unicode:
                    yield chunk.decode(self.encoding or 'utf-8', errors='replace')
                else:
                    yield chunk
        except aiohttp.ClientError as e:
            raise exceptions.ChunkedEncodingError(e)

    async def iter_lines(self, chunk_size=512, decode_unicode=False, delimiter=None):
        """Iterates over the response data line by line."""
        if self._content_consumed and self._content is not False:
            lines = self._content.split(delimiter or b'\n')
            for line in lines:
                if decode_unicode:
                    yield line.decode(self.encoding or 'utf-8', errors='replace')
                else:
                    yield line
            return

        self._content_consumed = True
        try:
            async for line in self._response.content:
                if decode_unicode:
                    line = line.decode(self.encoding or 'utf-8', errors='replace')
                if delimiter and isinstance(line, bytes):
                    # For compatibility with requests, if delimiter is provided, we yield splits
                    for part in line.split(delimiter):
                        yield part
                elif delimiter and isinstance(line, str):
                    for part in line.split(delimiter.decode('utf-8') if isinstance(delimiter, bytes) else delimiter):
                        yield part
                else:
                    yield line
        except aiohttp.ClientError as e:
            raise exceptions.ChunkedEncodingError(e)


class Session:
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
        await self.session.close()

    async def request(self, method, url,
        params=None, data=None, headers=None, cookies=None, files=None,
        auth=None, timeout=None, allow_redirects=True, proxies=None,
        hooks=None, stream=None, verify=None, cert=None, json=None):
        
        # Merge session-level parameters
        merged_params = self.params.copy()
        if params:
            merged_params.update(params)
            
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

        req_kwargs = {
            'params': merged_params,
            'headers': dict(merged_headers),
            'cookies': merged_cookies,
            'allow_redirects': allow_redirects,
        }

        if timeout is not None:
            if isinstance(timeout, tuple):
                req_kwargs['timeout'] = aiohttp.ClientTimeout(sock_connect=timeout[0], sock_read=timeout[1])
            else:
                req_kwargs['timeout'] = aiohttp.ClientTimeout(total=timeout)

        if active_proxies:
            proxy = active_proxies.get(urlparse(url).scheme)
            if proxy:
                req_kwargs['proxy'] = proxy

        if not active_verify:
            req_kwargs['ssl'] = False
        elif isinstance(active_verify, str):
            req_kwargs['ssl'] = ssl.create_default_context(cafile=active_verify)

        if active_cert:
            if isinstance(active_cert, str):
                req_kwargs['ssl'] = ssl.create_default_context(purpose=ssl.Purpose.CLIENT_AUTH)
                req_kwargs['ssl'].load_cert_chain(active_cert)
            elif isinstance(active_cert, tuple):
                req_kwargs['ssl'] = ssl.create_default_context(purpose=ssl.Purpose.CLIENT_AUTH)
                req_kwargs['ssl'].load_cert_chain(active_cert[0], active_cert[1])

        if active_auth:
            if isinstance(active_auth, tuple):
                req_kwargs['auth'] = aiohttp.BasicAuth(*active_auth)
            else:
                req_kwargs['auth'] = active_auth

        if files:
            form_data = aiohttp.FormData()
            for key, value in files.items():
                if isinstance(value, tuple):
                    if len(value) == 2:
                        filename, content = value
                        form_data.add_field(key, content, filename=filename)
                    elif len(value) == 3:
                        filename, content, content_type = value
                        form_data.add_field(key, content, filename=filename, content_type=content_type)
                else:
                    form_data.add_field(key, value)
            if data and isinstance(data, dict):
                for k, v in data.items():
                    form_data.add_field(k, v)
            req_kwargs['data'] = form_data
        elif json is not None:
            req_kwargs['json'] = json
        elif data is not None:
            req_kwargs['data'] = data

        start_time = datetime.datetime.now()
        
        try:
            aiohttp_response = await self.session.request(method, url, **req_kwargs)
            response = Response(aiohttp_response, stream=active_stream)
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

    async def get(self, url, params=None, **kwargs):
        return await self.request('GET', url, params=params, **kwargs)

    async def post(self, url, data=None, json=None, **kwargs):
        return await self.request('POST', url, data=data, json=json, **kwargs)

    async def put(self, url, data=None, **kwargs):
        return await self.request('PUT', url, data=data, **kwargs)

    async def delete(self, url, **kwargs):
        return await self.request('DELETE', url, **kwargs)

    async def head(self, url, **kwargs):
        kwargs.setdefault('allow_redirects', False)
        return await self.request('HEAD', url, **kwargs)

    async def options(self, url, **kwargs):
        kwargs.setdefault('allow_redirects', True)
        return await self.request('OPTIONS', url, **kwargs)

    async def patch(self, url, data=None, **kwargs):
        return await self.request('PATCH', url, data=data, **kwargs)

async def request(method, url, **kwargs) -> Response:
    async with Session() as session:
        return await session.request(method, url, **kwargs)

async def get(url, params=None, **kwargs) -> Response:
    kwargs.setdefault('allow_redirects', True)
    return await request('GET', url, params=params, **kwargs)

async def post(url, data=None, json=None, **kwargs) -> Response:
    return await request('POST', url, data=data, json=json, **kwargs)

async def put(url, data=None, **kwargs) -> Response:
    return await request('PUT', url, data=data, **kwargs)

async def delete(url, **kwargs) -> Response:
    return await request('DELETE', url, **kwargs)

async def head(url, **kwargs) -> Response:
    kwargs.setdefault('allow_redirects', False)
    return await request('HEAD', url, **kwargs)

async def options(url, **kwargs) -> Response:
    kwargs.setdefault('allow_redirects', True)
    return await request('OPTIONS', url, **kwargs)

async def patch(url, data=None, **kwargs) -> Response:
    return await request('PATCH', url, data=data, **kwargs)