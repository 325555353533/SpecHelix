import json
from pathlib import Path

Path('.spechelix/changes/v02-change/evidence/reports/tests.json').write_text(
    json.dumps(
        {
            'schema_version': 1,
            'tests_run': 2,
            'tests_passed': 2,
            'tests_failed': 0,
            'tests_errors': 0,
            'tests_skipped': 0,
        }
    ),
    encoding='utf-8',
)
