"""
mount_service — auto-generate HTTP POST routes from any SimpleService.

One line exposes a whole service over HTTP. The HTTP API and Flet UI both
go through `service.execute(ActionRequest)` so the contract stays identical.

Usage:
    from flexkit.api.mount_service import mount_service

    app.include_router(mount_service(user_service, prefix="/users"))
    # POST /users/create  {data}  → ActionResult JSON
    # POST /users/get     {data}  → ActionResult JSON

Skip list: execute (the dispatcher itself) plus stage/confirm/cancel
(StagingService — those need HTTP context the auto-router can't infer).
GET /{prefix}/_manifest lists the actions (see flexkit.core.manifest); it
inherits any dependencies the caller puts on include_router, like the actions.
For path-param REST endpoints (GET /users/{id}), write a manual APIRouter
in flexkit/api/routes/.
"""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Body

from flexkit.contracts.base import ActionRequest
from flexkit.core.interfaces import SimpleService
from flexkit.core.manifest import describe_service, service_actions


def mount_service(service: SimpleService, prefix: str) -> APIRouter:
    router = APIRouter(prefix=prefix)

    for action in service_actions(service):
        def make_handler(act: str):
            async def handler(data: dict = Body(default_factory=dict)):
                result = service.execute(ActionRequest(action=act, data=data))
                return result.model_dump()
            handler.__name__ = act
            return handler

        router.add_api_route(f"/{action}", make_handler(action), methods=["POST"])

    async def manifest():
        return [asdict(spec) for spec in describe_service(service)]

    router.add_api_route("/_manifest", manifest, methods=["GET"])

    return router
