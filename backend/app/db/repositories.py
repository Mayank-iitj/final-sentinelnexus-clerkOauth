"""Typed MongoDB Repository Helpers."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Type, TypeVar

from pymongo.database import Database

from app.models._base import MongoDoc

T = TypeVar("T", bound=MongoDoc)


def insert_doc(db: Database, collection: str, model: T) -> T:
    db[collection].insert_one(model.to_mongo())
    return model


def insert_many_docs(db: Database, collection: str, models: Iterable[T]) -> List[T]:
    items = list(models)
    if items:
        db[collection].insert_many([m.to_mongo() for m in items])
    return items


def find_one_doc(
    db: Database,
    collection: str,
    model_cls: Type[T],
    query: Dict[str, Any],
    *,
    sort: Optional[Sequence[Tuple[str, int]]] = None,
) -> Optional[T]:
    if sort:
        cursor = db[collection].find(query).sort(list(sort)).limit(1)
        docs = list(cursor)
        return model_cls.from_mongo(docs[0]) if docs else None
    doc = db[collection].find_one(query)
    return model_cls.from_mongo(doc)


def find_many_docs(
    db: Database,
    collection: str,
    model_cls: Type[T],
    query: Dict[str, Any],
    *,
    sort: Optional[Sequence[Tuple[str, int]]] = None,
    skip: int = 0,
    limit: Optional[int] = None,
) -> List[T]:
    cursor = db[collection].find(query)
    if sort:
        cursor = cursor.sort(list(sort))
    if skip:
        cursor = cursor.skip(skip)
    if limit is not None:
        cursor = cursor.limit(limit)
    return [model_cls.from_mongo(d) for d in cursor if d is not None]  # type: ignore[misc]


def count_docs(db: Database, collection: str, query: Dict[str, Any]) -> int:
    return int(db[collection].count_documents(query))


def update_one_doc(db: Database, collection: str, query: Dict[str, Any], updates: Dict[str, Any]) -> int:
    res = db[collection].update_one(query, {"$set": updates})
    return int(res.modified_count)


def update_many_docs(db: Database, collection: str, query: Dict[str, Any], updates: Dict[str, Any]) -> int:
    res = db[collection].update_many(query, {"$set": updates})
    return int(res.modified_count)


def delete_one_doc(db: Database, collection: str, query: Dict[str, Any]) -> int:
    res = db[collection].delete_one(query)
    return int(res.deleted_count)


def delete_many_docs(db: Database, collection: str, query: Dict[str, Any]) -> int:
    res = db[collection].delete_many(query)
    return int(res.deleted_count)
