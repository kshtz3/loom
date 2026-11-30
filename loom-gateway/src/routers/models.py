"""Read-only view of the model registry and the role routes."""
from fastapi import APIRouter, Request

router = APIRouter(prefix="/v1", tags=["models"])


@router.get("/models", summary="List registered models and their verified capabilities", response_model=dict)
def list_models(request: Request) -> dict:
    return {"models": [caps.as_json() for caps in request.app.state.registry.all()]}


@router.get("/routes", summary="Ordered provider routes per role", response_model=dict)
def list_routes(request: Request) -> dict:
    routes = request.app.state.routes
    return {"roles": {role: [{"provider": r.provider, "model": r.model} for r in items]
                      for role, items in routes.items()}}
