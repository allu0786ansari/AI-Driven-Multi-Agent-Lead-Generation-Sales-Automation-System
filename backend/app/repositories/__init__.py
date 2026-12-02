"""Data access, one class per table (docs/architecture.md).

A repository is the only place that builds queries for its table. Business
tables are read through BusinessScopedRepository, which adds the business
filter to every query, so a service cannot leak another business's data by
forgetting a `where`.
"""

from app.repositories.audit import AuditRepository
from app.repositories.base import BusinessScopedRepository, Repository
from app.repositories.businesses import BusinessRepository
from app.repositories.users import UserRepository

__all__ = [
    "AuditRepository",
    "BusinessRepository",
    "BusinessScopedRepository",
    "Repository",
    "UserRepository",
]
