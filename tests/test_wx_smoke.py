"""Optional desktop smoke test; run on a desktop or under Xvfb."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import wx
except ImportError:
    wx = None

has_display = not sys.platform.startswith('linux') or bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))


@unittest.skipUnless(wx is not None and has_display, 'wxPython and a desktop display required')
class WxSmokeTests(unittest.TestCase):
    def test_panels_and_profile_persistence(self):
        from abm_to_audio_wx import ConversionPanel
        from abm_builder_wx import ArchivePanel
        app = wx.GetApp() or wx.App(False)
        with tempfile.TemporaryDirectory() as tmp:
            config = wx.FileConfig(appName='TTS test', localFilename=str(Path(tmp) / 'test.ini'),
                                   style=wx.CONFIG_USE_LOCAL_FILE)
            frame = wx.Frame(None)
            try:
                tabs = wx.Notebook(frame)
                panel = ConversionPanel(tabs, config)
                builder = ArchivePanel(tabs, panel.select_archive)
                tabs.AddPage(panel, 'TTS')
                tabs.AddPage(builder, 'Create ABM')
                self.assertEqual(tabs.GetPageCount(), 2)
                self.assertEqual(panel.silence.GetValue(), 4.0)
                panel.endpoint.SetValue('http://localhost:9090/v1/audio/speech')
                panel.model.SetValue('custom-kokoro')
                panel.silence.SetValue(2.5)
                panel.save()
                restored = ConversionPanel(tabs, config)
                self.assertEqual(restored.model.GetValue(), 'custom-kokoro')
                self.assertEqual(restored.endpoint.GetValue(), 'http://localhost:9090/v1/audio/speech')
                self.assertEqual(restored.silence.GetValue(), 2.5)
            finally:
                frame.Destroy()
                app.ProcessPendingEvents()
