from __future__ import annotations

from passlib.context import CryptContext
from pymongo.database import Database

from app.db.repositories import insert_doc
from app.models.user import User
from app.schemas.user import UserCreate

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


class UserService:
    @staticmethod
    def create_user(db: Database, user_in: UserCreate, *, commit: bool = True) -> User:
        """Create a new user document in MongoDB."""
        hashed = pwd_context.hash(user_in.password)
        user = User(
            email=str(user_in.email).lower(),
            username=user_in.username,
            full_name=user_in.full_name,
            hashed_password=hashed,
            is_active=True,
        )
        if commit:
            insert_doc(db, "users", user)
        return user
