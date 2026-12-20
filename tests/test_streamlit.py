import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fridge.agent import FridgeAgent

try:
    from streamlit.testing.v1 import AppTest
except ModuleNotFoundError as error:
    if error.name != 'streamlit':
        raise
    AppTest = None


@unittest.skipIf(AppTest is None, 'Install requirements.txt to run the Streamlit UI check.')
class TestStreamlit(unittest.TestCase):
    def test_inventory_preferences_and_confirmation(self):
        app = Path(__file__).resolve().parents[1] / 'app.py'
        with TemporaryDirectory(ignore_cleanup_errors=True) as temp, patch.dict(os.environ, {'FRIDGE_DB': str(Path(temp) / 'ui.sqlite3')}):
            ui = AppTest.from_file(str(app), default_timeout=25).run()
            self.assertFalse(ui.exception)
            ui.selectbox[0].set_value('雞蛋').run()
            ui.number_input[0].set_value(4)
            ui.button[0].click().run()
            agent = FridgeAgent()
            self.assertEqual(agent.inventory()['items'], [{'name': '雞蛋', 'quantity': 4, 'unit': '顆'}])
            for name, qty in {'板豆腐': 300, '高麗菜': 400, '蒜頭': 20, '食用油': 30, '鹽': 10}.items():
                agent.set_item(name, qty)
            ui.radio[0].set_value('食材偏好').run()
            ui.multiselect[0].set_value(['青花菜'])
            ui.multiselect[1].set_value(['板豆腐'])
            ui.button[0].click().run()
            self.assertFalse(ui.exception)
            ui = AppTest.from_file(str(app), default_timeout=25).run()
            ui.radio[0].set_value('餐食規劃').run()
            self.assertEqual(ui.multiselect[0].value, ['青花菜'])
            self.assertEqual(ui.multiselect[1].value, ['板豆腐'])
            ui.selectbox[0].set_value(2)
            ui.selectbox[1].set_value(2)
            ui.number_input[0].set_value(20)
            ui.button[0].click().run()
            self.assertFalse(ui.exception)
            self.assertEqual(ui.session_state['result']['recipe_ids'], ['R01', 'R02'])
            self.assertEqual(len(ui.json), 1)
            ui.button[1].click().run()
            self.assertFalse(ui.exception)
            after = agent.inventory()
            eggs = next(item['quantity'] for item in after['items'] if item['name'] == '雞蛋')
            self.assertEqual(eggs, 2)
            ui.button[1].click().run()
            self.assertEqual(agent.inventory(), after)
