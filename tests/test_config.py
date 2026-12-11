import os
import unittest
from unittest.mock import patch

from osticket_zammad_migration.config import Config

BASE_ENV = {
    "ZAMMAD_URL": "https://zammad.example.com/api/v1/",
    "ZAMMAD_USERNAME": "agent@example.com",
    "ZAMMAD_TOKEN": "token",
    "OSTICKET_DB_USER": "osticket",
    "OSTICKET_PASSWORD": "secret",
}


class ConfigTest(unittest.TestCase):
    def test_defaults(self):
        with patch.dict(os.environ, BASE_ENV, clear=True):
            config = Config.from_env()
        self.assertEqual(config.zammad_group, "Users")
        self.assertEqual(config.mysql_host, "localhost")
        self.assertEqual(config.mysql_port, 3306)
        self.assertEqual(config.mysql_database, "osticket")
        self.assertEqual(config.state_map["closed"], "closed")

    def test_overrides(self):
        env = {
            **BASE_ENV,
            "ZAMMAD_GROUP": "Migration",
            "OSTICKET_DB_HOST": "db.example.com",
            "OSTICKET_DB_PORT": "3307",
            "OSTICKET_DB_NAME": "tickets",
            "MIGRATION_STATE_FILE": "/tmp/state.json",
            "ZAMMAD_STATE_MAP": '{"closed": "pending"}',
        }
        with patch.dict(os.environ, env, clear=True):
            config = Config.from_env()
        self.assertEqual(config.zammad_group, "Migration")
        self.assertEqual(config.mysql_host, "db.example.com")
        self.assertEqual(config.mysql_port, 3307)
        self.assertEqual(config.mysql_database, "tickets")
        self.assertEqual(str(config.state_file), "/tmp/state.json")
        self.assertEqual(config.state_map["closed"], "pending")

    def test_missing_required_variable(self):
        env = {key: value for key, value in BASE_ENV.items() if key != "ZAMMAD_TOKEN"}
        with (
            patch.dict(os.environ, env, clear=True),
            self.assertRaisesRegex(RuntimeError, "ZAMMAD_TOKEN"),
        ):
            Config.from_env()

    def test_invalid_port(self):
        env = {**BASE_ENV, "OSTICKET_DB_PORT": "x"}
        with (
            patch.dict(os.environ, env, clear=True),
            self.assertRaisesRegex(RuntimeError, "OSTICKET_DB_PORT"),
        ):
            Config.from_env()

    def test_invalid_state_map(self):
        env = {**BASE_ENV, "ZAMMAD_STATE_MAP": "[]"}
        with (
            patch.dict(os.environ, env, clear=True),
            self.assertRaisesRegex(TypeError, "ZAMMAD_STATE_MAP"),
        ):
            Config.from_env()


if __name__ == "__main__":
    unittest.main()
