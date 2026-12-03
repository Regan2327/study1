from __future__ import annotations

import time

from fastapi.testclient import TestClient

import synaptiq.webapp as webapp


class FakeGeminiClient:
    def __init__(self, _api_key: str) -> None:
        pass

    def generate(self, _prompt: str) -> str:
        return '[{"front":"What is a cell?","back":"The basic unit of life."}]'

    def generate_with_file(self, _prompt: str, _path, _mime_type: str) -> str:
        return "Extracted lecture content."


def test_full_web_study_flow_is_authenticated_and_persistent(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SYNAPTIQ_PASSWORD", "private-test-password")
    monkeypatch.setenv("SYNAPTIQ_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("SYNAPTIQ_DB_PATH", str(tmp_path / "study.db"))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(webapp, "GeminiClient", FakeGeminiClient)

    with TestClient(webapp.create_app()) as client:
        page = client.get("/").text
        assert "Study workspace" in page
        assert 'aria-label="Study features"' in page
        for section in ("study-session", "course-library", "progress", "ai-tools"):
            assert f'href="#{section}"' in page
            assert f'id="{section}"' in page
        assert client.get("/api/library").status_code == 401
        assert client.get("/api/stats").status_code == 401
        assert client.post("/api/login", json={"password": "wrong"}).status_code == 401
        assert client.post(
            "/api/login", json={"password": "private-test-password"}
        ).status_code == 200
        assert client.get("/api/session").json() == {
            "authenticated": True,
            "gemini_configured": True,
        }

        course = client.post("/api/courses", json={"name": "Biology"}).json()
        lecture = client.post(
            f"/api/courses/{course['id']}/lectures",
            json={"title": "Cell structure"},
        ).json()
        imported = client.post(
            "/api/imports",
            data={"course_name": "Biology", "lecture_title": "Cell structure"},
            files={"files": ("cells.txt", b"Cells are the basic units of life.", "text/plain")},
        )
        assert imported.status_code == 202
        job_id = imported.json()["jobs"][0]["id"]

        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            job = next(
                item for item in client.get("/api/jobs").json()["jobs"] if item["id"] == job_id
            )
            if job["state"] in {"done", "failed"}:
                break
            time.sleep(0.02)
        assert job["state"] == "done"
        library = client.get("/api/library").json()
        assert library["courses"][0]["documents"][0]["title"] == "cells"

        generated = client.post(
            "/api/cards/generate",
            json={"course_id": course["id"], "lecture_id": lecture["id"], "count": 5},
        )
        assert generated.status_code == 200
        assert generated.json() == {"created": 1}
        card = client.get("/api/cards").json()["cards"][0]
        assert card["front"] == "What is a cell?"
        assert client.post(
            f"/api/cards/{card['id']}/review", json={"recalled": True}
        ).status_code == 200
        stats = client.get("/api/stats").json()
        assert stats["total_reviews"] == 1
        assert stats["recall_rate"] == 100.0
        assert stats["study_days"] == 1
        assert len(stats["daily_reviews"]) == 7
        assert "What is a cell?" in client.get("/api/export.csv").text
        assert client.post("/api/logout").json() == {"authenticated": False}
        assert client.get("/api/library").status_code == 401
