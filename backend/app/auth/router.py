from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, EmailStr, Field
from pymongo.errors import DuplicateKeyError

from app.auth.deps import CurrentUser
from app.auth.security import (
    DUMMY_HASH,
    create_token,
    hash_password,
    login_rate_limit,
    verify_password,
)
from app.config import get_settings
from app.db import Db, get_db
from app.errors import ServiceError

router = APIRouter(tags=["auth"])
DbDep = Annotated[Db, Depends(get_db)]
Airport = Annotated[str, Field(pattern=r"^[A-Za-z]{3}$")]
Password = Annotated[str, Field(min_length=8, max_length=128)]


class SignupIn(BaseModel):
    email: EmailStr
    password: Password
    name: Annotated[str, Field(min_length=1, max_length=100)]
    home_airport: Airport | None = None


class LoginIn(BaseModel):
    email: EmailStr
    password: Annotated[str, Field(max_length=128)]


class ProfileIn(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    home_airport: Airport | None = None


class PasswordIn(BaseModel):
    current_password: Annotated[str, Field(max_length=128)]
    new_password: Password


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    home_airport: str | None = None
    created_at: datetime


# Maps a user document to the public response (never includes the password hash).
def _out(user: dict[str, Any]) -> UserOut:
    return UserOut(
        id=str(user["_id"]),
        email=user["email"],
        name=user["name"],
        home_airport=user.get("home_airport"),
        created_at=user["created_at"],
    )


# Sets the httpOnly auth cookie for the given user.
def _set_cookie(response: Response, user_id: str) -> None:
    s = get_settings()
    response.set_cookie(
        s.cookie_name,
        create_token(user_id),
        max_age=s.jwt_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=s.cookie_secure,
        path="/",
    )


# Creates an account and logs the user in (rate limited per IP, shared with login).
@router.post("/auth/signup", status_code=201, dependencies=[Depends(login_rate_limit)])
async def signup(body: SignupIn, response: Response, db: DbDep) -> UserOut:
    user: dict[str, Any] = {
        "email": body.email.lower(),
        "password_hash": await hash_password(body.password),
        "name": body.name.strip(),
        "home_airport": body.home_airport.upper() if body.home_airport else None,
        "created_at": datetime.now(UTC),
    }
    try:
        user["_id"] = (await db.users.insert_one(user)).inserted_id
    except DuplicateKeyError:
        raise ServiceError(409, "Email already registered") from None
    _set_cookie(response, str(user["_id"]))
    return _out(user)


# Verifies credentials (rate limited per IP) and sets the auth cookie.
@router.post("/auth/login", dependencies=[Depends(login_rate_limit)])
async def login(body: LoginIn, response: Response, db: DbDep) -> UserOut:
    user = await db.users.find_one({"email": body.email.lower()})
    ok = await verify_password(body.password, user["password_hash"] if user else DUMMY_HASH)
    if not user or not ok:
        raise ServiceError(401, "Invalid email or password")
    _set_cookie(response, str(user["_id"]))
    return _out(user)


# Clears the auth cookie.
@router.post("/auth/logout", status_code=204)
async def logout(response: Response) -> None:
    response.delete_cookie(get_settings().cookie_name, path="/")


# Returns the current user's profile.
@router.get("/me")
async def me(user: CurrentUser) -> UserOut:
    return _out(user)


# Updates the current user's name and/or home airport (null clears the airport).
@router.patch("/me")
async def update_me(body: ProfileIn, user: CurrentUser, db: DbDep) -> UserOut:
    changes: dict[str, Any] = {}
    if body.name is not None:
        changes["name"] = body.name.strip()
    if "home_airport" in body.model_fields_set:  # explicit null clears it
        changes["home_airport"] = body.home_airport.upper() if body.home_airport else None
    if changes:
        await db.users.update_one({"_id": user["_id"]}, {"$set": changes})
        user.update(changes)
    return _out(user)


# Changes the password after verifying the current one (rate limited against guessing).
@router.post("/me/password", status_code=204, dependencies=[Depends(login_rate_limit)])
async def change_password(body: PasswordIn, user: CurrentUser, db: DbDep) -> None:
    stored = await db.users.find_one({"_id": user["_id"]}, {"password_hash": 1})
    if not stored or not await verify_password(body.current_password, stored["password_hash"]):
        raise ServiceError(400, "Current password is incorrect")
    await db.users.update_one(
        {"_id": user["_id"]}, {"$set": {"password_hash": await hash_password(body.new_password)}}
    )
