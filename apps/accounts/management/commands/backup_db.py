import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Creates a timestamped database backup (SQLite online copy + JSON fixture).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--output-dir',
            default=str(Path(settings.BASE_DIR) / 'backups'),
            help='Directory where backups will be stored.',
        )

    def handle(self, *args, **options):
        out_dir = Path(options['output_dir'])
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')

        db_cfg = settings.DATABASES['default']
        if 'sqlite3' in db_cfg['ENGINE']:
            src_path = Path(db_cfg['NAME'])
            if src_path.exists():
                dest_sqlite = out_dir / f'db_backup_{stamp}.sqlite3'
                with sqlite3.connect(src_path) as src_conn, sqlite3.connect(dest_sqlite) as dst_conn:
                    src_conn.backup(dst_conn)
                self.stdout.write(self.style.SUCCESS(f'SQLite backup saved: {dest_sqlite}'))

        dest_json = out_dir / f'crm_dump_{stamp}.json'
        with open(dest_json, 'w', encoding='utf-8') as f:
            call_command(
                'dumpdata',
                '--natural-foreign',
                '--natural-primary',
                '--exclude=contenttypes',
                '--exclude=sessions',
                indent=2,
                stdout=f,
            )
        self.stdout.write(self.style.SUCCESS(f'JSON fixture backup saved: {dest_json}'))
