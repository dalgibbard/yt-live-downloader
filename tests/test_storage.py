import json
import sqlite3

from yt_live_downloader.storage import DownloadStore


def test_store_persists_jobs(tmp_path):
    root = tmp_path / "downloads"
    first_store = DownloadStore(root)
    job = first_store.create("https://youtu.be/abc123")
    first_store.update(job["id"], title="Persistent title", custom_title=True)
    first_store.close()

    second_store = DownloadStore(root)
    assert second_store.get(job["id"])["title"] == "Persistent title"
    second_store.close()


def test_store_round_trips_unicode_titles_exactly(tmp_path):
    root = tmp_path / "downloads"
    title = "日本語 Cafe\N{COMBINING ACUTE ACCENT} 👩🏽\N{ZERO WIDTH JOINER}💻"
    first_store = DownloadStore(root)
    job = first_store.create("https://youtu.be/abc123")
    first_store.update(job["id"], title=title, custom_title=True)
    first_store.close()

    second_store = DownloadStore(root)
    assert second_store.get(job["id"])["title"] == title
    second_store.close()


def test_stale_attempt_cannot_update_current_job(tmp_path):
    store = DownloadStore(tmp_path / "downloads")
    job = store.create("https://youtu.be/abc123")
    store.update(job["id"], attempt=2)

    assert (
        store.update_for_attempt(job["id"], 1, state="downloading", downloaded_bytes=10)
        is None
    )
    assert store.get(job["id"])["downloaded_bytes"] == 0
    store.close()


def test_source_metadata_does_not_overwrite_custom_title(tmp_path):
    store = DownloadStore(tmp_path / "downloads")
    job = store.create("https://youtu.be/abc123")
    store.update(job["id"], title="My title", custom_title=True)
    store.update_source_metadata(
        job["id"],
        job["attempt"],
        source_title="YouTube title",
        source_id="abc123",
        thumbnail_url="https://i.ytimg.com/example.jpg",
    )

    updated = store.get(job["id"])
    assert updated["title"] == "My title"
    assert updated["source_title"] == "YouTube title"
    store.close()


def test_restart_preserves_queued_attempt_and_invalidates_active_attempt(tmp_path):
    store = DownloadStore(tmp_path / "downloads")
    queued = store.create("https://youtu.be/queued")
    active = store.create("https://youtu.be/active")
    store.update(active["id"], state="downloading", phase="downloading")

    restart_queue = {job["id"]: job for job in store.prepare_incomplete_for_restart()}

    assert restart_queue[queued["id"]]["attempt"] == queued["attempt"]
    assert restart_queue[active["id"]]["attempt"] == active["attempt"] + 1
    assert restart_queue[active["id"]]["state"] == "queued"
    store.close()


def test_legacy_metadata_is_imported_once(tmp_path):
    root = tmp_path / "downloads"
    root.mkdir()
    media = root / "Old_Title.mp4"
    media.write_bytes(b"media")
    (root / "downloads_metadata.json").write_text(
        json.dumps(
            [
                {
                    "id": "Old_Title",
                    "title": "Old Title",
                    "url": "https://youtu.be/abc123",
                    "status": "Finished",
                    "downloaded_bytes": 5,
                    "download_path": "downloads/Old_Title.mp4",
                }
            ]
        ),
        encoding="utf-8",
    )

    store = DownloadStore(root)
    imported = store.list()
    assert len(imported) == 1
    assert imported[0]["state"] == "completed"
    assert imported[0]["file_path"] == "Old_Title.mp4"
    store.close()

    reopened = DownloadStore(root)
    assert len(reopened.list()) == 1
    reopened.close()


def test_audio_only_flag_survives_a_reopen(tmp_path):
    root = tmp_path / "downloads"
    first_store = DownloadStore(root)
    job = first_store.create("https://youtu.be/abc123", audio_only=True)
    first_store.close()

    second_store = DownloadStore(root)
    assert second_store.get(job["id"])["audio_only"] is True
    second_store.close()


def test_legacy_database_gains_the_audio_only_column(tmp_path):
    root = tmp_path / "downloads"
    store = DownloadStore(root)
    job = store.create("https://youtu.be/abc123")
    store.close()

    # Simulate a database written before capture modes existed.
    connection = sqlite3.connect(store.db_path)
    connection.execute("ALTER TABLE downloads DROP COLUMN audio_only")
    connection.commit()
    connection.close()

    reopened = DownloadStore(root)
    assert reopened.get(job["id"])["audio_only"] is False
    added = reopened.create("https://youtu.be/def456", audio_only=True)
    assert added["audio_only"] is True
    reopened.close()


def test_derived_capture_keeps_its_source_job(tmp_path):
    root = tmp_path / "downloads"
    store = DownloadStore(root)
    parent = store.create("https://youtu.be/abc123")
    variant = store.create(
        "https://youtu.be/abc123", audio_only=True, derived_from=parent["id"]
    )
    store.close()

    reopened = DownloadStore(root)
    stored = reopened.get(variant["id"])
    assert stored["audio_only"] is True
    assert stored["derived_from"] == parent["id"]
    assert reopened.get(parent["id"])["derived_from"] is None
    reopened.close()


def test_legacy_database_gains_the_derived_from_column(tmp_path):
    root = tmp_path / "downloads"
    store = DownloadStore(root)
    job = store.create("https://youtu.be/abc123")
    store.close()

    # Simulate a database written before derived captures existed.
    connection = sqlite3.connect(store.db_path)
    connection.execute("ALTER TABLE downloads DROP COLUMN derived_from")
    connection.commit()
    connection.close()

    reopened = DownloadStore(root)
    assert reopened.get(job["id"])["derived_from"] is None
    added = reopened.create(
        "https://youtu.be/def456", audio_only=True, derived_from=job["id"]
    )
    assert added["derived_from"] == job["id"]
    reopened.close()


def test_settings_get_set_delete(tmp_path):
    store = DownloadStore(tmp_path / "downloads")
    assert store.get_setting("k") is None
    store.set_setting("k", "v")
    assert store.get_setting("k") == "v"
    store.set_setting("k", "v2")
    assert store.get_setting("k") == "v2"
    store.delete_setting("k")
    assert store.get_setting("k") is None
    store.close()
