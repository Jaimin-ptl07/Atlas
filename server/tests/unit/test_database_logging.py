from app.shared.database.session import get_async_engine


def test_database_errors_do_not_include_parameters():
    """Parameters hold action input, and unhandled errors reach the log."""
    assert get_async_engine().sync_engine.hide_parameters
