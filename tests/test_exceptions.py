import pytest
from src import rqsts
from src.rqsts import exceptions
import aiohttp

@pytest.mark.asyncio
async def test_connection_error():
    with pytest.raises(exceptions.ConnectionError):
        await rqsts.get("http://nonexistent-url.test")

@pytest.mark.asyncio
async def test_timeout_error():
    with pytest.raises(exceptions.Timeout):
        # We can mock this or hit a known timeout endpoint. 
        # Using a non-routable IP to simulate a connect timeout
        await rqsts.get("http://10.255.255.1", timeout=0.1)

@pytest.mark.asyncio
async def test_ssl_error():
    with pytest.raises(exceptions.RequestException): # aiohttp.ClientConnectorCertificateError translates to RequestException usually
        await rqsts.get("https://expired.badssl.com/") # Default is True, so should fail

@pytest.mark.asyncio
async def test_raise_for_status(test_server):
    # This might require a mock endpoint that returns 404
    response = await rqsts.get(f"{test_server}/nonexistent")
    assert response.status_code == 404
    with pytest.raises(exceptions.HTTPError):
        response.raise_for_status()
