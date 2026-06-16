import pytest
from src import rqsts

@pytest.mark.asyncio
async def test_get(test_server):
    response = await rqsts.get(f"{test_server}/")
    assert response.status_code == 200
    assert response.text == "Hello, World!"
    assert response.ok is True
    assert response.url == f"{test_server}/"

@pytest.mark.asyncio
async def test_post(test_server):
    data = {"key": "value"}
    response = await rqsts.post(f"{test_server}/echo", json=data)
    assert response.status_code == 200
    assert response.json() == data

@pytest.mark.asyncio
async def test_put(test_server):
    data = {"key": "updated_value"}
    response = await rqsts.put(f"{test_server}/echo", json=data)
    assert response.status_code == 200
    assert response.json() == data

@pytest.mark.asyncio
async def test_patch(test_server):
    data = {"key": "patched_value"}
    response = await rqsts.patch(f"{test_server}/echo", json=data)
    assert response.status_code == 200
    assert response.json() == data

@pytest.mark.asyncio
async def test_delete(test_server):
    data = {"key": "to_be_deleted"}
    response = await rqsts.delete(f"{test_server}/echo", json=data)
    assert response.status_code == 200
    assert response.json() == data

@pytest.mark.asyncio
async def test_head(test_server):
    response = await rqsts.head(f"{test_server}/")
    assert response.status_code == 200
    assert response.text == ""  # HEAD requests don't return body

@pytest.mark.asyncio
async def test_options(test_server):
    response = await rqsts.options(f"{test_server}/")
    assert response.status_code == 200
