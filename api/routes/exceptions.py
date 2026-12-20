"""GET /v1/exceptions/{corridor}. Public. Only active or future exceptions are returned (contract section 3)."""
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from api.services import real_data

router = APIRouter(prefix="/v1", tags=["exceptions"])


@router.get("/exceptions/{corridor}")
def get_exceptions(corridor: str) -> JSONResponse:
    return JSONResponse(content=real_data.load_exceptions(corridor), headers={"Cache-Control": "no-cache"})
