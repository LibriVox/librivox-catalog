<?php

class Search_test extends TestCase
{
	public function setUp(): void
	{
		$this->resetInstance();
	}

	public function test_advanced_search_empty_result()
	{
		$response = $this->ajaxRequest(
			'GET',
			'/advanced_search',
			[
				'title' => '',
				'author' => '',
				'reader' => '',
				'keywords' => '',
				'genre_id' => '0',
				'status' => 'all',
				'project_type' => 'either',
				'recorded_language' => '',
				'sort_order' => 'alpha',
				'search_page' => '1',
				'search_form' => 'advanced',
				'q' => '233745c3b1aa56daa927ca394282345f',
			]
		);

		$this->assertResponseCode(200);
		$this->assertJson($response);

		$body = json_decode($response, true);
		$this->assertSame('SUCCESS', $body['status']);
		$this->assertSame('No results found', $body['results']);
		$this->assertSame('', $body['pagination']);
		$this->assertSame('1', $body['search_page']);
	}

	public function test_advanced_search_simple_query_result()
	{
		$response = $this->ajaxRequest(
			'GET',
			'/advanced_search',
			[
				'title' => '',
				'author' => '',
				'reader' => '',
				'keywords' => '',
				'genre_id' => '0',
				'status' => 'all',
				'project_type' => 'either',
				'recorded_language' => '',
				'sort_order' => 'alpha',
				'search_page' => '1',
				'search_form' => 'advanced',
				'q' => 'Dust of the Desert',
			]
		);

		$this->assertResponseCode(200);
		$this->assertJson($response);

		$body = json_decode($response, true);
		$this->assertSame('SUCCESS', $body['status']);
		$this->assertStringContainsString('Dust of the Desert', $body['results']);
		$this->assertStringContainsString(
			'https://librivox.org/dust-of-the-desert-by-robert-welles-ritchie/',
			$body['results']
		);
		$this->assertSame('', $body['pagination']);
		$this->assertSame('1', $body['search_page']);
	}

	public function test_advanced_search_by_title_result()
	{
		$response = $this->ajaxRequest(
			'GET',
			'/advanced_search',
			[
				'title' => 'Dust of the Desert',
				'author' => '',
				'reader' => '',
				'keywords' => '',
				'genre_id' => '0',
				'status' => 'all',
				'project_type' => 'either',
				'recorded_language' => '',
				'sort_order' => 'alpha',
				'search_page' => '1',
				'search_form' => 'advanced',
				'q' => '',
			]
		);

		$this->assertResponseCode(200);
		$this->assertJson($response);

		$body = json_decode($response, true);
		$this->assertSame('SUCCESS', $body['status']);
		$this->assertStringContainsString('Dust of the Desert', $body['results']);
		$this->assertStringContainsString(
			'https://librivox.org/dust-of-the-desert-by-robert-welles-ritchie/',
			$body['results']
		);
		$this->assertSame('', $body['pagination']);
		$this->assertSame('1', $body['search_page']);
	}
}
