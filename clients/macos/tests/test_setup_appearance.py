"""Source wiring guard; actual Light/Dark Mode rendering needs AppKit."""
import pathlib
import re
import unittest

SOURCE = pathlib.Path(__file__).resolve().parents[1] / 'Sources/Voicepad/SetupWindow.swift'


def luminance(value):
    channels = [int(value[i:i+2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
    return sum(c * w for c, w in zip(linear, (.2126, .7152, .0722)))


class SetupAppearanceTests(unittest.TestCase):
    def test_hud_and_shared_palettes_have_distinct_type_names(self):
        hud = SOURCE.with_name('ActivityHUD.swift').read_text()
        shared = SOURCE.read_text()
        self.assertRegex(hud, r'private enum ActivityHUDPalette\s*\{')
        self.assertNotRegex(hud, r'\bVoicepadPalette\b')
        self.assertRegex(shared, r'(?m)^enum VoicepadPalette\s*\{')
        used = set(re.findall(r'\bActivityHUDPalette\.(\w+)', hud))
        declared = set(re.findall(r'\bstatic let (\w+)\s*=', hud))
        self.assertTrue({'terracotta', 'line'} <= used)
        self.assertFalse(used - declared)

    def test_setup_does_not_mix_fixed_appearance_with_native_controls(self):
        source = SOURCE.read_text()
        self.assertNotRegex(source, r'\bappearance\s*=|NSAppearance\(named:')
        self.assertNotIn('.cgColor', source)
        self.assertIn('NSColor(name: nil)', source)
        self.assertIn('scroll.backgroundColor = VoicepadPalette.paper', source)
        self.assertIn('address.backgroundColor = VoicepadPalette.ivory', source)
        self.assertIn('label.textColor = VoicepadPalette.muted', source)

    def test_setup_text_contrast_in_both_appearances(self):
        pairs = {name: (light, dark) for name, light, dark in re.findall(
            r'static let (\w+) = adaptive\(0x([\da-fA-F]{6}), 0x([\da-fA-F]{6})\)', SOURCE.read_text())}
        self.assertTrue({'paper', 'ivory', 'ink', 'muted', 'accent'} <= pairs.keys())
        for mode in range(2):
            for surface in ('paper', 'ivory'):
                for text in ('ink', 'muted', 'accent'):
                    with self.subTest(mode=mode, surface=surface, text=text):
                        dark, light = sorted(luminance(pairs[name][mode]) for name in (surface, text))
                        self.assertGreaterEqual((light + .05) / (dark + .05), 4.5)
