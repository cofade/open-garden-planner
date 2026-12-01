"""Phase 2 of a network tool: the fetch, off the Qt main thread, with one deadline (#834).

A tool that needs the network works in three phases (the ``ogp-agent-parity`` skill,
"Actions that use the network or take long"): a ``prepare_*`` operation on the main
thread, then :func:`fetch_off_main` here, then an apply operation on the main thread.
Both operations go through ``providers.call``; only the fetch runs here.

:func:`fetch_off_main` runs the fetch in a worker thread under ONE overall deadline
(the clients' own 10-second timeout is per request, and a search can ask three
databases, a companion list can page, a satellite mosaic is up to nine requests). When
the deadline passes, or the call is cancelled because the server stops, the cancel
flag the fetch polls is set and the tool call ends with a clear error; the abandoned
worker finishes on its own and its answer is dropped, so nothing is ever applied
after the call has ended. The main thread is never held: ``MainThreadBridge``'s
timeout is not lengthened for a request.

Qt-free: this module imports nothing from PyQt6, ``ui`` or ``app``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import TypeVar

import anyio

from open_garden_planner.services.network_fetch import NetworkFetchError

logger = logging.getLogger(__name__)

T = TypeVar("T")

#: The overall deadline of a plant search, a species detail or a companion fetch.
PLANT_FETCH_TIMEOUT_S = 60.0
#: The overall deadline of a satellite fetch (a mosaic is up to nine requests).
SATELLITE_FETCH_TIMEOUT_S = 120.0


async def fetch_off_main(
    fetch: Callable[[Callable[[], bool]], T], *, timeout_s: float, what: str
) -> T:
    """Run ``fetch(cancelled)`` in a worker thread and return its answer.

    Args:
        fetch: The phase-2 function. It receives ``cancelled``, a no-argument callable
            that turns true once the call has timed out or been cancelled; a fetch that
            makes several requests polls it between them.
        timeout_s: The overall deadline, in seconds.
        what: What is fetched, for the timeout's sentence ("the plant search").

    Raises:
        ValueError: the fetch failed (its own safe sentence, never a lower layer's text,
            which can hold a request URL with the key) or did not finish in time.
    """
    cancelled = threading.Event()
    try:
        with anyio.fail_after(timeout_s):
            return await anyio.to_thread.run_sync(
                lambda: fetch(cancelled.is_set), abandon_on_cancel=True
            )
    except TimeoutError:
        raise ValueError(
            f"{what} did not finish within {timeout_s:g} seconds; nothing was changed. "
            "The service may be slow or unreachable: try again later."
        ) from None
    except NetworkFetchError as error:
        raise ValueError(error.message) from None
    except Exception as error:
        # Never the exception's text: it can carry the request URL and the key in it.
        logger.warning("%s failed unexpectedly (%s)", what, type(error).__name__)
        raise ValueError(f"{what} failed unexpectedly; nothing was changed.") from None
    finally:
        cancelled.set()
