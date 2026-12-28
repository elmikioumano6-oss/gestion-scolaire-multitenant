from __future__ import annotations
from datetime import datetime, timezone
from typing import Iterable, Optional
from sqlalchemy.orm import Session
from database.models import SchoolRolePermission

BASE_ADMIN_ROLES = {'admin', 'directeur', 'fondateur'}
DELEGATABLE_ROLES = ('proviseur', 'censeur', 'surveillant', 'econome')

def normaliser_role(role: Optional[str]) -> str:
    if not role:
        return ''
    r = role.strip().lower()
    mapping = {
        'administrateur': 'admin',
        'admin_ecole': 'admin',
        'économe': 'econome',
        'surveillant_general': 'surveillant',
        'surveillant général': 'surveillant',
    }
    return mapping.get(r, r)

def _same_school(user, school_id: Optional[int]) -> bool:
    if school_id is None:
        return True
    user_school_id = getattr(user, 'school_id', None)
    return user_school_id is not None and int(user_school_id) == int(school_id)

def get_school_delegated_roles(db: Session, school_id: Optional[int]) -> list[str]:
    if school_id is None:
        return []
    rows = (
        db.query(SchoolRolePermission)
        .filter(
            SchoolRolePermission.school_id == int(school_id),
            SchoolRolePermission.has_admin_privileges.is_(True),
        )
        .all()
    )
    return sorted({normaliser_role(row.role_name) for row in rows if row.role_name})

def set_school_delegated_roles(db: Session, school_id: int, roles: Iterable[str], updated_by_user_id: Optional[int] = None) -> None:
    selected = {normaliser_role(r) for r in roles if normaliser_role(r) in DELEGATABLE_ROLES}
    existing = {
        normaliser_role(row.role_name): row
        for row in db.query(SchoolRolePermission).filter(SchoolRolePermission.school_id == int(school_id)).all()
    }
    now = datetime.now(timezone.utc)
    for role_name in DELEGATABLE_ROLES:
        enabled = role_name in selected
        row = existing.get(role_name)
        if row is None:
            row = SchoolRolePermission(
                school_id=int(school_id),
                role_name=role_name,
                has_admin_privileges=enabled,
                can_manage_users=enabled,
                can_manage_finances=(role_name == 'econome' and enabled),
                updated_by_user_id=updated_by_user_id,
                updated_at=now,
            )
            db.add(row)
        else:
            row.has_admin_privileges = enabled
            row.can_manage_users = enabled
            if role_name == 'econome':
                row.can_manage_finances = enabled
            row.updated_by_user_id = updated_by_user_id
            row.updated_at = now
    db.commit()

def has_admin_privileges(user, db: Optional[Session] = None, school_id: Optional[int] = None) -> bool:
    if not user:
        return False
    if bool(getattr(user, 'is_super_admin', False)):
        return True
    target_school_id = school_id if school_id is not None else getattr(user, 'school_id', None)
    if not _same_school(user, target_school_id):
        return False
    if bool(getattr(user, 'is_admin_ecole', False)):
        return True
    role = normaliser_role(getattr(user, 'role', None))
    if role in BASE_ADMIN_ROLES:
        return True
    if db is not None and target_school_id is not None and role:
        return role in set(get_school_delegated_roles(db, target_school_id))
    return False

def can_delete_users(user, db: Optional[Session] = None, school_id: Optional[int] = None) -> bool:
    if not user:
        return False
    if bool(getattr(user, 'is_super_admin', False)):
        return True
    return has_admin_privileges(user, db=db, school_id=school_id)
