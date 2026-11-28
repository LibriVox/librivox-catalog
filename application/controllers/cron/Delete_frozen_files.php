<?php if (!defined('BASEPATH')) exit('No direct script access allowed');

class Delete_frozen_files extends CI_Controller
{

	public function __construct()
	{
		//if (!$this->input->is_cli_request()) return false;

		parent::__construct();
		// "php ../public_html/index.php cron delete_frozen_files index"
	}

	function index()
	{
		$this->load->model('project_model');

		$frozen_projects = $this->project_model->get_frozen_projects();

		if (!empty($frozen_projects))
		{
			foreach ($frozen_projects as $key => $project)
			{
				if (empty($project->validator_dir)
					|| !is_string($project->validator_dir)
					|| strpos($project->validator_dir, '..') !== FALSE
					|| !preg_match('/^[a-z0-9_-][a-z0-9_.-]*$/iD', $project->validator_dir))
				{
					continue;
				}

				$dir = './' . DIR_VALIDATOR . '/' . $project->validator_dir;
				if (!is_dir($dir))
				{
					continue;
				}

				$cmd = 'rm -R -- ' . escapeshellarg($dir);

				exec($cmd);
			}
		}
	}
}
