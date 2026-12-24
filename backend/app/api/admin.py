"""Administrator-only user and role management routes."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth.dependencies import require_permission, require_role
from app.auth.service import AuthorizationError, role_names, set_user_roles
from app.db.session import get_request_db_session
from app.models import User
from app.schemas.auth import AccountStatusRequest, RoleAssignmentRequest, UserResponse


router = APIRouter(prefix="/api/admin", tags=["administration"])


@router.get("/users", response_model=list[UserResponse])
def list_users(
    _: User = Depends(require_permission("users:manage")),
    session: Session = Depends(get_request_db_session),
) -> list[UserResponse]:
    users = session.scalars(select(User).options(selectinload(User.roles)).order_by(User.created_at)).all()
    return [UserResponse(id=user.id, email=user.email, display_name=user.display_name, is_active=user.is_active, roles=role_names(user)) for user in users]


@router.patch("/users/{user_id}/roles", response_model=UserResponse)
def assign_roles(
    user_id: str,
    body: RoleAssignmentRequest,
    _: User = Depends(require_role("administrator")),
    session: Session = Depends(get_request_db_session),
) -> UserResponse:
    user = session.scalar(select(User).options(selectinload(User.roles)).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    try:
        set_user_roles(session, user, body.roles)
        session.commit()
        return UserResponse(id=user.id, email=user.email, display_name=user.display_name, is_active=user.is_active, roles=role_names(user))
    except AuthorizationError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.patch("/users/{user_id}/status", response_model=UserResponse)
def set_account_status(
    user_id: str,
    body: AccountStatusRequest,
    _: User = Depends(require_role("administrator")),
    session: Session = Depends(get_request_db_session),
) -> UserResponse:
    user = session.scalar(select(User).options(selectinload(User.roles)).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    user.is_active = body.is_active
    session.commit()
    return UserResponse(id=user.id, email=user.email, display_name=user.display_name, is_active=user.is_active, roles=role_names(user))
