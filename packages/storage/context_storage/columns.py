"""Text columns that behave the same in every database.

SQLite compares text byte by byte and ignores a column's length. PostgreSQL is told to do the same: no length
limit, and the "C" collation, so that sorting does not depend on how the server was installed.
"""

from __future__ import annotations

import sqlalchemy as sa

_POSTGRES_TEXT = sa.Text(collation="C")
Text = sa.Text().with_variant(_POSTGRES_TEXT, "postgresql")


def String(length: int) -> sa.String:  # noqa: N802 - reads like the SQLAlchemy type it stands for
    return sa.String(length).with_variant(_POSTGRES_TEXT, "postgresql")
