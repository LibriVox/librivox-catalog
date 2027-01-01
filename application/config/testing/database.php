<?php  if ( ! defined('BASEPATH')) exit('No direct script access allowed');

/*
|--------------------------------------------------------------------------
| Testing Database Configuration
|--------------------------------------------------------------------------
|
| Loaded automatically when ENVIRONMENT === 'testing' (set by
| application/tests/Bootstrap.php).
|
| Override connection settings via LV_TEST_DB_* environment variables when
| running against an isolated test database (e.g. in CI or local Docker).
| Defaults match the localdev MariaDB setup so existing localdev runs work
| without extra configuration.
|
*/

$active_group = 'default';
$query_builder = TRUE;

$lv_db_host = getenv('LV_TEST_DB_HOST') ?: 'localhost';
$lv_db_port = (int) (getenv('LV_TEST_DB_PORT') ?: 3306);
$lv_db_user = getenv('LV_TEST_DB_USER') ?: 'catalog';
$lv_db_pass = getenv('LV_TEST_DB_PASS') !== FALSE ? getenv('LV_TEST_DB_PASS') : 'catalog';
$lv_db_name = getenv('LV_TEST_DB_NAME') ?: 'librivox_catalog';
$lv_forum_db_name = getenv('LV_TEST_FORUM_DB_NAME') ?: 'librivox_forum';

$db['default'] = array(
	'hostname' => $lv_db_host,
	'port'     => $lv_db_port,
	'username' => $lv_db_user,
	'password' => $lv_db_pass,
	'database' => $lv_db_name,
	'dbdriver' => 'mysqli',
);

$db['librivox_forum'] = array(
	'hostname' => $lv_db_host,
	'port'     => $lv_db_port,
	'username' => $lv_db_user,
	'password' => $lv_db_pass,
	'database' => $lv_forum_db_name,
	'dbdriver' => 'mysqli',
);

$db['catalog'] = array(
	'hostname' => $lv_db_host,
	'port'     => $lv_db_port,
	'username' => $lv_db_user,
	'password' => $lv_db_pass,
	'database' => $lv_db_name,
	'dbdriver' => 'mysqli',
);
