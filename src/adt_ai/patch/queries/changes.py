"""Who changed a live application, as APEX recorded it."""

from __future__ import annotations

# Who last moved a live application, and when (ADT #925), so a drift refusal
# can name the person whose work the developer is about to merge. The newer of
# the application row and its newest page, because neither alone is the answer.
# Measured on SANDBOX app 100 (APEX 26.1.0, 2026-09-23): a build-status write
# stamps the APPLICATION row and moves no page, while a Builder save lands on
# the page it edited. A page wins a tie, since it says where the change is.
#
# An import leaves both columns empty on every row, so no rows is the ordinary
# answer for an application nobody has touched since it was imported.
#
# `db_now` rides along because APEX's dates are the DATABASE's clock, and the
# refusal prints them beside the export time, which is the developer's clock.
# Measured on the local container: UTC against a +02:00 laptop, so a change made
# before the export read two hours after it until the offset was applied.
APEX_LAST_CHANGE_QUERY = """
SELECT page_id, changed_by,
       TO_CHAR(changed_on, 'YYYY-MM-DD HH24:MI:SS') AS changed_on,
       TO_CHAR(SYSDATE,    'YYYY-MM-DD HH24:MI:SS') AS db_now
FROM  (SELECT NULL AS page_id, last_updated_by AS changed_by, last_updated_on AS changed_on
       FROM   apex_applications
       WHERE  application_id = :app_id
       UNION ALL
       SELECT page_id, last_updated_by, last_updated_on
       FROM   apex_application_pages
       WHERE  application_id = :app_id)
WHERE  changed_on IS NOT NULL
ORDER  BY changed_on DESC, page_id NULLS LAST
FETCH  FIRST 1 ROWS ONLY
""".strip()

# Every change on record since the export, to name who changed one FILE rather
# than the application (ADT #1147). Neither source is enough alone, measured on
# APEX 26.2.0 (2026-12-27): an import empties the author and the date of every
# page, also of the pages it did not write, and the developer activity log keeps
# one `Application Attributes` row per `patch -deploy`, the stamp its import ends
# on (`APEX_IMPORT_STAMP_BLOCK`). Taking the application lock adds no row.
#
# `:minutes` counts back on the database's own clock, so no zone is compared.
# The connected schema is left out: a build-status write logs that name, which
# is a deploy's own lock below 26.2, and it is nobody's.
APEX_CHANGES_QUERY = """
SELECT page_id, component, changed_by,
       TO_CHAR(changed_on, 'YYYY-MM-DD HH24:MI:SS') AS changed_on,
       TO_CHAR(SYSDATE,    'YYYY-MM-DD HH24:MI:SS') AS db_now
FROM  (SELECT page_id, 'Page' AS component, last_updated_by AS changed_by,
              last_updated_on AS changed_on
       FROM   apex_application_pages
       WHERE  application_id = :app_id
       UNION ALL
       SELECT page_id, component, developer, audit_date
       FROM   apex_developer_activity_log
       WHERE  application_id = :app_id)
WHERE  changed_on >= SYSDATE - :minutes / 1440
AND    changed_by <> USER
ORDER  BY changed_on DESC
""".strip()
