from app.database import driver_url


def test_mysql_url_gets_pymysql_driver():
    """Railway's MySQL service exposes `mysql://…`, which SQLAlchemy maps to MySQLdb (not installed)."""
    url = driver_url("mysql://user:secret@containers-us-west.railway.app:6543/railway")
    assert url == "mysql+pymysql://user:secret@containers-us-west.railway.app:6543/railway"


def test_urls_with_driver_or_other_dialects_are_untouched():
    for url in (
        "mysql+pymysql://user:secret@127.0.0.1:3306/telconusa_scm",
        "sqlite://",
        "postgresql://user:secret@127.0.0.1:5432/db",
    ):
        assert driver_url(url) == url
