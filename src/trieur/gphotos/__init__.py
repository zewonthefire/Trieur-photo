"""Google Photos safe cleanup: Takeout inventory, matching, backup checks, guarded trash.

This package never imports Qt nor the GUI, and never writes into a local photo
library (missing-photo recovery goes through the sorting engine's executor). The only
destructive action it can take is moving a verified item to the Google Photos trash,
from :mod:`trieur.gphotos.cleanup.runner`, after an approved dry run.
"""
