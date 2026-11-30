import json
import pathlib
import unittest


class SoftwareEnvironmentTest(unittest.TestCase):
    def setUp(self):
        self.software_dir = pathlib.Path(__file__).resolve().parent.parent

    def test_agent_env_manifest(self):
        manifest_path = self.software_dir / '.agent-env.json'
        self.assertTrue(manifest_path.is_file())
        data = json.loads(manifest_path.read_text())
        self.assertEqual(data.get('domain'), 'swe')
        self.assertEqual(data.get('default_visual_artifact_editor'), 'lavish-axi')
        self.assertIn('lavish-axi', data.get('installed_tools', []))

    def test_lavish_axi_shim_exists_and_executable(self):
        shim = self.software_dir / '.agent-env' / 'bin' / 'lavish-axi'
        self.assertTrue(shim.is_file())
        self.assertTrue(shim.stat().st_mode & 0o111 != 0)

    def test_mandatory_skills_installed(self):
        skills_dir = self.software_dir / '.agents' / 'skills'
        for skill in ['lavish', 'lavish-workflow', 'swe-intent-intake', 'swe-e2e-quality', 'improve-codebase-architecture', 'writing-plans', 'executing-plans', 'using-git-worktrees']:
            skill_manifest = skills_dir / skill / 'SKILL.md'
            self.assertTrue(skill_manifest.is_file())
