import unittest
from unittest.mock import patch

import app
from psycopg.conninfo import conninfo_to_dict
from werkzeug.security import generate_password_hash


class FakeCursor:
    def __init__(self, account=None):
        self.account = account
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=()):
        self.params = params

    def fetchone(self):
        if self.account and self.params == (self.account["login_id"],):
            return self.account
        return None

    def fetchall(self):
        return []


class FakeConnection:
    def __init__(self, account=None):
        self._cursor = FakeCursor(account)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return self._cursor


class AuthenticationTests(unittest.TestCase):
    def test_database_connection_uses_environment_configuration(self):
        database_config = {
            "PGHOST": "db.example.test",
            "PGDATABASE": "test_database",
            "PGUSER": "test_user",
            "PGPASSWORD": "test_password",
            "PGSSLMODE": "verify-full",
            "PGCHANNELBINDING": "prefer",
        }

        with patch.dict("os.environ", database_config), patch(
            "app.psycopg.connect"
        ) as connect:
            app.get_connection()

        connection_settings = conninfo_to_dict(connect.call_args.args[0])
        self.assertEqual(connection_settings["host"], "db.example.test")
        self.assertEqual(connection_settings["dbname"], "test_database")
        self.assertEqual(connection_settings["user"], "test_user")
        self.assertEqual(connection_settings["password"], "test_password")
        self.assertEqual(connection_settings["sslmode"], "verify-full")
        self.assertEqual(connection_settings["channel_binding"], "prefer")

    def test_user_login_is_limited_to_own_reports(self):
        account = {
            "login_id": "7",
            "password_hash": generate_password_hash("correct-horse-battery"),
            "user_id": 7,
        }
        client = app.app.test_client()

        with patch.object(app, "get_connection", return_value=FakeConnection(account)):
            response = client.post(
                "/login",
                data={"login_id": "7", "password": "correct-horse-battery"},
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(client.get("/").location.endswith("/user/7"))
        self.assertEqual(client.get("/user/8").status_code, 403)
        self.assertEqual(client.get("/admin/users").status_code, 403)

    def test_admin_login_can_open_management(self):
        account = {
            "login_id": "Admin",
            "password_hash": generate_password_hash("another-correct-password"),
            "user_id": None,
        }
        client = app.app.test_client()

        with patch.object(app, "get_connection", return_value=FakeConnection(account)):
            response = client.post(
                "/login",
                data={"login_id": "Admin", "password": "another-correct-password"},
            )
        self.assertEqual(response.status_code, 302)

        with patch.object(app, "get_connection", return_value=FakeConnection()):
            self.assertEqual(client.get("/admin/users").status_code, 200)

    def test_invalid_password_is_rejected(self):
        account = {
            "login_id": "7",
            "password_hash": generate_password_hash("correct-horse-battery"),
            "user_id": 7,
        }
        client = app.app.test_client()

        with patch.object(app, "get_connection", return_value=FakeConnection(account)):
            response = client.post(
                "/login",
                data={"login_id": "7", "password": "incorrect"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("IDまたはパスワードが違います。".encode(), response.data)


if __name__ == "__main__":
    unittest.main()
