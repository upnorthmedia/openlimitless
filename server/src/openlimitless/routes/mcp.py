"""The Model Context Protocol, for tools such as Claude. tools.py says what they can do."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import Receive, Scope, Send

from openlimitless.tool_access import LetIn
from openlimitless.tools import make_server


@asynccontextmanager
async def _protocol(app: FastAPI) -> AsyncIterator[None]:
    server = make_server()
    server.streamable_http_app(
        # Every request stands alone, for older clients too, so a restart of the server or a second
        # one beside it loses nobody's session.
        stateless_http=True,
        json_response=True,
        # No web page has a reason to ask, so whatever names an Origin is refused. The Host is not
        # looked at, because only the proxy in front knows the server's names. A page that got here
        # by a false name still has no token.
        transport_security=TransportSecuritySettings(allowed_origins=[], validate_host=False),
    )
    async with server.session_manager.run():
        app.state.mcp = server.session_manager
        yield


router = APIRouter(lifespan=_protocol)


class _ByProtocol(Response):
    """Leaves the request, which nobody has read yet, and its answer to the protocol's own code."""

    def __init__(self, protocol: StreamableHTTPSessionManager) -> None:
        super().__init__()
        self.protocol = protocol

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.protocol.handle_request(scope, receive, send)


@router.post("/mcp")
def use_tools(request: Request, reader: LetIn) -> Response:
    request.state.reader = reader
    return _ByProtocol(request.app.state.mcp)
