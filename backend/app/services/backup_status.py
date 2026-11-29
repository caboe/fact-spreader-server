# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only backup metadata recorded by the host backup script.

Backups stay a host operation. The script records only counts, the commit and the dump
checksum in the settings table; the app never reads the dump or the backup directory.
"""

from __future__ import annotations

import logging

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import BackupStatus
from app.db.models import Setting

logger = logging.getLogger(__name__)
BACKUP_SETTING = "backup.last_run"


async def latest_backup(session: AsyncSession) -> BackupStatus:
    row = await session.get(Setting, BACKUP_SETTING)
    if row is None or not isinstance(row.value, dict):
        return BackupStatus()
    value = row.value
    try:
        return BackupStatus(
            last_backup_at=value.get("created_at"),
            documents=value.get("documents"),
            users=value.get("users"),
            raw_versions=value.get("raw_versions"),
            raw_bytes=value.get("raw_bytes"),
            git_commit=value.get("git") or None,
            sha256=value.get("sha256") or None,
        )
    except ValidationError:
        # A malformed row from an older script version must not break the admin page.
        logger.warning("backup_status_invalid")
        return BackupStatus()
