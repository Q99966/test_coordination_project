from __future__ import annotations

import psycopg
from psycopg.rows import dict_row

from config import settings


def get_conn():
    return psycopg.connect(settings.dsn, row_factory=dict_row)

