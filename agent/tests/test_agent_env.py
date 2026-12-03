import json
import pathlib
import unittest


class AgentEnvironmentTest(unittest.TestCase):
    def setUp(self) -> None:
        self.agent_dir = pathlib.Path(__file__).resolve().parent.parent

    def test_agent_env_manifest(self) -> None:
        manifest_path = self.agent_dir / ".agent-env.json"
        self.assertTrue(manifest_path.is_file())
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(data.get("domain"), "agent")
        self.assertEqual(data.get("default_visual_artifact_editor"), "lavish-axi")
        self.assertIn("lavish-axi", data.get("installed_tools", []))
        self.assertIn("agent-browser", data.get("forbidden_tools", []))

    def test_lavish_axi_shim_exists_and_executable(self) -> None:
        shim = self.agent_dir / ".agent-env" / "bin" / "lavish-axi"
        self.assertTrue(shim.is_file())
        self.assertTrue(shim.stat().st_mode & 0o111 != 0)

    def test_mandatory_skills_installed(self) -> None:
        skills_dir = self.agent_dir / ".agents" / "skills"
        for skill in ("lavish", "lavish-workflow", "agent-intent-intake", "axi-tool-design", "domain-modeling", "writing-skills"):
            skill_manifest = skills_dir / skill / "SKILL.md"
            self.assertTrue(skill_manifest.is_file())
