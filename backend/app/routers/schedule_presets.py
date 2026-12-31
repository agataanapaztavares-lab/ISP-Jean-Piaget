from fastapi import APIRouter

from ..schedule_presets import PRESETS

router = APIRouter(prefix="/api", tags=["schedule_presets"])


@router.get("/schedule-presets")
def list_schedule_presets():
    """Lista as escalas (preset de módulos) disponíveis."""
    return {
        "presets": [
            {
                "id": preset["id"],
                "name": preset["name"],
                "blocks": [{"start": s, "end": e} for s, e in preset["blocks"]],
            }
            for preset in PRESETS
        ]
    }
