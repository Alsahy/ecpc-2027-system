import unittest
from unittest.mock import patch

from api.data import team


class DigestRedisAtomicityTests(unittest.TestCase):
    @patch("api.data.team.redis_command", return_value=1)
    def test_store_atomically_adds_new_digest_to_index(self, redis_call):
        created = team.store_digest_if_absent(
            "digest:item:key",
            "digest:index:2026-12-05",
            '{"id":"abc"}',
            3600,
            "abc",
        )

        self.assertTrue(created)
        command = redis_call.call_args.args[0]
        self.assertEqual(command[0], "EVAL")
        self.assertEqual(command[2], "2")
        self.assertEqual(command[3:5], [
            "digest:item:key",
            "digest:index:2026-12-05",
        ])
        self.assertIn("SET", command[1])
        self.assertIn("SADD", command[1])
        self.assertIn("EXPIRE", command[1])

    @patch("api.data.team.redis_command", return_value=0)
    def test_duplicate_digest_is_not_counted_as_stored(self, redis_call):
        created = team.store_digest_if_absent(
            "digest:item:key", "digest:index:date", "{}", 3600, "abc"
        )

        self.assertFalse(created)
        redis_call.assert_called_once()

    @patch("api.data.team.secrets.token_urlsafe", return_value="unique-lock-token")
    @patch("api.data.team.redis_command", return_value="OK")
    def test_lock_uses_unique_owner_token_and_ttl(self, redis_call, token_factory):
        token = team.acquire_digest_lock("lock:key")

        self.assertEqual(token, "unique-lock-token")
        command = redis_call.call_args.args[0]
        self.assertEqual(command, [
            "SET", "lock:key", "unique-lock-token",
            "NX", "EX", team.DIGEST_LOCK_TTL_SECONDS,
        ])
        token_factory.assert_called_once_with(32)

    @patch("api.data.team.secrets.token_urlsafe", return_value="unique-lock-token")
    @patch("api.data.team.redis_command", return_value=None)
    def test_lock_contention_returns_no_token(self, redis_call, token_factory):
        self.assertIsNone(team.acquire_digest_lock("lock:key"))
        redis_call.assert_called_once()

    @patch("api.data.team.redis_command", return_value=1)
    def test_release_is_atomic_and_checks_lock_ownership(self, redis_call):
        team.release_digest_lock("lock:key", "owner-token")

        command = redis_call.call_args.args[0]
        self.assertEqual(command[0:3], [
            "EVAL", team.DIGEST_RELEASE_LOCK_SCRIPT, "1"
        ])
        self.assertEqual(command[3:], ["lock:key", "owner-token"])
        self.assertIn("GET", command[1])
        self.assertIn("DEL", command[1])
        self.assertIn("ARGV[1]", command[1])


if __name__ == "__main__":
    unittest.main()
