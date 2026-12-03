"""Source wiring guard; actual Light/Dark Mode rendering needs AppKit."""
import pathlib
import unittest


class SetupAppearanceTests(unittest.TestCase):
    def test_setup_does_not_mix_fixed_appearance_with_native_controls(self):
        source = (pathlib.Path(__file__).resolve().parents[1] / 'Sources/Voicepad/SetupWindow.swift').read_text()
        self.assertNotRegex(source, r'\bappearance\s*=|NSAppearance\(named:')
        self.assertNotRegex(source, r'\.backgroundColor\s*=\s*(?!\.windowBackgroundColor\b)\S')
        self.assertNotIn('.cgColor', source)
        self.assertIn('.secondaryLabelColor', source)
