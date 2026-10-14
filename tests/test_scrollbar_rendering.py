"""Exercise the real CTk scrollbar paint path without opening a Tk window."""
from types import SimpleNamespace

import customtkinter as ctk

from uav_downloader.ui.scrolling import ScrollableFrame


def test_scroll_region_changes_paint_without_reentering_layout(monkeypatch):
    flushed, painted, colors = [], [], []
    scrollbar = object.__new__(ctk.CTkScrollbar)
    scrollbar._canvas = SimpleNamespace(
        update_idletasks=lambda: flushed.append('nested layout'),
        itemconfig=lambda *a, **kw: colors.append(kw),
        configure=lambda **kw: None)
    scrollbar._draw_engine = SimpleNamespace(
        draw_rounded_scrollbar=lambda *a: painted.append(a) or True)
    scrollbar._apply_widget_scaling = lambda value: value
    scrollbar._apply_appearance_mode = lambda value: value
    scrollbar._current_width, scrollbar._current_height = 16, 400
    scrollbar._corner_radius, scrollbar._border_spacing = 6, 4
    scrollbar._minimum_pixel_length = 20
    scrollbar._orientation = 'vertical'
    scrollbar._hover_state = False
    scrollbar._button_color = '#555555'
    scrollbar._fg_color, scrollbar._bg_color = 'transparent', '#111111'

    # Control: the upstream method flushes Tk idle callbacks during paint.
    scrollbar.set(.1, .3)
    assert flushed == ['nested layout']
    flushed.clear()

    def init_frame(frame, *args, **kwargs):
        frame._scrollbar = scrollbar

    monkeypatch.setattr(ctk.CTkScrollableFrame, '__init__', init_frame)
    frame = ScrollableFrame()
    frame._scrollbar.set(.4, .6)
    assert scrollbar.get() == (.4, .6)
    assert painted[-1][-3:] == (.4, .6, 'vertical')
    assert colors[-1]['fill'] == '#111111'
    assert flushed == []
