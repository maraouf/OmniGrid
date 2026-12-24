"""Restoring a backup really brings the old data back, in the running app."""
from __future__ import annotations

from tests.support import run_isolated


def test_restore_undoes_everything_written_after_the_backup(tmp_path):
    run_isolated(tmp_path, r'''
from logic import backups
import tempfile
from logic.db import get_setting, set_setting
dirs = []
real = tempfile.TemporaryDirectory
def spy(*a, **k):
    dirs.append(k.get("dir")); return real(*a, **k)
set_setting("webmin_user", "before")
name = backups.create_backup()["name"]
set_setting("webmin_user", "after")
held = sqlite3.connect(os.environ["DB_PATH"])          # keeps the write-ahead log on disk
held.execute("CREATE TABLE later (x)"); held.executemany("INSERT INTO later VALUES (?)", [(i,) for i in range(2000)]); held.commit()
assert get_setting("webmin_user") == "after"
tempfile.TemporaryDirectory = spy
r = J("POST", f"/api/backups/{name}/restore")
assert r.status_code == 200, r.text
assert get_setting("webmin_user") == "before"
assert sql("SELECT COUNT(*) FROM sqlite_master WHERE name='later'") == [(0,)]
assert sql("SELECT COUNT(*) FROM history WHERE op_type='backup_restore'") == [(1,)]
assert os.path.dirname(os.environ["DB_PATH"]) in dirs, dirs
''')


def test_a_bad_backup_is_refused_and_changes_nothing(tmp_path):
    run_isolated(tmp_path, r'''
import io, json, zipfile
from logic import backups
from logic.db import get_setting, set_setting
name = backups.create_backup()["name"]
with zipfile.ZipFile(backups.backup_path(name)) as z: good = z.read("omnigrid.db")
set_setting("webmin_user", "mine")
other = os.path.join(os.path.dirname(os.environ["DB_PATH"]), "other.db")
o = sqlite3.connect(other); o.execute("CREATE TABLE t (a)"); o.commit(); o.close()
with open(other, "rb") as f: foreign = f.read()
damaged = bytearray(good); damaged[len(good) // 3:len(good) // 3 + 40960] = b"\xff" * 40960
def packed(db):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as w: w.writestr("omnigrid.db", db)
    return b.getvalue()
before = len(backups.list_backups())
for blob in (b"hello", packed(b""), packed(b"x" * 5000), packed(foreign), packed(good[:len(good) // 2]), packed(bytes(damaged))):
    r = c.post("/api/backups/restore", files={"file": ("bad.zip", blob, "application/zip")}, headers=H)
    assert r.status_code == 400, (r.status_code, r.text)
    assert get_setting("webmin_user") == "mine"
assert len(backups.list_backups()) == before, "a refused file leaves no safety copy behind"
''')


def test_an_uploaded_restore_leaves_an_audit_row(tmp_path):
    run_isolated(tmp_path, r'''
from logic import backups
name = backups.create_backup()["name"]
with open(backups.backup_path(name), "rb") as f:
    r = c.post("/api/backups/restore", files={"file": ("mine.zip", f, "application/zip")}, headers=H)
assert r.status_code == 200, r.text
assert sql("SELECT target_name, actor FROM history WHERE op_type='backup_restore'") == [("mine.zip", "admin1")]
''')
