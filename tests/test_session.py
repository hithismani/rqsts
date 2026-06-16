import pytest
from src import rqsts

@pytest.mark.asyncio
async def test_session_get(test_server):
    async with rqsts.Session() as session:
        response = await session.get(f"{test_server}/")
        assert response.status_code == 200
        assert response.text == "Hello, World!"

@pytest.mark.asyncio
async def test_session_custom_headers(test_server):
    headers = {"X-Test": "test_value"}
    async with rqsts.Session() as session:
        session.headers.update(headers)
        response = await session.get(f"{test_server}/")
        assert response.status_code == 200

@pytest.mark.asyncio
async def test_streaming(test_server):
    async with rqsts.Session() as session:
        response = await session.get(f"{test_server}/", stream=True)
        chunks = []
        async for chunk in response.iter_content(chunk_size=5):
            chunks.append(chunk)
        assert b''.join(chunks) == b"Hello, World!"
        await response.close()

@pytest.mark.asyncio
async def test_streaming_lines(test_server):
    async with rqsts.Session() as session:
        response = await session.get(f"{test_server}/", stream=True)
        lines = []
        async for line in response.iter_lines():
            lines.append(line)
        assert b''.join(lines) == b"Hello, World!"
        await response.close()
