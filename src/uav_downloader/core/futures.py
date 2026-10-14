"""Non-blocking barriers for commands owned by different desktop services."""
from concurrent.futures import Future
import threading


def all_completed(futures):
    """Finish after every input, preserving any error without blocking a caller."""
    futures = tuple(futures)
    result = Future()
    lock = threading.Lock()

    def completed(_=None):
        with lock:
            if result.done() or not all(future.done() for future in futures):
                return
            try:
                for future in futures:
                    future.result()
            except Exception as error:
                result.set_exception(error)
            else:
                result.set_result(True)

    for future in futures:
        future.add_done_callback(completed)
    completed()
    return result
