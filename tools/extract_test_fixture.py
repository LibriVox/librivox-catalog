#!/usr/bin/env python3
"""Extract a small, anonymized "golden subset" SQL fixture from a LibriVox catalog DB.

Designed to be safe to run directly against the production MariaDB/MySQL database:
  - Strictly read-only: opens a READ ONLY transaction with a consistent InnoDB
    snapshot (`START TRANSACTION READ ONLY, WITH CONSISTENT SNAPSHOT`). Never
    modifies the source database.
  - Verifies the database migration version matches EXPECTED_SCHEMA_VERSION and
    that the exact set of tables/views and `users` columns matches what this
    script expects, failing loudly if the schema has drifted.
  - Scrubs all PII from `users` in memory (matching librivox-ansible's
    tools/dbscrub.py) and omits rows from session/login/form tables.
  - Uses `MySQLdb` (python3-mysqldb, installed on production) with a fallback
    to `pymysql`, and requires no extra third-party packages (e.g. bcrypt).

Example usage on production:
    python3 tools/extract_test_fixture.py -o application/tests/fixtures/golden.sql
"""

import argparse
import datetime
import decimal
import os
import re
import sys


# Must match application/config/migration.php ($config['migration_version']).
# If a new migration is added, review whether this extractor needs updating
# (new tables, new PII columns on `users`, etc.) before bumping this number.
EXPECTED_SCHEMA_VERSION = 5

DEFAULT_CI_DATABASE_CONFIG = (
    '/librivox/www/librivox.org/catalog/application/config/database.php'
)

# Deterministic bcrypt hash of 'librivox' (same password localdev uses, and
# constant so re-running the extractor produces clean git diffs).
SCRUBBED_PASSWORD_HASH = (
    '$2b$12$NDJWVyFvVyh2T6cYuyIMXuoz1vbHOHGlG8S1FaDtvtAxMoP6qH/pO'
)

# Every column expected on `users`. If a future migration adds a column to
# `users`, the extractor refuses to run rather than risk leaking unscrubbed PII.
EXPECTED_USER_COLUMNS = frozenset({
    'id',
    'ip_address',
    'username',
    'password',
    'email',
    'activation_selector',
    'activation_code',
    'forgotten_password_selector',
    'forgotten_password_code',
    'forgotten_password_time',
    'remember_selector',
    'remember_code',
    'created_on',
    'last_login',
    'active',
    'max_projects',
    'agreement',
    'display_name',
    'forum_name',
    'website',
})

# Static reference / metadata tables dumped in full (no PII).
FULL_DUMP_TABLES = (
    'migrations',
    'languages',
    'genres',
    'roles',
    'categories',
)

# Tables whose schema is dumped with ZERO rows (transient, PII, or unused).
SCHEMA_ONLY_TABLES = (
    'ci_sessions',
    'login_attempts',
    'form_generators',
    'form_generators_authors',
    'feeds',
    'files',
    'readers',
)

# Tables extracted as a curated subset following relationships from
# projects + authors.
SUBSET_TABLES = (
    'projects',
    'projects_extra_coverart',
    'project_urls',
    'project_categories',
    'project_genres',
    'project_keywords',
    'keywords',
    'group_projects',
    'groups',
    'sections',
    'section_readers',
    'section_status_count',
    'project_authors',
    'authors',
    'author_pseudonyms',
    'search_table',
    'statistics',
    'users',
    'users_groups',
)

EXPECTED_VIEWS = (
    'project_readers',
)

EXPECTED_BASE_TABLES = frozenset(
    FULL_DUMP_TABLES + SCHEMA_ONLY_TABLES + SUBSET_TABLES
)

# Feed_test.php currently tests default pagination (limit=50 -> projects #52..#132)
# and offset pagination (offset=50, limit=100 -> projects #133..#238, excluding #239).
# Including all projects with id <= 239 lets Feed_test.php pass unmodified.
# Set to 0 (or pass --no-pagination-range) if Feed_test.php is updated to use
# smaller pagination windows.
DEFAULT_INCLUDE_PROJECTS_UP_TO_ID = 239

# Curated projects covering existing tests + diverse LibriVox edge cases:
#   - Feed_test.php, Page_test.php, Rss_test.php, PR #248 coverart
#   - Solo, group, multilingual compilation, translators, pseudonyms, extra coverart
CURATED_PROJECT_IDS = {
    47: 'Lowest-numbered project (Feed_test limit=500 / exclusion checks)',
    52: 'Early project with coverart (Feed_test / PR #248 coverart)',
    86: 'Jane Austen #1 (Feed_test sort/limit/offset)',
    219: 'Jane Austen #2 (Feed_test sort/limit/offset)',
    253: 'Jane Austen #3 (Feed_test sort/limit/offset)',
    254: 'Jane Austen #4 (ensures sort_order=desc&limit=5 excludes id 86)',
    305: 'Grouped project (group_projects / groups coverage)',
    387: 'Jane Austen #5 (ensures sort_order=desc&limit=5 excludes id 86)',
    608: 'Maurice Leblanc - Extraordinary Adventures of Arsene Lupin (Feed_test)',
    708: 'Feed_test since= parameter',
    1545: 'Project with projects_extra_coverart rows',
    2212: 'Maurice Leblanc - French (Feed_test + Rss_test)',
    2306: 'Feed_test since= boundary (date_catalog 2022-01-26)',
    2462: 'Puisi dari Indonesia - 3-letter lang code "mul" (Rss_test)',
    2496: 'Feed_test since= parameter',
    2615: 'Maurice Leblanc - Eight Strokes of the Clock (Feed_test)',
    2652: 'Feed_test since= parameter',
    4246: 'Feed_test since= exclusion check',
    8604: 'Leblanc + translator 6493 (Feed_test)',
    10389: '"Boy" The Wandering Dog - quotes in title/desc (Feed/Page/Rss)',
    10527: 'Maurice Leblanc - Les confidences d\'Arsene Lupin (Feed_test)',
    16769: 'Maurice Leblanc - L\'Aiguille creuse (Feed_test)',
    17113: 'Maurice Leblanc - owns section 550512 (Feed_test)',
    17784: 'Multilingual Short Works Collection 032 - compilation + coverart (Feed_test)',
    18468: 'Jane Austen #6 (ensures sort_order=desc&limit=5 excludes id 86)',
    19058: 'The Doctor\'s Red Lamp - title_prefix + apostrophe (Feed/Page/Rss)',
    19167: 'Dust of the Desert (localdev website-healthcheck target)',
    19508: 'Jane Austen #7 (Feed_test sort_order=desc)',
    19663: 'Jane Austen #8 (Feed_test sort_order=desc)',
}

# Curated authors for Public_ajax_test.php (both expected matches AND
# not_expected authors so negative assertions genuinely test filtering).
CURATED_AUTHOR_IDS = {
    9: 'Mark Twain (pseudonym: Samuel L. Clemens)',
    354: 'George Washington',
    527: 'George Washington Cable',
    1555: 'John Stevens Cabot Abbott (not_expected for jo + ith)',
    1946: 'Sam Walter Foss',
    1953: 'George W. Bagby (not_expected for george washington)',
    2232: 'Captain John Smith (explorer)',
    2704: 'John Ackworth / Rev. Frederick Robert Smith (not_expected mixed match)',
    2913: 'Adolphus W. Greely (not_expected for george washington)',
    3262: 'Jakob Wassermann',
    3597: 'Booker T. Washington',
    3623: 'H. H. Asquith (not_expected for jo + ith)',
    4323: 'United States Supreme Court (last-name-only author)',
    8298: 'Walter Conrad Arensberg',
    10322: 'Wolfgang Sartorius von Waltershausen (not_expected for first_name=walter)',
    10345: 'Walter Flex',
    10704: 'Catharine Marguerite Beauchamp Washington (not_expected)',
    12690: 'Washington Allston (not_expected for george washington)',
    12799: 'E. Walter Walters (first-and-last match)',
    13431: 'Johann Philipp Lorenz Withof',
    14272: 'George Washington Carver',
    14674: 'George Frederick Abbott (not_expected for george washington)',
    15296: 'Lemuel K. Washburn',
    15644: 'Stepan Rudanskyj (not_expected for last_name=was)',
    16131: 'George Washburn Smalley (not_expected for last_name=was)',
    16215: 'John Arrowsmith (scholar)',
    16399: 'George Washington Bethune',
    17326: 'Walter R. Brooks',
}

# Deterministic ORDER BY clause per table so re-runs produce clean git diffs.
TABLE_ORDER_BY = {
    'migrations': 'version',
    'languages': 'id',
    'genres': 'id',
    'roles': 'id',
    'categories': 'id',
    'projects': 'id',
    'projects_extra_coverart': 'id',
    'project_urls': 'id',
    'project_categories': 'category_id, project_id',
    'project_genres': 'project_id, genre_id',
    'project_keywords': 'project_id, keyword_id',
    'keywords': 'id',
    'group_projects': 'group_id, project_id',
    'groups': 'id',
    'sections': 'id',
    'section_readers': 'reader_id, section_id',
    'section_status_count': 'project_id, status',
    'project_authors': 'project_id, author_id, type',
    'authors': 'id',
    'author_pseudonyms': 'id',
    'search_table': 'id',
    'statistics': 'id',
    'users': 'id',
    'users_groups': 'id',
}

# Batch size for IN (...) queries and multi-row INSERT statements.
IN_CLAUSE_BATCH_SIZE = 500
INSERT_BATCH_SIZE = 200


class SchemaMismatchError(RuntimeError):
    """Raised when the live DB schema does not match what this extractor expects."""


def parse_ci_database_config(config_path):
    """Extract default DB credentials from CodeIgniter's database.php.

    Supports both CI3 array syntax:
        $db['default'] = array('username' => '...', ...);
    and legacy CI2 syntax:
        $db['default']['username'] = '...';
    """
    with open(config_path, 'r', encoding='utf-8') as f:
        conf = f.read()

    creds = {}

    # Try CI3 `$db['default'] = array(...)` or `[...]` block first.
    block_match = re.search(
        r"\$db\['default'\]\s*=\s*(?:array\s*\(|\[)(.*?)(?:\)|\])\s*;",
        conf,
        re.DOTALL,
    )
    if block_match:
        block = block_match.group(1)
        for key in ('hostname', 'username', 'password', 'database'):
            m = re.search(
                r"['\"]" + key + r"['\"]\s*=>\s*(['\"])((?:\\.|(?!\1).)*)\1",
                block,
            )
            if m:
                creds[key] = m.group(2)

    # Fall back to legacy `$db['default']['key'] = 'value';` syntax.
    for key in ('hostname', 'username', 'password', 'database'):
        if key not in creds:
            m = re.search(
                r"\$db\['default'\]\['" + key + r"'\]\s*=\s*(['\"])((?:\\.|(?!\1).)*)\1",
                conf,
            )
            if m:
                creds[key] = m.group(2)

    return creds


def connect_db(host=None, port=None, unix_socket=None, user=None, password=None, database=None):
    """Connect to MariaDB/MySQL using MySQLdb (preferred on prod) or pymysql."""
    kwargs = {
        'user': user,
        'password': password,
        'database': database,
        'charset': 'utf8mb4',
        'autocommit': False,
    }
    if unix_socket:
        kwargs['unix_socket'] = unix_socket
    elif host:
        kwargs['host'] = host
    if port is not None:
        kwargs['port'] = port

    try:
        import MySQLdb
        import MySQLdb.cursors

        mysqldb_kwargs = dict(kwargs)
        mysqldb_kwargs['passwd'] = mysqldb_kwargs.pop('password')
        mysqldb_kwargs['db'] = mysqldb_kwargs.pop('database')
        mysqldb_kwargs['cursorclass'] = MySQLdb.cursors.DictCursor
        return MySQLdb.connect(**mysqldb_kwargs)
    except ImportError:
        pass

    try:
        import pymysql
        import pymysql.cursors

        pymysql_kwargs = dict(kwargs)
        pymysql_kwargs['cursorclass'] = pymysql.cursors.DictCursor
        return pymysql.connect(**pymysql_kwargs)
    except ImportError as exc:
        raise RuntimeError(
            'Neither MySQLdb (python3-mysqldb) nor pymysql is installed.'
        ) from exc


def begin_readonly_snapshot(cursor):
    """Enforce a database-level read-only, point-in-time consistent snapshot."""
    cursor.execute('SET SESSION TRANSACTION READ ONLY')
    cursor.execute('START TRANSACTION READ ONLY, WITH CONSISTENT SNAPSHOT')


def verify_schema(cursor, allow_schema_mismatch=False):
    """Verify migration version, table/view inventory, and `users` columns."""
    cursor.execute('SHOW FULL TABLES')
    raw_tables = cursor.fetchall()

    base_tables = set()
    views = set()
    for row in raw_tables:
        vals = list(row.values())
        name, table_type = vals[0], vals[1]
        if table_type == 'VIEW':
            views.add(name)
        else:
            base_tables.add(name)

    errors = []

    if 'migrations' not in base_tables:
        errors.append(
            f'Table `migrations` does not exist '
            f'(expected schema version {EXPECTED_SCHEMA_VERSION}). '
            f'Run migrations first or pass --allow-schema-mismatch.'
        )
    else:
        cursor.execute('SELECT version FROM `migrations`')
        rows = cursor.fetchall()
        if len(rows) != 1:
            errors.append(
                f'Expected 1 row in `migrations`, found {len(rows)}.'
            )
        else:
            actual_version = int(rows[0]['version'])
            if actual_version != EXPECTED_SCHEMA_VERSION:
                errors.append(
                    f'Database schema version is {actual_version}, but this '
                    f'extractor expects version {EXPECTED_SCHEMA_VERSION}. '
                    f'Review schema changes and update tools/extract_test_fixture.py.'
                )

    unexpected_tables = sorted(base_tables - EXPECTED_BASE_TABLES)
    missing_tables = sorted(EXPECTED_BASE_TABLES - base_tables)
    if unexpected_tables:
        errors.append(
            f'Unexpected tables in database (classify them in the extractor): '
            f'{", ".join(unexpected_tables)}'
        )
    if missing_tables:
        errors.append(
            f'Expected tables missing from database: '
            f'{", ".join(missing_tables)}'
        )

    unexpected_views = sorted(views - set(EXPECTED_VIEWS))
    missing_views = sorted(set(EXPECTED_VIEWS) - views)
    if unexpected_views:
        errors.append(f'Unexpected views in database: {", ".join(unexpected_views)}')
    if missing_views:
        errors.append(f'Expected views missing from database: {", ".join(missing_views)}')

    if 'users' in base_tables:
        cursor.execute('SHOW COLUMNS FROM `users`')
        actual_user_cols = {row['Field'] for row in cursor.fetchall()}
        extra_user_cols = sorted(actual_user_cols - EXPECTED_USER_COLUMNS)
        missing_user_cols = sorted(EXPECTED_USER_COLUMNS - actual_user_cols)
        if extra_user_cols or missing_user_cols:
            # Always refuse to run if `users` columns changed—risk of PII leak!
            msg = (
                f'`users` table columns changed! '
                f'extra={extra_user_cols}, missing={missing_user_cols}. '
                f'Update EXPECTED_USER_COLUMNS and scrub_user_row() before running.'
            )
            raise SchemaMismatchError(msg)

    if errors:
        message = 'Schema verification failed:\n  - ' + '\n  - '.join(errors)
        if allow_schema_mismatch:
            print(f'WARNING: {message}', file=sys.stderr)
        else:
            raise SchemaMismatchError(message)

    return base_tables, views


def scrub_user_row(row):
    """Return a copy of a `users` row with all personal info scrubbed in memory.

    Mirrors librivox-ansible/tools/dbscrub.py.
    """
    if set(row.keys()) != EXPECTED_USER_COLUMNS:
        raise SchemaMismatchError(
            f'Unexpected columns in user row: '
            f'{sorted(set(row.keys()) ^ EXPECTED_USER_COLUMNS)}'
        )

    uid = row['id']
    username = 'administrator' if row['username'] == 'administrator' else f'librivoxer_{uid}'

    return {
        'id': uid,
        'ip_address': '127.0.0.1',
        'username': username,
        'password': SCRUBBED_PASSWORD_HASH,
        'email': f'librivoxer_{uid}@example.com',
        'activation_selector': None,
        'activation_code': None,
        'forgotten_password_selector': None,
        'forgotten_password_code': None,
        'forgotten_password_time': None,
        'remember_selector': None,
        'remember_code': None,
        'created_on': 0,
        'last_login': None,
        'active': 1,
        'max_projects': 0,
        'agreement': 1,
        'display_name': f'LibriVoxer {uid}',
        'forum_name': None,
        'website': None,
    }


def format_sql_literal(value):
    """Serialize a Python DB value into a deterministic MariaDB/MySQL SQL literal."""
    if value is None:
        return 'NULL'
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, (int, decimal.Decimal)):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        return "''" if not raw else '0x' + raw.hex()
    if isinstance(value, datetime.datetime):
        return f"'{value.strftime('%Y-%m-%d %H:%M:%S')}'"
    if isinstance(value, datetime.date):
        return f"'{value.strftime('%Y-%m-%d')}'"
    if isinstance(value, datetime.timedelta):
        total_seconds = int(value.total_seconds())
        sign = '-' if total_seconds < 0 else ''
        total_seconds = abs(total_seconds)
        hours, rem = divmod(total_seconds, 3600)
        minutes, seconds = divmod(rem, 60)
        return f"'{sign}{hours:02d}:{minutes:02d}:{seconds:02d}'"
    if isinstance(value, datetime.time):
        return f"'{value.strftime('%H:%M:%S')}'"

    text = str(value)
    escaped = (
        text.replace('\\', '\\\\')
        .replace("'", "\\'")
        .replace('\0', '\\0')
        .replace('\n', '\\n')
        .replace('\r', '\\r')
        .replace('\x1a', '\\Z')
    )
    return f"'{escaped}'"


def normalize_create_table(ddl):
    """Strip volatile AUTO_INCREMENT=N from CREATE TABLE for clean diffs."""
    return re.sub(r'\s+AUTO_INCREMENT=\d+\b', '', ddl)


def normalize_create_view(ddl):
    """Strip DEFINER / SQL SECURITY from CREATE VIEW so any DB user can import it."""
    ddl = re.sub(
        r'^CREATE\s+(?:ALGORITHM=\w+\s+)?DEFINER=`[^`]+`@`[^`]+`\s+'
        r'(?:SQL SECURITY (?:DEFINER|INVOKER)\s+)?VIEW\b',
        'CREATE VIEW',
        ddl,
        flags=re.IGNORECASE,
    )
    return ddl


def fetch_in_batches(cursor, table, column, values, order_by=None):
    """Fetch rows matching `column IN (values)` in batches to avoid huge queries."""
    sorted_vals = sorted(set(values))
    if not sorted_vals:
        return []

    rows = []
    for i in range(0, len(sorted_vals), IN_CLAUSE_BATCH_SIZE):
        batch = sorted_vals[i : i + IN_CLAUSE_BATCH_SIZE]
        placeholders = ', '.join(['%s'] * len(batch))
        sql = f'SELECT * FROM `{table}` WHERE `{column}` IN ({placeholders})'
        cursor.execute(sql, batch)
        rows.extend(cursor.fetchall())

    if order_by:
        order_cols = [col.strip() for col in order_by.split(',')]
        rows.sort(key=lambda r: tuple(
            (r[c] is None, r[c]) for c in order_cols
        ))
    return rows


def collect_subset_data(cursor, project_ids, author_ids, include_up_to_id):
    """Query the DB (read-only) and return `{table_name: [row_dicts]}` for all tables."""
    data = {}

    # 1. Full static / reference tables
    for table in FULL_DUMP_TABLES:
        order_clause = f' ORDER BY {TABLE_ORDER_BY[table]}' if table in TABLE_ORDER_BY else ''
        cursor.execute(f'SELECT * FROM `{table}`{order_clause}')
        data[table] = list(cursor.fetchall())

    # 2. Target projects (curated + optional low-ID pagination range)
    target_project_ids = set(project_ids)
    if include_up_to_id > 0:
        cursor.execute('SELECT id FROM `projects` WHERE id <= %s', (include_up_to_id,))
        target_project_ids.update(row['id'] for row in cursor.fetchall())

    data['projects'] = fetch_in_batches(
        cursor, 'projects', 'id', target_project_ids, TABLE_ORDER_BY['projects']
    )
    found_project_ids = {row['id'] for row in data['projects']}

    missing_curated = sorted(set(project_ids) - found_project_ids)
    if missing_curated:
        print(
            f'WARNING: Curated project IDs not found in DB: {missing_curated}',
            file=sys.stderr,
        )

    # 3. Direct project child tables
    for table in (
        'projects_extra_coverart',
        'project_urls',
        'project_categories',
        'project_genres',
        'project_keywords',
        'group_projects',
        'sections',
        'section_status_count',
        'project_authors',
    ):
        data[table] = fetch_in_batches(
            cursor, table, 'project_id', found_project_ids, TABLE_ORDER_BY[table]
        )

    # 4. Second-hop lookups from project children
    keyword_ids = {row['keyword_id'] for row in data['project_keywords']}
    data['keywords'] = fetch_in_batches(
        cursor, 'keywords', 'id', keyword_ids, TABLE_ORDER_BY['keywords']
    )

    group_ids = {row['group_id'] for row in data['group_projects']}
    data['groups'] = fetch_in_batches(
        cursor, 'groups', 'id', group_ids, TABLE_ORDER_BY['groups']
    )

    section_ids = {row['id'] for row in data['sections']}
    data['section_readers'] = fetch_in_batches(
        cursor, 'section_readers', 'section_id', section_ids, TABLE_ORDER_BY['section_readers']
    )

    # 5. Authors (curated + project_authors + compilation section authors + linked_to)
    target_author_ids = set(author_ids)
    target_author_ids.update(row['author_id'] for row in data['project_authors'])
    target_author_ids.update(
        row['author_id'] for row in data['sections'] if row['author_id']
    )

    authors_rows = fetch_in_batches(
        cursor, 'authors', 'id', target_author_ids, TABLE_ORDER_BY['authors']
    )
    linked_ids = {
        row['linked_to'] for row in authors_rows if row.get('linked_to')
    } - {row['id'] for row in authors_rows}
    if linked_ids:
        authors_rows.extend(
            fetch_in_batches(cursor, 'authors', 'id', linked_ids)
        )
        authors_rows.sort(key=lambda r: r['id'])

    data['authors'] = authors_rows
    found_author_ids = {row['id'] for row in data['authors']}

    missing_authors = sorted(set(author_ids) - found_author_ids)
    if missing_authors:
        print(
            f'WARNING: Curated author IDs not found in DB: {missing_authors}',
            file=sys.stderr,
        )

    data['author_pseudonyms'] = fetch_in_batches(
        cursor, 'author_pseudonyms', 'author_id', found_author_ids,
        TABLE_ORDER_BY['author_pseudonyms'],
    )

    # 6. search_table rows matching selected projects/groups/compilation sections
    search_rows_by_id = {}
    if found_project_ids:
        for source_table in ('projects', 'sections'):
            for i in range(0, len(found_project_ids), IN_CLAUSE_BATCH_SIZE):
                batch = sorted(found_project_ids)[i : i + IN_CLAUSE_BATCH_SIZE]
                placeholders = ', '.join(['%s'] * len(batch))
                cursor.execute(
                    f'SELECT * FROM `search_table` '
                    f'WHERE `source_table` = %s AND `source_id` IN ({placeholders})',
                    [source_table] + batch,
                )
                for row in cursor.fetchall():
                    search_rows_by_id[row['id']] = row
    if group_ids:
        for i in range(0, len(group_ids), IN_CLAUSE_BATCH_SIZE):
            batch = sorted(group_ids)[i : i + IN_CLAUSE_BATCH_SIZE]
            placeholders = ', '.join(['%s'] * len(batch))
            cursor.execute(
                f'SELECT * FROM `search_table` '
                f"WHERE `source_table` = 'groups' AND `source_id` IN ({placeholders})",
                batch,
            )
            for row in cursor.fetchall():
                search_rows_by_id[row['id']] = row
    data['search_table'] = [
        search_rows_by_id[k] for k in sorted(search_rows_by_id)
    ]

    # 7. Latest single statistics row (so /api/feed/statistics works)
    cursor.execute('SELECT * FROM `statistics` ORDER BY updated DESC, id DESC LIMIT 1')
    data['statistics'] = list(cursor.fetchall())

    # 8. Users (referenced volunteers + readers + administrator), SCRUBBED in memory
    target_user_ids = set()
    for proj in data['projects']:
        for col in ('person_bc_id', 'person_altbc_id', 'person_mc_id', 'person_pl_id'):
            if proj.get(col):
                target_user_ids.add(proj[col])
    target_user_ids.update(row['reader_id'] for row in data['section_readers'])

    cursor.execute("SELECT id FROM `users` WHERE username = 'administrator'")
    for row in cursor.fetchall():
        target_user_ids.add(row['id'])

    raw_users = fetch_in_batches(
        cursor, 'users', 'id', target_user_ids, TABLE_ORDER_BY['users']
    )
    data['users'] = [scrub_user_row(u) for u in raw_users]
    found_user_ids = {row['id'] for row in data['users']}

    data['users_groups'] = fetch_in_batches(
        cursor, 'users_groups', 'user_id', found_user_ids, TABLE_ORDER_BY['users_groups']
    )

    return data


def write_sql_fixture(out, cursor, base_tables, views, data):
    """Write the complete schema + anonymized subset SQL fixture to `out`."""
    out.write('-- LibriVox Catalog Golden Test Fixture\n')
    out.write(f'-- Expected schema version: {EXPECTED_SCHEMA_VERSION}\n')
    out.write('-- Generated by tools/extract_test_fixture.py (anonymized)\n\n')
    out.write('SET NAMES utf8mb4;\n')
    out.write('SET FOREIGN_KEY_CHECKS = 0;\n')
    out.write("SET SQL_MODE = 'NO_AUTO_VALUE_ON_ZERO';\n\n")

    # Drop views first, then tables.
    for view in sorted(views):
        out.write(f'DROP VIEW IF EXISTS `{view}`;\n')
    out.write('\n')

    # Emit tables in deterministic alphabetical order.
    for table in sorted(base_tables):
        cursor.execute(f'SHOW CREATE TABLE `{table}`')
        row = cursor.fetchone()
        create_ddl = normalize_create_table(row['Create Table'])

        out.write(f'-- Table: `{table}`\n')
        out.write(f'DROP TABLE IF EXISTS `{table}`;\n')
        out.write(f'{create_ddl};\n')

        rows = data.get(table, [])
        if rows:
            columns = list(rows[0].keys())
            col_list = ', '.join(f'`{c}`' for c in columns)
            for i in range(0, len(rows), INSERT_BATCH_SIZE):
                batch = rows[i : i + INSERT_BATCH_SIZE]
                out.write(f'INSERT INTO `{table}` ({col_list}) VALUES\n')
                value_lines = []
                for r in batch:
                    vals = ', '.join(format_sql_literal(r[c]) for c in columns)
                    value_lines.append(f'  ({vals})')
                out.write(',\n'.join(value_lines) + ';\n')
        out.write('\n')

    # Emit views after all tables exist.
    for view in sorted(views):
        cursor.execute(f'SHOW CREATE VIEW `{view}`')
        row = cursor.fetchone()
        create_view_ddl = normalize_create_view(row['Create View'])
        out.write(f'-- View: `{view}`\n')
        out.write(f'{create_view_ddl};\n\n')

    out.write('SET FOREIGN_KEY_CHECKS = 1;\n')


def build_arg_parser():
    parser = argparse.ArgumentParser(
        description=(
            'Extract a small, anonymized golden test fixture from a LibriVox '
            'catalog database (strictly read-only).'
        )
    )
    parser.add_argument(
        '-o', '--output',
        default='-',
        help='Output SQL file path (default: stdout).',
    )
    parser.add_argument(
        '--config',
        default=DEFAULT_CI_DATABASE_CONFIG,
        help=(
            f'Path to CodeIgniter database.php for default credentials '
            f'(default: {DEFAULT_CI_DATABASE_CONFIG}).'
        ),
    )
    parser.add_argument('-H', '--host', help='MySQL/MariaDB host.')
    parser.add_argument('-P', '--port', type=int, help='MySQL/MariaDB port.')
    parser.add_argument('--socket', dest='unix_socket', help='Unix socket path.')
    parser.add_argument('-u', '--user', help='MySQL/MariaDB username.')
    parser.add_argument('-p', '--password', help='MySQL/MariaDB password.')
    parser.add_argument('-d', '--database', help='MySQL/MariaDB database name.')
    parser.add_argument(
        '--extra-project',
        dest='extra_projects',
        type=int,
        action='append',
        default=[],
        help='Additional project ID to include (may be repeated).',
    )
    parser.add_argument(
        '--extra-author',
        dest='extra_authors',
        type=int,
        action='append',
        default=[],
        help='Additional author ID to include (may be repeated).',
    )
    parser.add_argument(
        '--include-projects-up-to',
        type=int,
        default=DEFAULT_INCLUDE_PROJECTS_UP_TO_ID,
        help=(
            f'Include all projects with id <= N for pagination tests '
            f'(default: {DEFAULT_INCLUDE_PROJECTS_UP_TO_ID}; set to 0 to disable).'
        ),
    )
    parser.add_argument(
        '--allow-schema-mismatch',
        action='store_true',
        help=(
            'Warn instead of failing on migration version or table-list '
            'mismatches. Never bypasses the `users` PII column check.'
        ),
    )
    return parser


def main(argv=None):
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    creds = {}
    if not (args.user and args.password is not None and args.database):
        if os.path.exists(args.config):
            creds = parse_ci_database_config(args.config)

    host = args.host or creds.get('hostname')
    user = args.user or creds.get('username')
    password = args.password if args.password is not None else creds.get('password', '')
    database = args.database or creds.get('database')

    if not user or not database:
        parser.error(
            'Database credentials required: pass -u/-p/-d or point --config '
            'at a valid CodeIgniter database.php.'
        )

    conn = connect_db(
        host=host,
        port=args.port,
        unix_socket=args.unix_socket,
        user=user,
        password=password,
        database=database,
    )
    try:
        with conn.cursor() as cursor:
            begin_readonly_snapshot(cursor)
            base_tables, views = verify_schema(
                cursor, allow_schema_mismatch=args.allow_schema_mismatch
            )

            project_ids = set(CURATED_PROJECT_IDS.keys()) | set(args.extra_projects)
            author_ids = set(CURATED_AUTHOR_IDS.keys()) | set(args.extra_authors)

            data = collect_subset_data(
                cursor,
                project_ids=project_ids,
                author_ids=author_ids,
                include_up_to_id=args.include_projects_up_to,
            )

            if args.output == '-':
                write_sql_fixture(sys.stdout, cursor, base_tables, views, data)
            else:
                os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
                with open(args.output, 'w', encoding='utf-8') as f:
                    write_sql_fixture(f, cursor, base_tables, views, data)

            # Summary to stderr so stdout stays clean SQL when piping.
            total_rows = sum(len(rows) for rows in data.values())
            print(
                f'Extracted {total_rows} rows across {len(base_tables)} tables '
                f'({len(data["projects"])} projects, {len(data["sections"])} sections, '
                f'{len(data["authors"])} authors, {len(data["users"])} scrubbed users).',
                file=sys.stderr,
            )
    finally:
        conn.rollback()
        conn.close()

    return 0


if __name__ == '__main__':
    sys.exit(main())
