import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from prepare_preview import extract_member, member_key, prepare_request


class PreparePreviewTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bundle = self.root / '服装 sample.unity3d'
        self.bundle.write_bytes(b'UnityFS\0test-bundle')

    def test_hs2_material_context_is_forwarded_without_changing_source(self):
        context = self.root / 'material.json'
        content = '{"hairTexture":"头发_t","hairShaderMaterial":"hair_dithering"}'
        context.write_text(content, encoding='utf-8')
        request = prepare_request(str(self.bundle), self.root / 'context-session', hs2_context=context)
        payload = json.loads(request.read_text(encoding='utf-8'))
        self.assertEqual(payload['hs2'], json.loads(content))
        self.assertEqual(context.read_text(encoding='utf-8'), content)

    def test_invalid_material_context_does_not_create_session(self):
        context = self.root / 'material.json'
        context.write_text('[]', encoding='utf-8')
        output = self.root / 'invalid-context'
        with self.assertRaisesRegex(ValueError, 'JSON object'):
            prepare_request(str(self.bundle), output, hs2_context=context)
        self.assertFalse(output.exists())

    def test_local_request_keeps_source_unchanged_and_uses_absolute_paths(self):
        before = self.bundle.read_bytes()
        output = self.root / 'session'
        result = prepare_request(str(self.bundle), output, asset='cf_衣服', quit_after_capture=True)
        request = json.loads(result.read_text(encoding='utf-8'))
        self.assertEqual(request['bundlePath'], str(self.bundle.resolve()))
        self.assertEqual(request['assetName'], 'cf_衣服')
        self.assertTrue(request['quitAfterCapture'])
        self.assertEqual(request['screenshotPath'], str(output / 'preview.png'))
        self.assertEqual(before, self.bundle.read_bytes())

    def test_zipmod_extracts_only_selected_bundle_and_keeps_archive_unchanged(self):
        archive = self.root / 'sample.zipmod'
        with zipfile.ZipFile(archive, 'w') as stream:
            stream.writestr('abdata/Clothes/a.unity3d', b'UnityFS\0main')
            stream.writestr('abdata/Textures/b.unity3d', b'UnityFS\0dependency')
            stream.writestr('unselected.unity3d', b'do not extract')
        before = hashlib.sha256(archive.read_bytes()).hexdigest()
        request_path = prepare_request('ABDATA/clothes/A.unity3d', self.root / 'out', zipmod=archive,
                                       dependency_members=('abdata/Textures/b.unity3d',))
        request = json.loads(request_path.read_text(encoding='utf-8'))
        self.assertEqual(Path(request['bundlePath']).read_bytes(), b'UnityFS\0main')
        self.assertEqual(Path(request['dependencies'][0]).read_bytes(), b'UnityFS\0dependency')
        self.assertEqual(len(list((self.root / 'out' / 'bundles').iterdir())), 2)
        self.assertEqual(before, hashlib.sha256(archive.read_bytes()).hexdigest())

    def test_duplicate_case_archive_names_are_rejected(self):
        archive = self.root / 'ambiguous.zipmod'
        with zipfile.ZipFile(archive, 'w') as stream:
            stream.writestr('abdata/A.unity3d', b'one')
            stream.writestr('abdata/a.unity3d', b'two')
        with self.assertRaisesRegex(ValueError, 'found 2'):
            extract_member(archive, 'abdata/a.unity3d', self.root / 'out')

    def test_traversal_and_absolute_paths_are_rejected(self):
        for value in ('../a', 'abdata/../a', '/a', 'C:/a', 'abdata/./a', '..\\a', '\\server\\share'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                member_key(value)

    def test_size_limit_is_enforced_before_extraction(self):
        archive = self.root / 'large.zipmod'
        with zipfile.ZipFile(archive, 'w') as stream:
            stream.writestr('a.unity3d', b'0123456789')
        with patch('prepare_preview.MAX_BUNDLE_BYTES', 5), self.assertRaisesRegex(ValueError, 'exceeds'):
            extract_member(archive, 'a.unity3d', self.root / 'out')
        self.assertFalse((self.root / 'out').exists())

    def test_existing_request_is_preserved(self):
        output = self.root / 'session'
        request = prepare_request(str(self.bundle), output)
        before = request.read_bytes()
        with self.assertRaises(FileExistsError):
            prepare_request(str(self.bundle), output, asset='different')
        self.assertEqual(request.read_bytes(), before)

    def test_missing_bundle_creates_no_request(self):
        with self.assertRaises(FileNotFoundError):
            prepare_request(str(self.root / 'missing'), self.root / 'out')
        self.assertFalse((self.root / 'out' / 'request.json').exists())

    def test_session_cannot_contain_sources_that_player_outputs_could_overwrite(self):
        for name in ('player.log', 'result.json', 'preview.png'):
            with self.subTest(name=name):
                output = self.root / name.replace('.', '-')
                output.mkdir()
                source = output / name
                source.write_bytes(b'original input')
                with self.assertRaisesRegex(ValueError, 'must not contain input'):
                    prepare_request(str(source), output, capture=True)
                with self.assertRaisesRegex(ValueError, 'must not contain input'):
                    prepare_request(str(self.bundle), output, dependencies=(source,))
                self.assertEqual(source.read_bytes(), b'original input')
                self.assertFalse((output / 'request.json').exists())

    def test_session_cannot_contain_source_archive(self):
        archive = self.root / 'source.zipmod'
        with zipfile.ZipFile(archive, 'w') as stream:
            stream.writestr('abdata/a.unity3d', b'UnityFS')
        before = archive.read_bytes()
        with self.assertRaisesRegex(ValueError, 'must not contain input'):
            prepare_request('abdata/a.unity3d', self.root, zipmod=archive)
        self.assertEqual(archive.read_bytes(), before)
        self.assertFalse((self.root / 'bundles').exists())

    def test_dependencies_are_validated_and_deduplicated(self):
        request = prepare_request(str(self.bundle), self.root / 'out', dependencies=(self.bundle, self.bundle), fallback=True)
        data = json.loads(request.read_text(encoding='utf-8'))
        self.assertEqual(data['dependencies'], [str(self.bundle.resolve())])
        self.assertTrue(data['useFallbackMaterials'])
        self.assertFalse(data['screenshotPath'])
        with self.assertRaises(ValueError):
            prepare_request(str(self.bundle), self.root / 'other', dependency_members=('a',))


if __name__ == '__main__':
    unittest.main()
