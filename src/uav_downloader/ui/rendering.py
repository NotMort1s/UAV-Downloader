"""Small helpers for avoiding redundant Tk geometry and paint requests."""


def configure_changed(widget, **options):
    changed = {key: value for key, value in options.items()
               if widget.cget(key) != value}
    if changed:
        widget.configure(**changed)


def window_size(window, event):
    scale = max(float(window._get_window_scaling()), 0.01)
    return (round(event.width / scale, 2),
            round(event.height / scale, 2), scale)


def fit_image_size(source, bounds):
    factor = min(1, bounds[0] / source[0], bounds[1] / source[1])
    return max(1, round(source[0] * factor)), max(1, round(source[1] * factor))
