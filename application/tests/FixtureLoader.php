<?php

/**
 * Loads the anonymized golden SQL fixture into the configured testing database.
 *
 * Can be called from PHPUnit tests (via DbTestCase) or invoked directly from
 * the CLI before running the test suite:
 *
 *     LV_TEST_DB_NAME=librivox_catalog_test php application/tests/FixtureLoader.php
 */
class FixtureLoader
{
	public const DEFAULT_FIXTURE_PATH = __DIR__ . '/fixtures/golden.sql';

	/**
	 * Load the SQL fixture into the default testing database.
	 *
	 * Refuses to overwrite a database literally named "librivox_catalog" unless
	 * LV_TEST_ALLOW_RESET=1 is set, to avoid accidentally wiping a developer's
	 * localdev database.
	 */
	public static function load(?string $fixturePath = null): void
	{
		$path = $fixturePath ?? self::DEFAULT_FIXTURE_PATH;
		if (!is_file($path)) {
			throw new RuntimeException("Golden fixture not found at: {$path}");
		}

		$dbConfig = self::loadDatabaseConfig();
		$database = $dbConfig['database'];

		if ($database === 'librivox_catalog' && getenv('LV_TEST_ALLOW_RESET') !== '1') {
			throw new RuntimeException(
				'Refusing to reset database "librivox_catalog" (looks like localdev). '
				. 'Set LV_TEST_DB_NAME=librivox_catalog_test (recommended) or '
				. 'LV_TEST_ALLOW_RESET=1 to override.'
			);
		}

		$host = $dbConfig['hostname'] ?? 'localhost';
		$port = (int) ($dbConfig['port'] ?? 3306);
		$user = $dbConfig['username'] ?? '';
		$pass = $dbConfig['password'] ?? '';

		mysqli_report(MYSQLI_REPORT_OFF);
		$mysqli = @new mysqli($host, $user, $pass, $database, $port);
		if ($mysqli->connect_errno) {
			throw new RuntimeException(
				"Failed to connect to test database {$user}@{$host}:{$port}/{$database}: "
				. $mysqli->connect_error
			);
		}

		try {
			$mysqli->set_charset('utf8mb4');
			self::executeSqlFile($mysqli, $path);
		} finally {
			$mysqli->close();
		}
	}

	/**
	 * @return array<string, mixed>
	 */
	private static function loadDatabaseConfig(): array
	{
		if (!defined('BASEPATH')) {
			define('BASEPATH', __DIR__ . '/../../vendor/pocketarc/codeigniter/system/');
		}

		$db = array();
		require __DIR__ . '/../config/testing/database.php';

		if (empty($db['default']) || !is_array($db['default'])) {
			throw new RuntimeException('Invalid testing database configuration.');
		}

		return $db['default'];
	}

	private static function executeSqlFile(mysqli $mysqli, string $path): void
	{
		$handle = fopen($path, 'rb');
		if ($handle === false) {
			throw new RuntimeException("Unable to open fixture file: {$path}");
		}

		$buffer = '';
		$lineNum = 0;

		try {
			while (($line = fgets($handle)) !== false) {
				$lineNum++;
				$trimmed = trim($line);
				if ($trimmed === '' || str_starts_with($trimmed, '--')) {
					continue;
				}

				$buffer .= $line;
				if (str_ends_with($trimmed, ';')) {
					if (!$mysqli->query($buffer)) {
						$snippet = substr(trim($buffer), 0, 120);
						throw new RuntimeException(
							"SQL error near line {$lineNum} ({$snippet}...): {$mysqli->error}"
						);
					}
					$buffer = '';
				}
			}

			if (trim($buffer) !== '') {
				throw new RuntimeException(
					'Unexpected trailing SQL without terminating semicolon in fixture file.'
				);
			}
		} finally {
			fclose($handle);
		}
	}
}

if (
	PHP_SAPI === 'cli'
	&& isset($_SERVER['SCRIPT_FILENAME'])
	&& realpath($_SERVER['SCRIPT_FILENAME']) === __FILE__
) {
	$fixturePath = $argv[1] ?? null;
	try {
		FixtureLoader::load($fixturePath);
		fwrite(STDERR, "Loaded golden fixture successfully.\n");
	} catch (Throwable $e) {
		fwrite(STDERR, 'Error: ' . $e->getMessage() . "\n");
		exit(1);
	}
}
