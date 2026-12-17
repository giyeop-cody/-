"""자동 점검 스케줄러 (APScheduler).

단일 머신 통합 모드에서 EdgeWorker를 주기적으로 실행한다.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from edge.worker import EdgeWorker

logger = logging.getLogger(__name__)

JOB_ID = "edge-cycle"


class InspectionScheduler:
    """주기적으로 EdgeWorker.run_cycle()을 호출한다.

    한 주기가 다음 주기 시작 시점까지 끝나지 않으면 겹쳐 실행하지 않고 건너뛴다
    (max_instances=1, coalesce=True).
    """

    def __init__(self, worker: EdgeWorker, tick_seconds: int = 5) -> None:
        self._worker = worker
        self._tick_seconds = tick_seconds
        self._scheduler = BackgroundScheduler()
        self._started = False

    @property
    def running(self) -> bool:
        return self._started

    def start(self) -> None:
        if self._started:
            return
        self._scheduler.add_job(
            self._run_cycle,
            trigger=IntervalTrigger(seconds=self._tick_seconds),
            id=JOB_ID,
            max_instances=1,
            coalesce=True,
            replace_existing=True,
            next_run_time=datetime.now() + timedelta(seconds=2),
        )
        self._scheduler.start()
        self._started = True

    def _run_cycle(self) -> None:
        try:
            delivered = self._worker.run_cycle()
            if delivered:
                logger.info("자동 점검 %d건 적재 완료", delivered)
        except Exception:
            logger.exception("자동 점검 주기 처리 실패")

    def shutdown(self) -> None:
        if self._started:
            self._scheduler.shutdown(wait=False)
            self._started = False
