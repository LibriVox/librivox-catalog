<?php defined('BASEPATH') OR exit('No direct script access allowed');

/**
 * Workaround for pgee70/ci-phpunit-test's replacing/core/Loader.php missing
 * #[AllowDynamicProperties] (unlike pocketarc/codeigniter's real CI_Loader).
 * CI_Loader::_ci_load() copies controller properties onto $this so views can
 * access them, which triggers a PHP 8.2+ dynamic-property deprecation under
 * CIPHPUnitTestCase::enableStrictErrorCheck().
 *
 * This shim can be removed once #[AllowDynamicProperties] is added upstream in
 * pgee70/ci-phpunit-test.
 */
#[\AllowDynamicProperties]
class MY_Loader extends CI_Loader {}
