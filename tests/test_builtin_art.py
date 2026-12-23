import contextlib
import io
import json
import sys
import unittest
from unittest.mock import patch
import test_workflow as fixtures
from common import read, save
import art
import grok


class BuiltinArt(unittest.TestCase):
    setUp = fixtures.WorkflowTest.setUp
    tearDown = fixtures.WorkflowTest.tearDown
    review = fixtures.WorkflowTest.review

    def asset(self):
        save(self.root / 'assets.json', {'items': [
            {'id': 'C01', 'kind': 'character', 'prompt': 'portrait', 'references': []}]})

    def test_default_and_old_config_cannot_silently_submit_grok_images(self):
        self.asset()
        for config in (grok.DEFAULT, {'image_model': 'grok-imagine-image-2.0', 'api_key_env': 'TEST_VIDEO_KEY'}, {'image_provider': 'grok'}):
            save(self.root / 'provider.json', config)
            with patch.object(art.urllib.request, 'urlopen') as req, patch.object(sys, 'argv', ['art.py', 'generate', str(self.root), 'C01']):
                with self.assertRaisesRegex(ValueError, '内置 GPT Image'):
                    art.main()
                req.assert_not_called()
            self.assertNotIn('candidates', read(self.root / 'assets.json')['items'][0])
            self.assertFalse((self.root / 'charges.json').exists())

    def test_plan_has_no_network_or_budget_side_effects(self):
        self.asset()
        output = io.StringIO()
        with patch.object(art.urllib.request, 'urlopen') as req, patch.object(sys, 'argv', ['art.py', 'plan', str(self.root), 'C01']), contextlib.redirect_stdout(output):
            art.main()
        plan = json.loads(output.getvalue())
        self.assertEqual(plan['image_provider'], 'builtin')
        self.assertIn('portrait', plan['prompt'])
        self.assertEqual(plan['references'], [])
        self.assertEqual(plan['ratio'], '9:16')
        req.assert_not_called()
        self.assertFalse((self.root / 'charges.json').exists())
        self.assertNotIn('candidates', read(self.root / 'assets.json')['items'][0])

    def test_import_rejects_missing_or_stale_plan_before_storing_image(self):
        self.asset()
        item = read(self.root / 'assets.json')['items'][0]
        old_fp = art.signature(self.root, self.p, item)
        item['prompt'] = 'changed costume'
        save(self.root / 'assets.json', {'items': [item]})
        for flags in ([], ['--fingerprint', old_fp]):
            with patch.object(art, 'store_image') as store, patch.object(sys, 'argv',
                    ['art.py', 'import', str(self.root), 'C01', 'old.png', *flags]):
                with self.assertRaisesRegex(ValueError, 'fingerprint'):
                    art.main()
                store.assert_not_called()
        self.assertNotIn('candidates', read(self.root / 'assets.json')['items'][0])

    def test_current_plan_import_records_original_version(self):
        self.asset()
        item = read(self.root / 'assets.json')['items'][0]
        fp = art.signature(self.root, self.p, item)
        source = self.root / 'source.png'
        source.write_bytes(b'image fixture')
        def stored(root, raw, candidate):
            candidate.update(status='downloaded', file='assets/test.png')
        with patch.object(art, 'store_image', side_effect=stored), patch.object(sys, 'argv',
                ['art.py', 'import', str(self.root), 'C01', str(source), '--fingerprint', fp]), contextlib.redirect_stdout(io.StringIO()):
            art.main()
        c = read(self.root / 'assets.json')['items'][0]['candidates'][0]
        self.assertEqual(c['fingerprint'], fp)
        self.assertEqual(c['plan_fingerprint'], fp)

    def test_plan_preserves_approved_reference_order_and_rejects_changed_parent(self):
        from test_narration import NarrationTest
        NarrationTest.approved(self, 'C01')
        NarrationTest.approved(self, 'C02')
        lib = read(self.root / 'assets.json')
        lib['items'].append({'id': 'F001', 'kind': 'frame', 'prompt': 'two people',
                             'references': ['C02', 'C01']})
        save(self.root / 'assets.json', lib)
        output = io.StringIO()
        with patch.object(sys, 'argv', ['art.py', 'plan', str(self.root), 'F001']), contextlib.redirect_stdout(output):
            art.main()
        plan = json.loads(output.getvalue())
        self.assertEqual([ref['asset_id'] for ref in plan['references']], ['C02', 'C01'])
        self.assertTrue(all(ref['file'].startswith(str(self.root.resolve())) for ref in plan['references']))
        lib['items'][0]['description'] = 'changed face'
        save(self.root / 'assets.json', lib)
        with patch.object(sys, 'argv', ['art.py', 'plan', str(self.root), 'F001']):
            with self.assertRaisesRegex(ValueError, '上游参考已变化'):
                art.main()
