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
