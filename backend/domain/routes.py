from fastapi import APIRouter
from domain import inventory_routes, pair_routes, remeasure_routes

router = APIRouter()
router.include_router(inventory_routes.router)
router.include_router(pair_routes.router)
router.include_router(remeasure_routes.router)
