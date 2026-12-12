"""Tests for the sandboxed tools. Run: python -m pytest tests/ -q
(or: python -m unittest discover -s tests)"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from grok_agent import tools


class ToolsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self._tmp.name)
        (self.ws / "hello.txt").write_text("hello world\nsecond line\n")
        (self.ws / "sub").mkdir()
        (self.ws / "sub" / "code.py").write_text("print('hi')\n")

    def tearDown(self):
        self._tmp.cleanup()

    def test_list_files(self):
        out = tools.list_files(self.ws, ".")
        self.assertIn("hello.txt", out)
        self.assertIn("sub/", out)

    def test_read_file(self):
        self.assertIn("hello world", tools.read_file(self.ws, "hello.txt"))

    def test_read_file_line_range(self):
        out = tools.read_file(self.ws, "hello.txt", start_line=2, end_line=2)
        self.assertIn("second line", out)
        self.assertNotIn("hello world", out)

    def test_write_and_edit(self):
        tools.write_file(self.ws, "new/note.txt", "abc")
        self.assertEqual((self.ws / "new" / "note.txt").read_text(), "abc")
        tools.edit_file(self.ws, "new/note.txt", "abc", "xyz")
        self.assertEqual((self.ws / "new" / "note.txt").read_text(), "xyz")

    def test_search(self):
        out = tools.search_files(self.ws, "hello")
        self.assertIn("hello.txt:1", out)

    def test_run_command(self):
        out = tools.run_command(self.ws, "echo hi")
        self.assertIn("hi", out)

    def test_path_escape_blocked(self):
        with self.assertRaises(tools.ToolError):
            tools.resolve_path(self.ws, "../outside.txt")
        with self.assertRaises(tools.ToolError):
            tools.read_file(self.ws, "/etc/passwd")

    def test_network_info(self):
        out = tools.get_network_info(self.ws)
        self.assertIn("Hostname:", out)
        self.assertIn("Local IP", out)

    def test_ping_localhost(self):
        out = tools.ping_host(self.ws, "127.0.0.1", count=1)
        self.assertIsInstance(out, str)
        self.assertTrue(len(out) > 0)

    def test_check_port_closed(self):
        out = tools.check_port(self.ws, "127.0.0.1", 59999, timeout=1)
        self.assertIn("closed", out)

    def test_list_devices_and_ports(self):
        self.assertIsInstance(tools.list_connected_devices(self.ws), str)
        self.assertIsInstance(tools.list_local_ports(self.ws), str)

    def test_dangerous_command_blocked(self):
        with self.assertRaises(tools.ToolError):
            tools.run_command(self.ws, "rm -rf /")
        # …and via execute_tool it comes back as an error string, not a crash
        out = tools.execute_tool(self.ws, "run_command", '{"command": "rm -rf /"}')
        self.assertIn("Blocked", out)


if __name__ == "__main__":
    unittest.main()
