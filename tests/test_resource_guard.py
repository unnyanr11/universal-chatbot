import asyncio

import pytest
from fastapi import HTTPException
from platform_api.database import Job
from platform_api.inference import OllamaProvider, ProviderUnavailable
from platform_api.resource_guard import Pressure, ResourceGuard, sample_pressure
from platform_api.semantic import semantic_retrieve
from platform_api.worker import run_once
from sqlalchemy import select
from test_foundation import auth
from test_knowledge import bot_id, upload_ready


def test_container_memory_cpu_and_unknown_probes(tmp_path):
    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 8388608 kB\nMemAvailable: 4194304 kB\n")
    (cgroup / "memory.max").write_text(str(1024**3))
    (cgroup / "memory.current").write_text(str(1000 * 1024**2))
    (cgroup / "memory.stat").write_text("inactive_file 0\n")
    (cgroup / "cpu.pressure").write_text("some avg10=51.00 avg60=0.00 avg300=0.00 total=0\n")
    assert sample_pressure(cgroup, meminfo).reasons == ["memory", "cpu"]
    (cgroup / "memory.stat").write_text(f"inactive_file {200 * 1024**2}\n")
    assert sample_pressure(cgroup, meminfo).reasons == ["cpu"]
    (cgroup / "memory.max").write_text("max")
    (cgroup / "cpu.pressure").unlink()
    assert sample_pressure(cgroup, meminfo).available_memory_mib == 4096
    assert not sample_pressure(cgroup, meminfo).reasons
    assert not sample_pressure(tmp_path / "absent", tmp_path / "absent").reasons


def test_guard_samples_at_most_every_five_seconds(monkeypatch):
    now = [0]
    samples = []

    def sampler():
        samples.append(now[0])
        return Pressure(16, 1024, 0) if len(samples) == 1 else Pressure(800, 1024, 0)

    guard = ResourceGuard(sampler=sampler, clock=lambda: now[0])
    monkeypatch.delenv("RUNTIME_RESOURCE_GUARD", raising=False)
    assert not guard.busy() and not samples
    monkeypatch.setenv("RUNTIME_RESOURCE_GUARD", "1")
    assert guard.busy() and guard.busy() and samples == [0]
    now[0] = 5
    assert not guard.busy() and samples == [0, 5]


def test_paused_worker_preserves_queued_job_and_skips_poll(setup):
    client, app = setup
    h = auth(client)
    assistant = bot_id(client, h)
    result = client.post(
        f"/v1/assistants/{assistant}/documents",
        headers=h,
        files={"file": ("hours.txt", b"Opening hours 09:00")},
    )
    assert result.status_code == 202
    doc = result.json()["id"]

    class NoDatabase:
        def begin(self):
            raise AssertionError("A paused idle worker must not poll")

    assert not run_once(NoDatabase(), maintenance=False, allow_ingestion=False)
    assert not run_once(app.state.sessions, allow_ingestion=False)
    with app.state.sessions() as db:
        job = db.scalar(select(Job).where(Job.document_id == doc))
        assert job.state == "queued" and job.attempts == 0
    assert run_once(app.state.sessions)
    with app.state.sessions() as db:
        assert db.scalar(select(Job).where(Job.document_id == doc)).state == "succeeded"


def test_semantic_pressure_falls_back_to_lexical_and_local_model_busy(setup, monkeypatch):
    client, app = setup
    h = auth(client)
    assistant = bot_id(client, h)
    upload_ready(client, app, h, assistant, "Warranty is twelve months.")
    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "test")
    monkeypatch.setattr("platform_api.semantic.guard.busy", lambda: True)
    root = f"/v1/assistants/{assistant}/search?q=warranty"
    assert client.get(root + "&method=semantic", headers=h).status_code == 503
    result = client.get(root + "&method=auto", headers=h)
    assert result.status_code == 200 and result.json()["method"] == "lexical"
    assert result.json()["items"]

    async def generate():
        provider = OllamaProvider("http://not-contacted", "model")
        with pytest.raises(ProviderUnavailable, match="RUNTIME_BUSY"):
            await provider.complete("test")
        with pytest.raises(ProviderUnavailable, match="RUNTIME_BUSY"):
            await anext(provider.stream("test"))

    asyncio.run(generate())


def test_embedding_gate_rejects_busy_and_releases_on_failure(monkeypatch):
    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "test")
    monkeypatch.setattr("platform_api.semantic.guard.busy", lambda: False)
    calls = []

    async def failed(*args):
        calls.append(1)
        raise ProviderUnavailable("test")

    monkeypatch.setattr("platform_api.semantic.embed_texts", failed)

    async def check():
        gate = asyncio.Semaphore(1)
        await gate.acquire()
        with pytest.raises(HTTPException, match="LOCAL_EMBEDDINGS_UNAVAILABLE"):
            await semantic_retrieve(None, "a", "q", "semantic", [], gate=gate)
        assert not calls and gate.locked()
        gate.release()
        with pytest.raises(HTTPException, match="LOCAL_EMBEDDINGS_UNAVAILABLE"):
            await semantic_retrieve(None, "a", "q", "semantic", [], gate=gate)
        assert calls == [1] and not gate.locked()

    asyncio.run(check())
