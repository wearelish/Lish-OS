"""Base Pydantic schema configuration shared across all schemas.

All request/response schemas inherit from ``BaseSchema`` or one of its
sub-classes to get a consistent serialisation policy.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class BaseSchema(BaseModel):
    """Root schema — enables ORM mode and snake_case → camelCase aliasing.

    All application schemas should inherit from this class.
    """

    model_config = ConfigDict(
        # Allow construction from ORM model instances (.model_validate(orm_obj))
        from_attributes=True,
        # Populate fields by both alias and field name
        populate_by_name=True,
        # Strip leading/trailing whitespace from string fields
        str_strip_whitespace=True,
    )


class TimestampSchema(BaseSchema):
    """Adds read-only ``created_at`` / ``updated_at`` fields to a response schema."""

    created_at: datetime
    updated_at: datetime
