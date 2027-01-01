# LibriVox Tests

We use [PHPUnit](https://phpunit.de/) (10.5+) with
[ci-phpunit-test](https://github.com/pgee70/ci-phpunit-test/) and an anonymized
"golden subset" database fixture at `application/tests/fixtures/golden.sql`.

## Running tests locally

### Quick start with Docker (no Ansible/localdev required)

Start a throwaway MariaDB container:

```bash
docker run --rm -d --name librivox-test-db \
  -e MARIADB_ROOT_PASSWORD=root \
  -e MARIADB_DATABASE=librivox_catalog_test \
  -e MARIADB_USER=catalog \
  -e MARIADB_PASSWORD=catalog \
  -e TZ=UTC \
  -p 3306:3306 \
  mariadb:11.4
```

Install dependencies, load the golden fixture once, and run PHPUnit:

```bash
composer install
export LV_TEST_DB_HOST=127.0.0.1
export LV_TEST_DB_NAME=librivox_catalog_test
php application/tests/FixtureLoader.php
./vendor/bin/phpunit -c application/tests/
```

### Configuration

`application/tests/Bootstrap.php` sets `ENVIRONMENT` to `testing`, so
CodeIgniter automatically loads `application/config/testing/{config,database,email,iarchive_uploader}.php`.

The database connection can be configured via environment variables:

| Variable | Default |
| --- | --- |
| `LV_TEST_DB_HOST` | `localhost` |
| `LV_TEST_DB_PORT` | `3306` |
| `LV_TEST_DB_USER` | `catalog` |
| `LV_TEST_DB_PASS` | `catalog` |
| `LV_TEST_DB_NAME` | `librivox_catalog` |

To prevent accidentally wiping a developer's localdev database,
`FixtureLoader` refuses to reset a database literally named `librivox_catalog`
unless `LV_TEST_ALLOW_RESET=1` is set.

## Writing tests

- **Read-only tests** (API, catalog pages, RSS, search, validation) should
  extend `TestCase`. They run directly against the pre-loaded golden fixture
  with no per-test reload overhead.
- **Tests that modify the database** should extend `DbTestCase`, which reloads
  `golden.sql` in `tearDown()` so subsequent tests still see clean state.

## Refreshing the golden fixture

`application/tests/fixtures/golden.sql` is extracted from production (read-only,
with `users` scrubbed in memory and transient/PII tables emptied) using:

```bash
python3 tools/extract_test_fixture.py -o application/tests/fixtures/golden.sql
```

When a database migration bumps `$config['migration_version']` in
`application/config/migration.php`, update `EXPECTED_SCHEMA_VERSION` (and any
new tables/columns) in `tools/extract_test_fixture.py` and regenerate
`golden.sql`.

## Coverage

If you want coverage reports, install `php-xdebug` and run:

```bash
XDEBUG_MODE=coverage ./vendor/bin/phpunit -c application/tests/
```

Reports are written to `application/tests/build/coverage`.
