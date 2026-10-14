"""Behavior regressions: no Tk display or network needed."""
from types import SimpleNamespace

import pytest

from uav_downloader.apps import browse, watch


class Widget:
    def __init__(self, parent=None, **kwargs):
        self.options = kwargs
        self.children = []
        self.updates = []
        self.destroyed = False
        self.position = {}
        if parent:
            parent.children.append(self)

    def configure(self, **kwargs):
        self.updates.append(kwargs)
        self.options.update(kwargs)

    def cget(self, key):
        return self.options.get(key)

    def pack(self, **kwargs):
        pass

    def grid(self, **kwargs):
        self.position.update(kwargs)

    grid_configure = grid

    def grid_columnconfigure(self, *args, **kwargs):
        pass

    def pack_propagate(self, *args):
        pass

    def bind(self, *args, **kwargs):
        pass

    def place(self, **kwargs):
        pass

    def winfo_children(self):
        return self.children

    def winfo_width(self):
        return 1000

    def _get_widget_scaling(self):
        return 1

    def destroy(self):
        self.destroyed = True
        for child in self.children:
            child.destroy()


def browser(monkeypatch):
    for name in ('CTkFrame', 'CTkLabel', 'CTkButton'):
        monkeypatch.setattr(browse.ctk, name, Widget, raising=False)
    app = SimpleNamespace(
        _is_closing=False, _rebuilding=False, _grid_columns=3,
        _resize_after_id=None, _last_window_size=None,
        _grid_scroll=Widget(), _grid_gen=0, _build_gen=0,
        _card_widgets={}, _selected_urls={'video-0'}, _site_key='JableTV',
        _videos=[dict(url=f'video-{i}', title='A long title ' * 6,
                      thumbnail=f'thumb-{i}') for i in range(8)],
        _get_window_scaling=lambda: 1, _get_widget_scaling=lambda: 1,
        winfo_width=lambda: 1280, _toggle_select=lambda url: None,
        _video_version_badge=lambda *args: None,
    )
    app.scheduled = {}
    def after(delay, fn):
        token = max(app.scheduled, default=0) + 1
        app.scheduled[token] = fn
        return token
    app.after = after
    app.after_idle = lambda fn: app.after(0, fn)
    app.after_cancel = lambda key: app.scheduled.pop(key, None)
    app.thumbnails = []
    app._load_thumb_async = lambda *args: app.thumbnails.append(args)
    for name in ('_refresh_grid', '_apply_responsive_grid', '_on_root_resize',
                 '_schedule_grid_layout', '_layout_cards'):
        method = getattr(browse.ModernApp, name, None)
        if method:
            setattr(app, name, method.__get__(app))
    return app


def test_breakpoint_reuses_cards_and_thumbnail_requests(monkeypatch):
    app = browser(monkeypatch)
    app._refresh_grid()
    cards = {url: data['card'] for url, data in app._card_widgets.items()}
    generation = app._grid_gen
    app._grid_columns = 2
    app._apply_responsive_grid()
    assert app._grid_gen == generation
    assert len(app.thumbnails) == 8
    assert all(app._card_widgets[url]['card'] is card and not card.destroyed
               for url, card in cards.items())
    assert app._selected_urls == {'video-0'}
    assert cards['video-3'].position['row'] == 1
    assert cards['video-3'].position['column'] == 1


def test_same_column_resize_updates_wrapping(monkeypatch):
    app = browser(monkeypatch)
    app._refresh_grid()
    # A same-column resize must still schedule an update to card text/image size.
    app._on_root_resize(SimpleNamespace(widget=app, width=1280, height=820))
    assert app.scheduled
    before = dict(app.scheduled)
    app._on_root_resize(SimpleNamespace(widget=app, width=1280, height=820, x=300))
    assert app.scheduled == before


def test_watcher_moves_do_not_reconfigure_height():
    scroll = Widget(height=1)
    app = SimpleNamespace(
        _is_closing=False, _get_window_scaling=lambda: 1,
        _settings_scroll=scroll, _category_columns=2, _resize_after_id=None,
        _last_window_size=None,
    )
    for x in (100, 200):
        watch.SmallToolApp._on_root_resize(
            app, SimpleNamespace(widget=app, width=1000, height=800, x=x))
    assert len(scroll.updates) == 1


def test_watcher_unchanged_progress_is_not_repainted():
    app = SimpleNamespace(
        _is_closing=False, _rebuilding=False, _build_gen=0,
        _prog_bar=Widget(), _prog_pct=Widget(), _prog_info=Widget(),
        _prog_title=Widget(), _last_progress_snapshot=None,
        _worker=SimpleNamespace(get_progress=lambda: (1, 4, 100, 'video'),
                                get_scan_state=lambda: None),
        _sync_worker_controls=lambda: None, _refresh_schedule_summary=lambda: None,
        _set_progress_visible=lambda value: None,
        _set_progress_display_mode=lambda mode: None,
        after=lambda *args: None,
    )
    values = []
    app._prog_bar.set = values.append
    app._refresh_progress = watch.SmallToolApp._refresh_progress.__get__(app)
    app._refresh_progress(0)
    app._refresh_progress(0)
    assert values == [0.25]
    assert len(app._prog_title.updates) == 1


def test_resize_burst_uses_latest_width_without_rebuilding(monkeypatch):
    app = browser(monkeypatch)
    app._refresh_grid()
    generation = app._grid_gen
    for width in (980, 1080, 1550, 1280, 980):
        app._on_root_resize(SimpleNamespace(widget=app, width=width, height=820))
    assert len(app.scheduled) == 1
    app.scheduled.popitem()[1]()
    assert app._grid_columns == 2
    assert app._card_widgets['video-7']['card'].position == dict(
        row=3, column=1, padx=14, pady=14, sticky='nsew')
    assert app._grid_gen == generation


def test_reflow_preserves_scroll_but_old_page_callback_does_not(monkeypatch):
    app = browser(monkeypatch)
    app._refresh_grid()
    moved = []
    app._grid_scroll._parent_canvas = SimpleNamespace(
        yview=lambda: (.3, .6), bbox=lambda *args: (0, 0, 1000, 2000),
        configure=lambda **kwargs: None, yview_moveto=moved.append)
    app._grid_columns = 2
    app._apply_responsive_grid()
    app.scheduled.popitem()[1]()
    assert moved == [.3]
    app._apply_responsive_grid()
    app._grid_gen += 1  # Page/language rebuild invalidates the restore.
    app.scheduled.popitem()[1]()
    assert moved == [.3]


def test_hidden_download_tab_does_not_build_or_update_rows():
    calls = []
    app = SimpleNamespace(_active_tab_idx=0, _dl_rows={},
                          _build_dl_row=lambda item: calls.append(item) or {},
                          _update_dl_row=lambda *args: calls.append(args))
    items = [browse.DownloadItem(str(i)) for i in range(200)]
    assert not browse.ModernApp._build_visible_rows(app, items)
    assert calls == []
    app._active_tab_idx = 1
    assert browse.ModernApp._build_visible_rows(app, items)
    assert len(calls) == browse.ROW_BUILD_BUDGET


def test_thumbnail_resize_preserves_aspect_ratio():
    from uav_downloader.ui.rendering import fit_image_size
    assert fit_image_size((300, 100), (200, 169)) == (200, 67)
    assert fit_image_size((100, 169), (200, 169)) == (100, 169)


@pytest.mark.parametrize('changed', ['_grid_gen', '_build_gen', '_is_closing'])
def test_late_thumbnail_cannot_touch_new_page_language_or_closed_window(monkeypatch, changed):
    from PIL import Image
    app = browser(monkeypatch)
    callbacks = []
    app._ui = lambda fn, **kw: callbacks.append(fn)
    app._thumb_executor = SimpleNamespace(submit=lambda fn: fn())
    monkeypatch.setattr(browse, '_fetch_thumbnail',
                        lambda *args: Image.new('RGB', (30, 10)))
    label = Widget()
    label.winfo_exists = lambda: pytest.fail('stale callback accessed the widget')
    browse.ModernApp._load_thumb_async(app, 'thumbnail', label, 0, 0)
    assert len(callbacks) == 1
    setattr(app, changed, True if changed == '_is_closing' else 1)
    callbacks.pop()()
    assert label.updates == []


def test_worker_ui_submission_never_calls_tk_and_drops_stale_callbacks():
    import queue
    import threading
    app = SimpleNamespace(_is_closing=False, _build_gen=1,
                          _ui_queue=queue.SimpleQueue(),
                          after=lambda *args: pytest.fail('worker called Tk'))
    calls = []
    worker = threading.Thread(target=lambda: browse.ModernApp._ui(
        app, lambda: calls.append('old page'), gen=1))
    worker.start()
    worker.join(2)
    assert not worker.is_alive() and calls == []
    app._build_gen = 2
    browse.ModernApp._ui(app, lambda: calls.append(threading.get_ident()), gen=2)
    app.after = lambda *args: None
    app._drain_ui_queue = browse.ModernApp._drain_ui_queue.__get__(app)
    app._drain_ui_queue()
    assert calls == [threading.get_ident()]
    browse.ModernApp._ui(app, lambda: calls.append('closed'))
    app._is_closing = True
    app._drain_ui_queue()
    assert calls == [threading.get_ident()]


def test_ui_callback_burst_is_bounded_per_event_loop_tick():
    import queue
    app = SimpleNamespace(_is_closing=False, _build_gen=0,
                          _ui_queue=queue.SimpleQueue(), after=lambda *args: None)
    calls = []
    for index in range(100):
        browse.ModernApp._ui(app, lambda index=index: calls.append(index))
    app._drain_ui_queue = browse.ModernApp._drain_ui_queue.__get__(app)
    app._drain_ui_queue()
    assert 0 < len(calls) <= 32
    while not app._ui_queue.empty():
        app._drain_ui_queue()
    assert calls == list(range(100))
