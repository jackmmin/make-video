import time

import pytest
from fastapi.testclient import TestClient

from app.core.settings import Settings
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
    assert {p["name"] for p in client.get("/api/profiles").json()} >= {"longform_highlight"}

    with sample_video.open("rb") as f:
        res = client.post(
            "/api/jobs", files={"file": ("sample.mp4", f, "video/mp4")},
            data={"profile": "longform_highlight", "target_duration": "20"},
        )
    assert res.status_code == 201
    job_id = res.json()["id"]

    job = wait_for(client, job_id, "planned")
    assert job["status"] == "planned", job.get("error")
    assert job["plan"]["clips"] and "path" not in job["media"]

    # cheap re-plan on the cached analysis with a different budget
    replanned = client.post(f"/api/jobs/{job_id}/plan", json={"target_duration": 12}).json()
    assert replanned["plan"]["total_duration"] <= 12

    assert client.post(f"/api/jobs/{job_id}/render", json={"clips": [{"start": 0, "end": 9999}]}).status_code == 422
    assert client.post(f"/api/jobs/{job_id}/render", json={"clips": replanned["plan"]["clips"]}).status_code == 202
    assert wait_for(client, job_id, "done")["status"] == "done"

    out = client.get(f"/api/jobs/{job_id}/output")
    assert out.status_code == 200 and len(out.content) > 1000


def test_unknown_job_and_profile(client, sample_video):
    assert client.get("/api/jobs/nope").status_code == 404
    with sample_video.open("rb") as f:
        res = client.post("/api/jobs", files={"file": ("a.mp4", f, "video/mp4")}, data={"profile": "bogus"})
    assert res.status_code == 400
