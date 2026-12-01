"""Tests for tailored overview SVGs; committed figures are read-only fixtures."""
import pathlib
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import profile_diagrams as pd

NS = '{http://www.w3.org/2000/svg}'
FIGURES = pathlib.Path(__file__).resolve().parents[1] / 'report/figures/profiles'

# Keep the dispatch expectation independent of the implementation and SVG fixtures.
SPECIAL_NAMES = {
    'A15': 'OpenHands',
    'A18': 'Muse Code',
    'B03': 'Devin／Devin Desktop',
    'B06': 'Zed',
    'B08': 'Augment／Auggie',
    'B13': 'Replit Agent',
    'B17': 'Avante.nvim',
    'B18': 'CodeCompanion.nvim',
    'B20': 'Google Jules',
    'B21': 'Paradev（原 Superset）',
    'C02': 'OpenClaw',
    'C05': 'Cherry Studio',
    'C06': 'Open WebUI',
    'C09': 'AnythingLLM',
    'C10': 'NanoClaw',
    'D01': 'Dify',
    'D02': 'n8n',
}
PROFILE_KEYS = {
    f'{group}{number:02d}'
    for group, count in [('A', 18), ('B', 21), ('C', 10), ('D', 5), ('H', 4)]
    for number in range(1, count + 1)
}


class DrawSpecial(unittest.TestCase):
    def test_supported_keys_return_diagrams(self):
        for key, name in SPECIAL_NAMES.items():
            with self.subTest(key=key):
                self.assertTrue(pd.draw_special(key, name))

    def test_other_profile_keys_and_unknown_keys_fall_back(self):
        keys = sorted(PROFILE_KEYS - SPECIAL_NAMES.keys())
        keys += ['', 'unknown', 'A00', 'A19', 'B22', 'C11', 'D06', 'H05',
                 'a15', 'A015', 'A15 ', ' A15']
        for key in keys:
            with self.subTest(key=key):
                self.assertFalse(pd.draw_special(key, '通用图工具'))

    def test_svg_has_title_accessible_description_and_visible_name(self):
        for key, name in SPECIAL_NAMES.items():
            with self.subTest(key=key):
                root = ET.fromstring(pd.draw_special(key, name))
                label = f'{key} · {name}'
                self.assertEqual(root.tag, NS + 'svg')
                self.assertEqual(root.get('role'), 'img')
                title = root.find(NS + 'title')
                self.assertIsNotNone(title)
                self.assertEqual(title.text, label + ' 架构示意')
                self.assertEqual(root.get('aria-label'), label + ' 架构示意')
                self.assertIn(label, [text.text for text in root.iter(NS + 'text')])

    def test_name_special_characters_are_escaped_and_round_trip(self):
        name = '中文 & <工具> "双引号" \'单引号\' &amp;'
        escaped_name = '中文 &amp; &lt;工具&gt; &quot;双引号&quot; &#x27;单引号&#x27; &amp;amp;'
        for key in SPECIAL_NAMES:
            with self.subTest(key=key):
                svg = pd.draw_special(key, name)
                escaped_label = f'{key} · {escaped_name}'
                self.assertIn(f'<title>{escaped_label} 架构示意</title>', svg)
                self.assertIn(f'aria-label="{escaped_label} 架构示意"', svg)
                self.assertIn(f'>{escaped_label}</text>', svg)
                self.assertNotIn(name, svg)
                root = ET.fromstring(svg)
                label = f'{key} · {name}'
                self.assertEqual(root.find(NS + 'title').text, label + ' 架构示意')
                self.assertEqual(root.get('aria-label'), label + ' 架构示意')
                self.assertIn(label, [text.text for text in root.iter(NS + 'text')])

    def test_output_matches_each_committed_svg_byte_for_byte(self):
        for key, name in SPECIAL_NAMES.items():
            with self.subTest(key=key):
                expected = (FIGURES / f'{key}.svg').read_bytes()
                self.assertEqual(pd.draw_special(key, name).encode('utf-8'), expected)

    def test_repeated_calls_are_identical(self):
        for key, name in SPECIAL_NAMES.items():
            with self.subTest(key=key):
                self.assertEqual(pd.draw_special(key, name), pd.draw_special(key, name))


if __name__ == '__main__':
    unittest.main()
