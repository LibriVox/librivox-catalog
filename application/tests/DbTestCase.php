<?php

require_once __DIR__ . '/FixtureLoader.php';

/**
 * Base test case for tests that mutate the database.
 *
 * Read-only functional tests can extend TestCase directly and run against the
 * pre-loaded golden fixture with zero per-test reset overhead. Extend
 * DbTestCase when a test writes to the database so the golden fixture is
 * restored afterward.
 */
class DbTestCase extends TestCase
{
	protected function tearDown(): void
	{
		parent::tearDown();
		self::loadGoldenFixture();
	}

	protected static function loadGoldenFixture(): void
	{
		FixtureLoader::load();
	}
}
