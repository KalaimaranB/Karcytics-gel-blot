"""Looking for dust in the lanes in a worker thread, so a full-size scan never stalls the window.

The session's quality checks see only the specks already found (its
``specks.in_background``); this runs the search through the SDK's
``submit_task``, one at a time, and once the session knows them calls
``found`` on the GUI thread, for the panel to refresh what reads the checks.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from karcytics_sdk.plugin.managed_task import FunctionalTask
from karcytics_sdk.plugin.tasks import TaskHandle, submit_task

from ...analysis.derive import SpeckJob
from ...analysis.session import BlotSession


class SpeckFinder:
    def __init__(
        self,
        session: BlotSession,
        found: Callable[[], None],
        logger: logging.Logger | logging.LoggerAdapter[Any],
    ) -> None:
        self.session, self._found, self._logger = session, found, logger
        session.specks.in_background = True  # the checks wait for this search from now on
        self._task: TaskHandle | None = None

    @property
    def busy(self) -> bool:
        return self._task is not None and not self._task.done

    def look(self) -> None:
        """Look for the open blot's specks, unless they are known or a search is under way."""
        if self.busy:
            return  # when it ends, it looks again
        job = self.session.specks.job()
        if job is None:
            return
        self._task = submit_task(
            FunctionalTask(job.run, "gel_blot", "Look for specks"),
            on_finished=lambda result: self._done(job, result),
            on_error=self._failed,
        )

    def _done(self, job: SpeckJob, result: dict[str, Any]) -> None:
        self._task = None
        self.session.specks.keep(job, result["result"])
        self._found()
        self.look()  # the lanes may have moved while it ran

    def _failed(self, message: str) -> None:
        """Say nothing about specks rather than that there are none; the next change looks again."""
        self._task = None
        self._logger.warning("Looking for specks failed: %s", message)

    def cleanup(self) -> None:
        """The panel is closing: drop the search in progress."""
        if self._task is not None:
            self._task.detach()
            self._task = None
