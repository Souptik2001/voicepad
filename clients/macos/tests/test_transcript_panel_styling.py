"""Static guard for the Mac recovery panel's Voicepad visual treatment."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TranscriptPanelStylingTests(unittest.TestCase):
    def test_recovery_panel_uses_warm_palette_spacing_and_styled_copy_button(self):
        source = (ROOT / 'Sources/Voicepad/Presentation.swift').read_text()
        for marker in [
            'VoicepadPalette.paper', 'VoicepadPalette.ivory',
            'scroll.borderType = .noBorder', 'Copy transcript',
            'panel.orderFrontRegardless()', 'textView.isSelectable = true',
            'guard onCopy?(textView.string) == true else', 'setContentSize',
        ]:
            self.assertIn(marker, source)
        for artifact in ['scroll.borderType = .lineBorder', 'panel.titlebarAppearsTransparent', 'panel.backgroundColor = .clear', '.cgColor']:
            self.assertNotIn(artifact, source)


if __name__ == '__main__':
    unittest.main()
