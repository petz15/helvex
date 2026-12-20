"""Router package. Each submodule defines an APIRouter that app/main.py mounts under /api/v1."""

from app.api.routes.admin import router as admin_router
from app.api.routes.auth import router as auth_router
from app.api.routes.billing import router as billing_router
from app.api.routes.clusters import router as clusters_router
from app.api.routes.companies import router as companies_router
from app.api.routes.invites import router as invites_router
from app.api.routes.jobs import router as jobs_router
from app.api.routes.map import router as map_router
from app.api.routes.notes import router as notes_router
from app.api.routes.persons import router as persons_router
from app.api.routes.search import router as search_router
from app.api.routes.ops_settings import router as settings_router
from app.api.routes.orgs import router as orgs_router
from app.api.routes.simap import router as simap_router
from app.api.routes.views import router as views_router
from app.api.routes.workspace import router as workspace_router

__all__ = [
    "admin_router",
    "auth_router",
    "billing_router",
    "clusters_router",
    "companies_router",
    "invites_router",
    "jobs_router",
    "map_router",
    "notes_router",
    "persons_router",
    "search_router",
    "settings_router",
    "orgs_router",
    "simap_router",
    "views_router",
    "workspace_router",
]
