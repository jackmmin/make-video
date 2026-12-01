import sys
import time

import anyio
import pytest
from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.services.jobs import JobManager
from app.api.routes import MediaResponse
from app.main import create_app


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path, profiles_dir=tmp_path / "p", render_workers=2)
    with TestClient(create_app(settings)) as c:
        yield c


def wait_for(client, job_id, *states, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in states or job["status"] == "failed":
            return job
        time.sleep(0.3)
    raise TimeoutError(job)


def test_full_flow_upload_plan_render_download(client, sample_video):
    assert {p["label"] for p in client.get("/api/profiles").json()} == {"16:9", "9:16"}

    data = sample_video.read_bytes()
    res = client.post(
        "/api/jobs",
        files=[("files", ("b.mp4", data, "video/mp4")), ("files", ("a.mp4", data, "video/mp4"))],
        data={"profile": "landscape", "target_duration": "20"},
    )
    assert res.status_code == 201
    job_id = res.json()["id"]

    job = wait_for(client, job_id, "planned")
    assert job["status"] == "planned", job.get("error")
    assert [s["name"] for s in job["sources"]] == ["b.mp4", "a.mp4"]  # upload order is edit order
    assert job["sources"][1]["offset"] == pytest.approx(job["sources"][0]["duration"])
    assert job["total_duration"] == pytest.approx(2 * job["sources"][0]["duration"])
    assert job["plan"]["clips"] and "media" not in job
    assert client.get(f"/api/jobs/{job_id}/sources/1").status_code == 200
    assert client.get(f"/api/jobs/{job_id}/sources/2").status_code == 404
    dl = client.get(f"/api/jobs/{job_id}/sources/0?download=true")
    assert dl.status_code == 200 and "b.mp4" in dl.headers["content-disposition"]

    # cheap re-plan on the cached analysis with a different budget
    replanned = client.post(f"/api/jobs/{job_id}/plan", json={"target_duration": 12}).json()
    assert replanned["plan"]["total_duration"] <= 12

    assert client.post(f"/api/jobs/{job_id}/render", json={"clips": [{"start": 0, "end": 9999}]}).status_code == 422
    assert client.post(f"/api/jobs/{job_id}/render", json={"clips": replanned["plan"]["clips"]}).status_code == 202
    assert wait_for(client, job_id, "done")["status"] == "done"

    out = client.get(f"/api/jobs/{job_id}/output")
    assert out.status_code == 200 and len(out.content) > 1000


def test_job_list_newest_first_with_queue_position(client, sample_video):
    data = sample_video.read_bytes()
    form = {"profile": "portrait", "target_duration": "20"}
    first = client.post("/api/jobs", files=[("files", ("one.mp4", data, "video/mp4"))], data=form).json()
    second = client.post("/api/jobs", files=[("files", ("two.mp4", data, "video/mp4"))], data=form).json()
    # one worker: while the first job is still busy, the second waits behind it
    if client.get(f"/api/jobs/{first['id']}").json()["status"] in ("queued", "analyzing"):
        assert second["status"] == "queued" and second["queue_ahead"] >= 1

    listed = client.get("/api/jobs").json()
    assert [j["id"] for j in listed][:2] == [second["id"], first["id"]]
    assert all("plan" not in j for j in listed)
    assert listed[0]["names"] == ["two.mp4"] and listed[0]["created_at"] > 0

    for job_id in (first["id"], second["id"]):
        assert wait_for(client, job_id, "planned")["queue_ahead"] is None


def test_unknown_job_and_profile(client, sample_video):
    assert client.get("/api/jobs/nope").status_code == 404
    with sample_video.open("rb") as f:
        res = client.post(
            "/api/jobs", files={"files": ("a.mp4", f, "video/mp4")},
            data={"profile": "bogus", "target_duration": "60"},
        )
    assert res.status_code == 400


def test_upload_limits_reject_too_many_or_too_large(tmp_path):
    settings = Settings(data_dir=tmp_path, profiles_dir=tmp_path / "p", max_files=2, max_file_bytes=100)
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/limits").json() == {"max_files": 2, "max_file_bytes": 100}
        small = ("a.mp4", b"x" * 10, "video/mp4")
        form = {"profile": "landscape", "target_duration": "60"}
        res = c.post("/api/jobs", files=[("files", small)] * 3, data=form)
        assert res.status_code == 400 and "최대 2개" in res.json()["detail"]
        res = c.post("/api/jobs", files=[("files", ("big.mp4", b"x" * 101, "video/mp4"))], data=form)
        assert res.status_code == 400 and "big.mp4" in res.json()["detail"]


def test_default_upload_limits():
    s = Settings.from_env()
    assert s.max_files == 20 and s.max_file_bytes == 5 * 1024**3


def test_target_duration_is_required(client, sample_video):
    with sample_video.open("rb") as f:
        res = client.post("/api/jobs", files={"files": ("a.mp4", f, "video/mp4")}, data={"profile": "landscape"})
    assert res.status_code == 422


def test_delete_job_removes_all_files(client, sample_video, tmp_path):
    data = sample_video.read_bytes()
    form = {"profile": "landscape", "target_duration": "20"}
    job_id = client.post("/api/jobs", files=[("files", ("x.mp4", data, "video/mp4"))], data=form).json()["id"]
    job_dir = tmp_path / "jobs" / job_id
    if client.get(f"/api/jobs/{job_id}").json()["status"] in ("queued", "analyzing"):
        assert client.delete(f"/api/jobs/{job_id}").status_code == 409  # busy jobs are kept

    assert wait_for(client, job_id, "planned")["status"] == "planned"
    assert (job_dir / "timeline.json").exists()
    assert client.delete(f"/api/jobs/{job_id}").status_code == 204
    assert not job_dir.exists() and list((tmp_path / "jobs").iterdir()) == []
    assert client.get(f"/api/jobs/{job_id}").status_code == 404
    assert all(j["id"] != job_id for j in client.get("/api/jobs").json())
    assert client.delete(f"/api/jobs/{job_id}").status_code == 404


@pytest.mark.skipif(sys.platform != "win32", reason="open files only block folder removal on Windows")
def test_delete_job_while_source_is_streamed(client, sample_video, tmp_path, monkeypatch):
    """A paused <video> keeps the source open: deleting must still succeed and clean up afterwards."""
    monkeypatch.setattr(JobManager, "rename_retries", 2)
    monkeypatch.setattr(JobManager, "rename_retry_s", 0.05)
    monkeypatch.setattr(JobManager, "deferred_retry_s", 0.1)
    data = sample_video.read_bytes()
    form = {"profile": "landscape", "target_duration": "20"}
    job_id = client.post("/api/jobs", files=[("files", ("x.mp4", data, "video/mp4"))], data=form).json()["id"]
    assert wait_for(client, job_id, "planned")["status"] == "planned"
    jobs_dir = tmp_path / "jobs"
    marker = jobs_dir / f".deleted-{job_id}.pending"

    stream = (jobs_dir / job_id / "sources" / "000.bin").open("rb")  # what FileResponse holds open
    try:
        assert client.delete(f"/api/jobs/{job_id}").status_code == 204
        assert client.get(f"/api/jobs/{job_id}").status_code == 404
        assert all(j["id"] != job_id for j in client.get("/api/jobs").json())
        assert client.get(f"/api/jobs/{job_id}/sources/0").status_code == 404
        assert marker.exists() and (jobs_dir / job_id).exists()  # locked: removal deferred

        # a restart while still locked must not bring the job back
        restarted = Settings(data_dir=tmp_path, profiles_dir=tmp_path / "p", render_workers=2)
        with TestClient(create_app(restarted)) as other:
            assert all(j["id"] != job_id for j in other.get("/api/jobs").json())
    finally:
        stream.close()

    end = time.time() + 5
    while (jobs_dir / job_id).exists() and time.time() < end:
        time.sleep(0.1)
    assert not (jobs_dir / job_id).exists() and not marker.exists()
    assert list(jobs_dir.iterdir()) == []


def test_media_response_does_not_hold_file_while_client_stalls(tmp_path):
    """Paused players and proxies stop reading but keep the connection: the file must stay free."""
    folder = tmp_path / "job"
    folder.mkdir()
    path = folder / "000.bin"
    path.write_bytes(bytes(range(256)) * (4 * 4096))  # 4 MB
    response = MediaResponse(path, media_type="video/mp4")
    scope = {"type": "http", "method": "GET", "headers": [(b"range", b"bytes=0-")]}
    received: list[bytes] = []
    first_chunk, release = anyio.Event(), anyio.Event()

    async def receive():
        await anyio.sleep_forever()

    async def send(message):
        if message["type"] == "http.response.start":
            assert message["status"] == 206
        elif message["type"] == "http.response.body":
            received.append(message["body"])
            if len(received) == 1:
                first_chunk.set()
                await release.wait()  # client stopped reading

    async def main():
        async with anyio.create_task_group() as tg:
            tg.start_soon(response, scope, receive, send)
            await first_chunk.wait()
            moved = tmp_path / "moved"
            folder.rename(moved)  # fails on Windows if the file is still open
            moved.rename(folder)
            release.set()

    anyio.run(main)
    assert b"".join(received) == path.read_bytes()
