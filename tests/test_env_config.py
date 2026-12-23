import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import test_workflow
from common import load_key_file, save

class EnvConfig(unittest.TestCase):
    def test_precedence_and_no_variable_expansion(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            project = base / 'project'; project.mkdir()
            save(project / 'provider.json', {'api_key_env': 'DRAMA_TEST_KEY'})
            (base / '.env').write_text('DRAMA_TEST_KEY=workspace\n')
            (project / '.env').write_text('UNRELATED=ignored\nDRAMA_TEST_KEY="project-$UNRELATED"\n')
            with patch.dict(os.environ, {}, clear=True), patch('common.Path.cwd', return_value=base):
                load_key_file(project)
                self.assertEqual(os.environ['DRAMA_TEST_KEY'], 'project-$UNRELATED')
                self.assertNotIn('UNRELATED', os.environ)
                os.environ['DRAMA_TEST_KEY'] = 'environment'
                load_key_file(project)
                self.assertEqual(os.environ['DRAMA_TEST_KEY'], 'environment')
            (project / '.env').unlink()
            with patch.dict(os.environ, {}, clear=True), patch('common.Path.cwd', return_value=base):
                load_key_file(project)
                self.assertEqual(os.environ['DRAMA_TEST_KEY'], 'workspace')
