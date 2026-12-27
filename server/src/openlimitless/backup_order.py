"""SQL for the order backups were made in, independent of a clock correction."""

ORDER_KEY = "coalesce(ordered_at, started_at)"

# The caller has the backup lock. Use the wall time `at` unless it would go backwards or tie.
# The result is only an order key, never a date to display or to schedule a backup by.
NEXT_ORDER = f"nullif(greatest(at, (SELECT max({ORDER_KEY}) FROM backup_run) + interval '1 microsecond'), at)"
