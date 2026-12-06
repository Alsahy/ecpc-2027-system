import json
import os
import unittest
from unittest.mock import patch

from api._lib import device_auth


class DevicePairingTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "SESSION_SECRET": "test-session-secret-with-more-than-32-bytes",
            "COACH_EMAIL": "coach@example.com"
        })
        self.env.start()
        self.redis = {}

        def fake_redis(command):
            operation = command[0]
            if operation == "SET":
                key, value = command[1], command[2]
                self.redis[key] = value
                return "OK"
            if operation == "GETDEL":
                return self.redis.pop(command[1], None)
            raise AssertionError(f"Unexpected Redis command: {command}")

        self.redis_patch = patch.object(
            device_auth, "redis_command", side_effect=fake_redis
        )
        self.redis_patch.start()
        self.member = {
            "member_id": "member-123",
            "team_id": "team-456",
            "name": "Trainee",
            "handle": "trainee123",
            "email": "trainee@example.com"
        }
        self.member_patch = patch.object(
            device_auth, "find_member_by_email", return_value=self.member
        )
        self.member_patch.start()

    def tearDown(self):
        self.member_patch.stop()
        self.redis_patch.stop()
        self.env.stop()

    def test_pairing_code_is_hmac_keyed_and_one_time(self):
        user = {
            "role": "trainee",
            "email": "trainee@example.com",
            "member_id": "member-123"
        }
        code = device_auth.create_device_pairing(user)
        pair_keys = [key for key in self.redis if key.startswith("device-pair:")]
        self.assertEqual(len(pair_keys), 1)
        self.assertNotIn(code, pair_keys[0])

        token, authorized = device_auth.exchange_device_pairing(code)
        self.assertTrue(token.startswith("ecpcd_"))
        self.assertEqual(authorized["member_id"], "member-123")
        self.assertFalse(self.redis.get(pair_keys[0]))

        with self.assertRaises(device_auth.InvalidDevicePairing):
            device_auth.exchange_device_pairing(code)

    def test_pairing_rejects_changed_member_identity(self):
        code = device_auth.create_device_pairing({
            "role": "trainee",
            "email": "trainee@example.com",
            "member_id": "member-123"
        })
        changed_member = {**self.member, "member_id": "member-replaced"}
        with patch.object(
            device_auth, "find_member_by_email", return_value=changed_member
        ):
            with self.assertRaises(device_auth.InvalidDevicePairing):
                device_auth.exchange_device_pairing(code)

    def test_pairing_rejects_malformed_code(self):
        with self.assertRaises(device_auth.InvalidDevicePairing):
            device_auth.exchange_device_pairing("not-a-pairing-code")


if __name__ == "__main__":
    unittest.main()
