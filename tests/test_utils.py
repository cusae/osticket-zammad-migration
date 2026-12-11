import unittest

from osticket_zammad_migration.utils import DEFAULT_STATE_MAP
from osticket_zammad_migration.utils import format_address
from osticket_zammad_migration.utils import make_valid_body_string
from osticket_zammad_migration.utils import map_state
from osticket_zammad_migration.utils import parse_recipients


class BodyTest(unittest.TestCase):
    def test_normal_body_is_kept(self):
        self.assertEqual(make_valid_body_string("<p>hello</p>"), "<p>hello</p>")

    def test_empty_and_whitespace_bodies_become_dash(self):
        for body in (None, "", "   ", "\n\t", "\xa0", "&nbsp;", " &nbsp; "):
            with self.subTest(body=body):
                self.assertEqual(make_valid_body_string(body), "-")


class RecipientsTest(unittest.TestCase):
    def test_list_values(self):
        self.assertEqual(
            parse_recipients('{"to": ["a@example.com", "b@example.com"]}'),
            {"to": "a@example.com, b@example.com"},
        )

    def test_dict_values(self):
        self.assertEqual(
            parse_recipients('{"cc": {"1": "a@example.com", "2": "b@example.com"}}'),
            {"cc": "a@example.com, b@example.com"},
        )

    def test_string_value_is_not_split_into_characters(self):
        self.assertEqual(
            parse_recipients('{"to": "a@example.com"}'),
            {"to": "a@example.com"},
        )

    def test_unknown_keys_are_ignored(self):
        self.assertEqual(parse_recipients('{"bcc": ["a@example.com"]}'), {})

    def test_invalid_json_returns_empty(self):
        self.assertEqual(parse_recipients("not json"), {})


class StateTest(unittest.TestCase):
    def test_known_state(self):
        self.assertEqual(map_state("closed"), "closed")

    def test_unknown_state_falls_back_to_open(self):
        self.assertEqual(map_state("something-new"), "open")

    def test_override(self):
        self.assertEqual(map_state("closed", {"closed": "pending"}), "pending")

    def test_default_map_is_not_mutated(self):
        map_state("closed", {"closed": "pending"})
        self.assertEqual(DEFAULT_STATE_MAP["closed"], "closed")


class AddressTest(unittest.TestCase):
    def test_name_and_address(self):
        self.assertEqual(
            format_address("Alice", "alice@example.com"),
            "Alice <alice@example.com>",
        )

    def test_address_only(self):
        self.assertEqual(format_address(None, "alice@example.com"), "alice@example.com")

    def test_missing_address(self):
        self.assertEqual(format_address("Alice", "nan"), "Alice")


if __name__ == "__main__":
    unittest.main()
