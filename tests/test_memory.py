import unittest

from sentinel.blobstore import InMemoryBlobStore
from sentinel.memory import MemoryTool, PathError, to_key


class PathGuardTests(unittest.TestCase):
    def test_root_and_children(self):
        self.assertEqual(to_key("/memories"), "")
        self.assertEqual(to_key("/memories/"), "")
        self.assertEqual(to_key("/memories/a/b.md"), "a/b.md")

    def test_rejects_escapes(self):
        for bad in [
            "/memories/../secrets.env",
            "/memories/a/../../x",
            "/etc/passwd",
            "/memoriesX/a",
            "memories/a",
            "/memories/%2e%2e/x",
            "/memories\\..\\x",
            "",
            None,
        ]:
            with self.subTest(path=bad), self.assertRaises(PathError):
                to_key(bad)


class MemoryCommandTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryBlobStore()
        self.memory = MemoryTool(self.store)

    def run_cmd(self, **kwargs):
        return self.memory.execute(kwargs)

    def test_empty_root_view_is_not_an_error(self):
        outcome = self.run_cmd(command="view", path="/memories")
        self.assertFalse(outcome.is_error)
        self.assertIn("/memories", outcome.content)

    def test_create_view_edit_cycle(self):
        self.assertFalse(self.run_cmd(command="create", path="/memories/lz.md", file_text="a\nb\n").is_error)
        self.assertEqual(self.store.blobs["lz.md"], "a\nb\n")

        view = self.run_cmd(command="view", path="/memories/lz.md")
        self.assertIn("     1\ta", view.content)
        self.assertIn("     2\tb", view.content)

        self.assertFalse(self.run_cmd(command="str_replace", path="/memories/lz.md", old_str="b", new_str="c").is_error)
        self.assertEqual(self.store.blobs["lz.md"], "a\nc\n")

        self.assertFalse(self.run_cmd(command="insert", path="/memories/lz.md", insert_line=0, insert_text="top\n").is_error)
        self.assertTrue(self.store.blobs["lz.md"].startswith("top\na"))

    def test_str_replace_needs_unique_match(self):
        self.run_cmd(command="create", path="/memories/x.md", file_text="dup\ndup\n")
        outcome = self.run_cmd(command="str_replace", path="/memories/x.md", old_str="dup", new_str="y")
        self.assertTrue(outcome.is_error)
        self.assertIn("Multiple occurrences", outcome.content)

    def test_directory_listing_and_delete(self):
        self.run_cmd(command="create", path="/memories/resources/st1.md", file_text="x")
        self.run_cmd(command="create", path="/memories/landing-zone.md", file_text="y")
        listing = self.run_cmd(command="view", path="/memories").content
        self.assertIn("/memories/resources", listing)
        self.assertIn("/memories/resources/st1.md", listing)
        self.assertIn("/memories/landing-zone.md", listing)

        self.assertFalse(self.run_cmd(command="delete", path="/memories/resources").is_error)
        self.assertNotIn("resources/st1.md", self.store.blobs)
        self.assertTrue(self.run_cmd(command="delete", path="/memories").is_error)

    def test_rename_refuses_overwrite(self):
        self.run_cmd(command="create", path="/memories/a.md", file_text="a")
        self.run_cmd(command="create", path="/memories/b.md", file_text="b")
        self.assertTrue(self.run_cmd(command="rename", old_path="/memories/a.md", new_path="/memories/b.md").is_error)
        self.assertFalse(self.run_cmd(command="rename", old_path="/memories/a.md", new_path="/memories/c.md").is_error)
        self.assertEqual(self.store.blobs["c.md"], "a")
        self.assertNotIn("a.md", self.store.blobs)

    def test_traversal_through_command_is_an_error(self):
        outcome = self.run_cmd(command="create", path="/memories/../x", file_text="pwned")
        self.assertTrue(outcome.is_error)
        self.assertEqual(self.store.blobs, {})


if __name__ == "__main__":
    unittest.main()
