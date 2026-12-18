"""Health's checks, one file per area. Each file registers its own checks with `@check(id, area, level)`
(health/registry.py); the runner imports every file here, so a new file needs nothing else."""
