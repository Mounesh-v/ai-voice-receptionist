"""Hospital settings endpoints accessible to authenticated patients and admins."""

from fastapi import APIRouter, Depends

from middleware.auth import AuthenticatedUser, require_authenticated_user
from services.emergency_contacts import get_emergency_contacts

router = APIRouter(prefix="/settings", tags=["Hospital Settings"])


@router.get("/emergency-contacts")
def fetch_emergency_contacts(
    current_user: AuthenticatedUser = Depends(require_authenticated_user),
):
    """Return active hospital emergency contacts sorted by priority (1..4)."""
    contacts = get_emergency_contacts(include_inactive=False)
    return {"contacts": contacts}
