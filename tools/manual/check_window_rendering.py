#!/usr/bin/env python
"""Offline Tk smoke/measurement for UAV-001, using an isolated user profile.

Run from the repository: python tools/manual/check_window_rendering.py browse
    --output <artifact-directory> [--source <checkout>/src] [--baseline]

Shows synthetic application windows; never browses sites or downloads media.
Programmatic scaling is not a substitute for physical mixed-DPI monitor tests.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', choices=('browse', 'watch'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source', type=Path,
                        default=Path(__file__).resolve().parents[2] / 'src')
    parser.add_argument('--baseline', action='store_true')
    parser.add_argument('--rows', type=int, default=0)
    parser.add_argument('--dpi-scales', action='store_true')
    parser.add_argument('--scenario', choices=('mixed', 'resize', 'move', 'theme', 'dpi'),
                        default='mixed')
    parser.add_argument('--download-tab', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.source.resolve()))
    original_cwd = Path.cwd()
    with tempfile.TemporaryDirectory(prefix='uav-render-check-') as profile:
        os.environ['APPDATA'] = profile
        os.chdir(profile)
        import tkinter as tk
        import customtkinter as ctk
        ctk.deactivate_automatic_dpi_awareness()
        from PIL import Image
        from uav_downloader.core import config, crashlog
        crashlog._base_dir = lambda: str(output)
        from uav_downloader.apps import browse, watch
        crashlog.install(show_dialog=False)
        sys.excepthook = sys.__excepthook__

        config.get_ui_lang = lambda: 'en'
        config.get_theme = lambda: 'dark'
        config.load_cf_overrides = lambda: None
        config.get_proxy_mode = lambda: 'direct'
        config.get_proxy_url = lambda: ''
        browse.CSV_PATH = str(Path(profile) / 'queue.csv')
        browse.ModernApp._start_initial_background_tasks = lambda self: None
        browse.ModernApp._load_categories = lambda self: None
        browse.ModernApp._clipboard_poll = lambda self: None
        thumbnail_calls = []

        def thumbnail(*args):
            thumbnail_calls.append(args)
            return Image.new('RGB', (300, 169), '#346879')

        browse._fetch_thumbnail = thumbnail
        watch.load_config = lambda: watch._default_config()
        watch.save_config = lambda *args: None
        watch.update_config = lambda *args, **kwargs: None
        watch.SmallToolApp._auto_start_worker = lambda self: None
        app = browse.ModernApp() if args.app == 'browse' else watch.SmallToolApp()
        errors, records, lags = [], [], []
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.geometry('1280x820+20+20')
        if args.app == 'browse':
            app._videos = [dict(url=f'https://example.test/video-{i}',
                                title=f'{i:02d} Synthetic title for wrapping and card layout ' * 2,
                                duration='10:00', thumbnail=f'image-{i}') for i in range(24)]
            app._selected_urls.add(app._videos[0]['url'])
            for i in range(args.rows):
                app._dlmgr.add_item(f'https://example.test/download-{i}', state='未完成')

        frames = [
            ('dark', 1, 1280), ('dark', 1, 980), ('dark', 1, 1080),
            ('dark', 1, 1500), ('light', 1, 1280),
        ]
        if args.dpi_scales:
            frames.extend([('light', 1.25, 1080), ('dark', 1.5, 1000), ('dark', 2, 980)])
        frames.append(('dark', 1, 1280))
        if args.scenario == 'resize':
            frames = [('dark', 1, width) for width in (1280, 980, 1080, 1500, 1280, 980)]
        elif args.scenario == 'move':
            frames = [('dark', 1, 1280)] * 6
        elif args.scenario == 'theme':
            frames = [(theme, 1, 1280) for theme in ('dark', 'light', 'dark', 'light')]
        elif args.scenario == 'dpi':
            frames = [('dark', scale, 1080) for scale in (1, 1.25, 1.5, 2, 1)]
        identities = {}
        image_ids = {}
        initial_requests = [0]
        ready_attempts = [0]
        index = [0]
        applied_theme = ['dark']
        applied_scale = [1]
        lag_start = [0]
        action_ms = [0]
        frame_started = [0]
        deadline = [time.perf_counter() + .025]

        def heartbeat():
            now = time.perf_counter()
            lags.append(max(0, now - deadline[0]) * 1000)
            deadline[0] = now + .025
            if not app._is_closing:
                app.after(25, heartbeat)

        def measure():
            theme, scale, width = frames[index[0]]
            elapsed = time.perf_counter() - frame_started[0]
            settled = abs(app.winfo_width() - round(width * scale)) <= 2
            if args.app == 'browse' and not args.download_tab:
                settled = settled and all(
                    data['title_lbl'].winfo_width() <= data['card'].winfo_width()
                    for data in app._card_widgets.values())
            if not settled and elapsed < 8:
                app.after(100, measure)
                return
            assert settled, f'geometry did not settle for width={width}, scale={scale}'
            record = dict(theme=theme, scale=scale, width=app.winfo_width(),
                          height=app.winfo_height(), action_ms=round(action_ms[0], 2),
                          sample_after_ms=round(elapsed * 1000, 2),
                          heartbeat_max_ms=round(max(lags[lag_start[0]:], default=0), 2))
            scroll = (app._dl_scroll if args.download_tab else app._grid_scroll
                      ) if args.app == 'browse' else app._settings_scroll
            view = scroll._parent_canvas.yview()
            assert all(abs(a - b) < .0001 for a, b in zip(view, scroll._scrollbar.get())), (
                'scrollbar thumb does not match viewport')
            record['scroll_view'] = view
            if args.app == 'browse':
                cards = app._card_widgets
                record['cards_replaced'] = sum(
                    data['card'] is not identities[url] for url, data in cards.items())
                record['thumbnail_requests'] = len(thumbnail_calls) - initial_requests[0]
                record['grid_columns'] = app._grid_columns
                record['download_rows'] = len(app._dl_rows)
                if not args.baseline:
                    assert record['cards_replaced'] == 0
                    assert record['thumbnail_requests'] == 0
                    assert all(data['thumb_lbl']._ctk_img_ref is image_ids[url]
                               for url, data in cards.items())
                    assert app._videos[0]['url'] in app._selected_urls
                    # Scroll viewport width is the usable width, not the root.
                    for data in cards.values():
                        if args.download_tab:
                            break
                        card = data['card']
                        assert card.winfo_x() >= 0
                        assert card.winfo_x() + card.winfo_width() <= app._grid_scroll.winfo_width() + 2
                        title = data['title_lbl']
                        assert title.winfo_width() <= card.winfo_width(), (
                            f'title={title.winfo_width()}, card={card.winfo_width()}, '
                            f'viewport={app._grid_scroll.winfo_width()}, target={width}, '
                            f'wrap={title.cget("wraplength")}, mapped={title.winfo_ismapped()}, '
                            f'parent={title.master.winfo_width()}')
            records.append(record)
            index[0] += 1
            if index[0] < len(frames):
                apply_frame()
            else:
                finish()

        def apply_frame():
            theme, scale, width = frames[index[0]]
            lag_start[0] = len(lags)
            started = time.perf_counter()
            frame_started[0] = started
            if theme != applied_theme[0]:
                ctk.set_appearance_mode(theme)
                applied_theme[0] = theme
            if scale != applied_scale[0]:
                ctk.set_widget_scaling(scale)
                ctk.set_window_scaling(scale)
                applied_scale[0] = scale
            x = 20 + 40 * index[0] if args.scenario == 'move' else 20
            app.geometry(f'{width}x820+{x}+20')
            action_ms[0] = (time.perf_counter() - started) * 1000
            app.after(900, lambda: app.after_idle(measure))

        def start():
            if args.app == 'browse':
                app._refresh_grid()
                if args.download_tab:
                    app._select_tab('download')
            app.after(1200, ready)

        def ready():
            if args.app == 'browse':
                if args.download_tab and len(app._dl_rows) < min(args.rows, browse.MAX_VISIBLE_ROWS):
                    if ready_attempts[0] >= 300:
                        raise AssertionError('download rows did not finish building')
                    ready_attempts[0] += 1
                    app.after(100, ready)
                    return
                missing = sum(not hasattr(data.get('thumb_lbl'), '_ctk_img_ref')
                              for data in app._card_widgets.values()) if not args.baseline else 0
                if missing and ready_attempts[0] < 30:
                    ready_attempts[0] += 1
                    app.after(100, ready)
                    return
                if missing:
                    raise AssertionError(f'{missing} thumbnails missing; requests={len(thumbnail_calls)}')
                identities.update({url: data['card'] for url, data in app._card_widgets.items()})
                if not args.baseline:
                    image_ids.update({url: data['thumb_lbl']._ctk_img_ref
                                      for url, data in app._card_widgets.items()})
                initial_requests[0] = len(thumbnail_calls)
                app._grid_scroll._parent_canvas.yview_moveto(.25)
            # Exclude startup/thumbnail warm-up from event-loop latency.
            deadline[0] = time.perf_counter() + .025
            app.after(25, heartbeat)
            apply_frame()

        def finish():
            report = dict(app=args.app, baseline=args.baseline,
                          python=sys.version, tkinter=app.tk.call('info', 'patchlevel'),
                          customtkinter=ctk.__version__, frames=records, errors=errors,
                          heartbeat_max_ms=round(max(lags, default=0), 2),
                          heartbeat_p95_ms=round(sorted(lags)[int(len(lags) * .95)], 2) if lags else 0,
                          rows=args.rows,
                          scenario=args.scenario, download_tab=args.download_tab,
                          limitations='DPI awareness disabled for deterministic logical sizes; programmatic scaling, no physical mixed-DPI drag or video capture.')
            (output / f'{args.app}.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
            app._on_close()

        # Fail fast on a callback assertion instead of leaving the smoke UI open.
        def on_error(*exc):
            errors.append(''.join(traceback.format_exception(*exc)))
            finish()

        app.report_callback_exception = on_error
        app.after(500, start)
        app.mainloop()
        os.chdir(original_cwd)
        if errors:
            raise SystemExit('\n'.join(errors))
        print(f'{args.app}: {len(records)} frames checked; report: {output / (args.app + ".json")}')


if __name__ == '__main__':
    main()
