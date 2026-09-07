import importlib.util
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('deploy', Path(__file__).parents[1] / 'update.py')
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class DeploymentTests(unittest.TestCase):
    def test_extracts_single_prefix_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'source.tar.gz'
            with tarfile.open(archive, 'w:gz') as bundle:
                member = tarfile.TarInfo('repository-sha/app/file.txt')
                member.size = 5
                bundle.addfile(member, io.BytesIO(b'hello'))
            deploy.extract_source(archive, root / 'source')
            self.assertEqual((root / 'source/app/file.txt').read_text(), 'hello')

    def test_rejects_traversal_and_symlinks(self):
        for name, kind in [('repo/../../escape', tarfile.REGTYPE), ('repo/link', tarfile.SYMTYPE), ('/absolute', tarfile.REGTYPE)]:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                archive = root / 'source.tar.gz'
                with tarfile.open(archive, 'w:gz') as bundle:
                    member = tarfile.TarInfo(name)
                    member.type = kind
                    member.linkname = '/etc/passwd' if kind == tarfile.SYMTYPE else ''
                    bundle.addfile(member)
                with self.assertRaises(ValueError):
                    deploy.extract_source(archive, root / 'source')

    def test_switch_preserves_previous_release(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            old = root / 'old'
            new = root / 'new'
            old.mkdir()
            new.mkdir()
            deploy.switch_link(root, old)
            deploy.switch_link(root, new)
            self.assertEqual((root / 'current').resolve(), new)
            self.assertTrue(old.is_dir())


if __name__ == '__main__':
    unittest.main()
