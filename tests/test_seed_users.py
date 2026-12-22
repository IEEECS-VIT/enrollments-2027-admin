import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.admin.users import batch_create_users
from app.db.repository import UsersRepository
from devtools.seed_users import main, read_rows
from test_repositories import MemoryDatabase


class SeedUsersTests(unittest.TestCase):
    def test_csv_validation_and_profile_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "students.csv"
            path.write_text(
                "reg_no,email,name\n25bce1234,student@example.com, Student \n"
                "25BCE1235,missing,Other\n", encoding="utf-8"
            )
            with contextlib.redirect_stderr(io.StringIO()) as errors:
                rows, invalid = read_rows(path)
            self.assertEqual(invalid, 1)
            self.assertIn("Row 3: invalid email", errors.getvalue())
            db = MemoryDatabase()
            users = UsersRepository(db)
            with patch("firebase_admin.auth.create_user", return_value=SimpleNamespace(uid="firebase-uid")) as create:
                result = batch_create_users([item for _, item in rows], users)
                again = batch_create_users([item for _, item in rows], users)
            self.assertEqual((result.created, again.skipped), (1, 1))
            create.assert_called_once()
            profile = db.get_item("USER#firebase-uid", "PROFILE")
            self.assertEqual(profile["firebase_uid"], "firebase-uid")
            self.assertEqual(profile["GSI5PK"], "FIREBASE#firebase-uid")
            self.assertEqual(profile["reg_no"], "25BCE1234")
            self.assertEqual(profile["name"], "Student")
            self.assertEqual(profile["email"], "student@example.com")
            self.assertTrue(profile["created_at"] and profile["last_modified_at"])
            self.assertNotIn("username", profile)
            self.assertNotIn("mobile_no", profile)
            self.assertIsNone(users.get_user("firebase-uid").username)
            self.assertIsNone(users.get_user("firebase-uid").mobile_no)
            self.assertEqual(len(db.items), 3)
            current = users.get_user("firebase-uid")
            users.update_profile(current, current.model_copy(update={"name": "Updated"}))
            self.assertNotIn("mobile_no", db.get_item("USER#firebase-uid", "PROFILE"))

    def test_dry_run_never_initializes_services(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "students.csv"
            path.write_text("name,reg_no,email\nStudent,25BCE1234,student@example.com\n")
            with patch("devtools.seed_users.init_firebase") as firebase, patch("devtools.seed_users.Database") as database, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main([str(path)]), 0)
            firebase.assert_not_called()
            database.assert_not_called()


if __name__ == "__main__":
    unittest.main()
