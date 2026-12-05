import logging

from streamcut_engine.logging_setup import setup_logging


def test_tokens_are_redacted_in_log_file(tmp_path):
    log_file = setup_logging(tmp_path)
    try:
        logging.getLogger("uvicorn.error").info('%s - "WebSocket /ws?token=%s" [accepted]', "127.0.0.1", "s3cret")
        for handler in logging.getLogger().handlers:
            handler.flush()
        text = log_file.read_text(encoding="utf-8")
        assert "s3cret" not in text
        assert "token=***" in text
    finally:
        setup_logging(None)


def test_job_lines_carry_the_task_id_also_from_worker_threads(tmp_path):
    import asyncio

    from streamcut_engine.tasks import TaskManager, run_in_thread

    log_file = setup_logging(tmp_path)
    try:
        async def job(progress) -> None:
            logging.getLogger("t").info("in the job")
            await run_in_thread(lambda _: logging.getLogger("t").info("in the worker thread"))

        async def main() -> str:
            m = TaskManager()
            info = m.submit("analysis", job)
            await m.wait(info.id)
            logging.getLogger("t").info("outside")
            return info.id

        task_id = asyncio.run(main())
        for handler in logging.getLogger().handlers:
            handler.flush()
        lines = log_file.read_text(encoding="utf-8").splitlines()
        tag = f"[analysis:{task_id}]"
        assert tag in next(x for x in lines if "in the job" in x)
        assert tag in next(x for x in lines if "in the worker thread" in x)
        assert "[-]" in next(x for x in lines if x.endswith("outside"))
    finally:
        setup_logging(None)
