import pytest
import pytest_asyncio
from aiohttp import web

async def hello(request):
    return web.Response(text="Hello, World!")

async def echo(request):
    data = await request.json()
    return web.json_response(data)

async def setup_test_server():
    app = web.Application()
    app.router.add_get('/', hello)
    app.router.add_post('/echo', echo)
    app.router.add_put('/echo', echo)
    app.router.add_patch('/echo', echo)
    app.router.add_delete('/echo', echo)
    app.router.add_route('OPTIONS', '/', hello)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, 'localhost', 8080)
    await site.start()
    return runner, site

@pytest_asyncio.fixture
async def test_server():
    runner, site = await setup_test_server()
    yield "http://localhost:8080"
    await runner.cleanup()
