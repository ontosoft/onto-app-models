from fastapi import APIRouter

from app.api.routes import stream, login, private, users, appmodels, shapes, utils, onto_app_router, generation_runs
from app.core.config import settings

api_router = APIRouter()
api_router.include_router(login.router)
api_router.include_router(users.router)
api_router.include_router(utils.router)
api_router.include_router(appmodels.router)
api_router.include_router(shapes.router)
api_router.include_router(stream.router)
api_router.include_router(onto_app_router.router)
api_router.include_router(generation_runs.router)

if settings.ENVIRONMENT == "local":
    api_router.include_router(private.router)

