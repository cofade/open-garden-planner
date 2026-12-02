# Case study: saving into an ACL-protected Windows folder hung the app (#1148)

- **Symptom:** Saving a plan, template, plant list, or MP4 tour into a Windows ACL-protected directory (such as `C:\Program Files`) froze the UI for tens of seconds instead of reporting an immediate permission error.
- **Wrong theories:** Assumed `PermissionError` was raised immediately on the first temp-file open and that the UI freeze came from a Qt file dialog or antivirus scan.
- **Key evidence:** CPython's `tempfile.mkstemp()` catches `PermissionError` on Windows (`EACCES`) and retries with random filenames up to `os.TMP_MAX` (2,147,483,647) attempts when a directory denies create-file permission.
- **Root cause:** `core/plan_io.py`, `models/plant_lists.py`, and `ui/view3d/video_writer.py` all called `tempfile.mkstemp` in the destination folder.
- **Fix:** Centralized single-attempt exclusive creation (`os.open(..., O_WRONLY | O_CREAT | O_EXCL | O_BINARY, 0o600)`) with short fixed prefixes and `finally` cleanup in `models/atomic_io.py`, added store rollback + translated GUI refusal feedback, and pinned real Windows `icacls /deny` + `os.open` single-attempt tests in `tests/unit/test_atomic_io.py` (PF-LIF-14).
- **Lesson:** Never use `tempfile.mkstemp` / `NamedTemporaryFile` in user-chosen directories on Windows; always use a single-attempt `O_CREAT | O_EXCL` helper with a short fixed prefix.
