import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from injectbench.runtimes import huggingface


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dir = self.root / "models/transformers"
        self.dir.mkdir(parents=True)
        patcher = patch.object(huggingface, "DIR", self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_delete_never_leaves_its_folder(self):
        (self.root / "models/keep").touch()
        for name in ("..", "unknown"):
            self.assertRaises(huggingface.RuntimeAdapterError, huggingface.delete, name)
        self.assertTrue((self.root / "models/keep").exists())

    def test_a_download_never_writes_over_another_model(self):
        def download(repo, local_dir, **_):
            (local_dir / "config.json").write_text(repo)

        mine = self.root / "mine"
        mine.mkdir()
        huggingface.register(mine, "linked")
        hub = SimpleNamespace(model_info=None, snapshot_download=download)
        with patch.dict(sys.modules, huggingface_hub=hub):
            list(huggingface.pull("a/m@1"))
            list(huggingface.pull("a/m@2"))  # the same repo again: goes on or updates
            for repo in ("b/m@1", "a/linked@1"):
                with self.assertRaises(huggingface.RuntimeAdapterError):
                    list(huggingface.pull(repo))
        self.assertEqual((self.dir / "m/config.json").read_text(), "a/m")
        self.assertEqual(list(mine.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
