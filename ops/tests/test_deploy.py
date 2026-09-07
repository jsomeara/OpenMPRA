import importlib.util
import io
import json
import runpy
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('deploy', Path(__file__).parents[1] / 'update.py')
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class DeploymentTests(unittest.TestCase):
    def test_launcher_forces_loopback_and_persistent_catalog(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            release = root / 'release'
            release.mkdir()
            (release / '.release-sha').write_text('a' * 40)
            (root / 'current').symlink_to(release)
            (root / 'deploy.json').write_text(json.dumps({'port': 45678, 'database_url': 'http://127.0.0.1:22289/'}))
            with patch('sys.argv', ['serve.py', '--root', str(root)]), patch.dict('os.environ', {'HOST': '0.0.0.0', 'NITRO_HOST': '0.0.0.0'}), patch('os.chdir'), patch('os.execve') as execute:
                runpy.run_path(str(Path(__file__).parents[1] / 'serve.py'), run_name='__main__')
            environment = execute.call_args.args[2]
            self.assertEqual(environment['HOST'], '127.0.0.1')
            self.assertEqual(environment['NITRO_HOST'], '127.0.0.1')
            self.assertEqual(environment['PORT'], '45678')
            self.assertEqual(environment['NUXT_CATALOG_PATH'], str(root / 'data/catalog.json'))
            self.assertEqual(environment['OPENMPRA_RELEASE'], 'a' * 40)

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
