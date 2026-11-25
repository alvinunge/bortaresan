from typing import Annotated, Any

from bson import ObjectId
from fastapi import Depends, Request

from app.auth.security import decode_token
from app.config import get_settings
from app.db import Db, get_db
from app.errors import ServiceError


# Dependency: the logged-in user document (without password hash) from the auth cookie, else 401.
async def current_user(request: Request, db: Annotated[Db, Depends(get_db)]) -> dict[str, Any]:
    token = request.cookies.get(get_settings().cookie_name)
    user_id = decode_token(token) if token else None
    user = None
    if user_id and ObjectId.is_valid(user_id):
        user = await db.users.find_one({"_id": ObjectId(user_id)}, {"password_hash": 0})
    if user is None:
        raise ServiceError(401, "Not authenticated")
    return user


CurrentUser = Annotated[dict[str, Any], Depends(current_user)]
