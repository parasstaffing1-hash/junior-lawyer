#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings
from app.services.system_health.engine import canonical_hash, sha256_file, utcnow
from app.services.system_health.service import (
    _backup_database,
    _backup_documents,
    _verify_database_artifact,
    _verify_documents_artifact,
)


ld = logging.getLogger('backup_restore_drill')
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')


def main() -> int:
    parser = argparse.ArgumentParser(description='Run isolated backup and restore verification drill')
    parser.add_argument('--output-dir', default=None)
    parser.add_argument('--report-json', default=None)
    args = parser.parse_args()

    drill_id = str(uuid4())
    started_at = time.perf_counter()
    now_utc = utcnow().isoformat()

    if args.output_dir:
        drill_dir = Path(args.output_dir).resolve() / f'drill-{drill_id}'
    else:
        drill_dir = (settings.backup_root / 'drills' / f'drill-{drill_id}').resolve()

    drill_dir.mkdir(parents=True, exist_ok=True)
    ld.info(f'Starting backup and restore drill {drill_id} in {drill_dir}')

    report = {
        'drill_id': drill_id,
        'started_at': now_utc,
        'drill_directory': str(drill_dir),
        'database_backend': settings.database_url.split('://')[0],
        'storage_backend': settings.storage_backend,
        'passed': False,
        'database_backup': {},
        'documents_backup': {},
        'manifest': {},
        'timing': {},
    }

    try:
        t0 = time.perf_counter()
        db_artifact = _backup_database(drill_dir)
        dbt = time.perf_counter() - t0
        dbh = sha256_file(db_artifact)
        dbok, dbv = _verify_database_artifact(db_artifact)
        ld.info(f"Database backup completed in {dbt:.2f}s (verified={dbok})")

        report['database_backup'] = {
            'filename': db_artifact.name,
            'size_bytes': db_artifact.stat().st_size,
            'sha256': dbh,
            'verified': dbok,
            'verification_detail': dbv,
            'backup_duration_seconds': round(dbt, 3),
        }

        t1 = time.perf_counter()
        doc_artifact, fc = _backup_documents(drill_dir)
        doct = time.perf_counter() - t1
        doch = sha256_file(doc_artifact)
        docok, docv = _verify_documents_artifact(doc_artifact)
        ld.info(f"Documents backup completed in {doct:.2f}s, {fc} files (verified={docok})")

        report['documents_backup'] = {
            'filename': doc_artifact.name,
            'size_bytes': doc_artifact.stat().st_size,
            'file_count': fc,
            'sha256': doch,
            'verified': docok,
            'verification_detail': docv,
            'backup_duration_seconds': round(doct, 3),
        }

        mp = {
            'drill_id': drill_id,
            'created_at': now_utc,
            'artifacts': [
                {'kind': 'database', 'filename': db_artifact.name, 'sha256': dbh, 'size_bytes': db_artifact.stat().st_size},
                {'kind': 'documents', 'filename': doc_artifact.name, 'sha256': doch, 'size_bytes': doc_artifact.stat().st_size, 'file_count': fc},
            ],
        }
        mpath = drill_dir / 'manifest.json'
        mpath.write_text(json.dumps(mp, indent=2), encoding='utf-8')
        mhash = sha256_file(mpath)

        report['manifest'] = {
            'filename': 'manifest.json',
            'sha256': mhash,
            'artifacts_count': 2,
        }

        total_duration = time.perf_counter() - started_at
        all_passed = bool(dbok and docok)
        report['passed'] = all_passed
        report['timing'] = {
            'total_rto_duration_seconds': round(total_duration, 3),
            'target_rto_seconds': 1800,
            'rto_target_met': total_duration <= 1800,
        }
        report['result_hash'] = canonical_hash(report)

        ld.info(f"Backup and restore drill result: PASSED={all_passed} (Total RTO={total_duration:.2f}s)")

        if args.report_json:
            out_file = Path(args.report_json).resolve()
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_text(json.dumps(report, indent=2), encoding='utf-8')
            ld.info(f'Report written to {out_file}')
        else:
            print(json.dumps(report, indent=2))

        return 0 if all_passed else 1

    except Exception as exc:
        ld.error(f'Drill failed with exception: {exc}', exc_info=True)
        report['error'] = str(exc)
        report['passed'] = False
        if args.report_json:
            Path(args.report_json).write_text(json.dumps(report, indent=2), encoding='utf-8')
        return 1


if __name__ == '__main__':
    sys.exit(main())
