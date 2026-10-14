"""Scrollable containers that leave painting to Tk's outer event loop."""
import customtkinter as ctk


class ScrollableFrame(ctk.CTkScrollableFrame):
    """Avoid recursive idle processing while a scrollbar is being drawn.

    CustomTkinter 5.2/6.0 scrollbars call canvas.update_idletasks() from _draw,
    including for each scroll-region notification during a layout. That flushes
    the *whole* Tk interpreter, painting intermediate geometry and re-entering
    application layout callbacks. Tk already paints the canvas on return to its
    main loop. Suppress only this scrollbar canvas's explicit flush; keep its
    drawing, input bindings, scaling and theme handling unchanged.

    This adapter depends on CTkScrollableFrame's private scrollbar/canvas;
    exercise the GUI smoke checks when upgrading CustomTkinter.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._scrollbar._canvas.update_idletasks = self._defer_idle_flush

    @staticmethod
    def _defer_idle_flush():
        # Do not enqueue another idle callback: the normal Tk loop owns paint.
        pass
