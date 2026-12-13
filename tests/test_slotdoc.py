import csv
import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src import main

DESK = {"X-Role": "desk"}
ADMIN = {"X-Role": "admin"}
DOCTOR = {"X-Role": "doctor"}
DATES = "?start=2026-12-14&end=2026-12-20"
FREE = "2026-12-14T09:00"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB", tmp_path / "db.sqlite")
    with TestClient(main.app) as c:
        yield c


def rows(c, extra="", role=DESK):
    return c.get("/api/schedule" + DATES + extra, headers=role).json()["rows"]


def post(c, action="book", **changes):
    body = {"action": action, "doctor": "D1", "when": FREE, "patient": "P150"}
    return c.post("/api/visit", json={**body, **changes}, headers=DESK).status_code


def test_report(client):
    response = client.get("/api/report" + DATES, headers=DESK)
    reader = csv.DictReader(io.StringIO(response.text))
    assert reader.fieldnames == [
        "doctor_id",
        "date",
        "slots_total",
        "slots_booked",
        "utilization",
    ]
    result = list(reader)
    assert len(result) == 21 and sum(int(r["slots_total"]) for r in result) == 189
    assert sum(int(r["slots_booked"]) for r in result) == 128
    assert result[0]["utilization"] == "66.67"
    assert sum(r["slots_canceled"] for r in rows(client)) == 7
    assert len(rows(client, "&specialty=Терапевт")) == 14
    assert len(rows(client, "&doctor=D2")) == 7


def test_roles(client):
    assert not rows(client, "&doctor=D2", DOCTOR)
    assert (
        client.post("/api/visit", headers=DOCTOR, json={"action": "book"}).status_code
        == 403
    )
    assert client.post("/api/import/work_slots", headers=DESK).status_code == 403


@pytest.mark.parametrize(
    "fields",
    [
        {"doctor": "XX"},
        {"patient": "XX"},
        {"when": "2026-12-14T12:00"},
        {"when": "2026-12-14T14:00"},
        {"when": "2026-12-14T10:15"},
        {"when": "2026-12-14T09:30"},
    ],
)
def test_invalid(client, fields):
    assert post(client, **fields) in (409, 422)


def test_concurrent(client):
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _: post(client), range(2))) == [200, 409]


def test_move_cancel(client):
    assert post(client, "move", id="A001", reason="") == 422
    assert (
        post(client, "move", id="A001", reason="тест", when="2026-12-14T10:00") == 409
    )
    assert rows(client)[0]["slots_booked"] == 6
    assert post(client, "move", id="A001", reason="по просьбе", doctor="D2") == 200
    first = rows(client)[0]
    assert (
        first["slots_booked"] == 6 and first["active"][FREE]["patient_code"] == "P001"
    )
    assert (
        post(client, "cancel", id=first["active"][FREE]["appt_id"], reason="отказ")
        == 200
    )
    assert rows(client)[0]["slots_booked"] == 5
    audit = client.get("/api/schedule" + DATES, headers=ADMIN).json()["audit"]
    assert audit[0]["reason"] == "отказ" and audit[2]["action"] == "move"


@pytest.mark.parametrize("table", ["work_slots", "appointments"])
def test_repeat(client, table):
    response = client.post(
        "/api/import/" + table,
        headers=ADMIN,
        content=Path(f"data/sample/{table}.csv").read_bytes(),
    )
    assert response.json() == {"added": 0}


def test_csv_atomic(client):
    header = Path("data/sample/appointments.csv").read_text().splitlines()[0] + "\n"
    body = (
        header
        + "A200,D1,2026-12-14T09:00,booked,P150\nA201,D2,2026-12-14T09:00,unknown,P001\n"
    )
    assert (
        client.post("/api/import/appointments", headers=ADMIN, content=body).status_code
        == 422
    )
    assert post(client) == 200


def test_future_and_partial_break(client):
    header = Path("data/sample/work_slots.csv").read_text().splitlines()[0] + "\n"
    body = header + "D1,2099-01-01,09:00,11:20,30,09:45,10:15\n"
    assert client.post(
        "/api/import/work_slots", headers=ADMIN, content=body
    ).json() == {"added": 1}
    assert post(client, when="2099-01-01T09:30") == 422
    assert post(client, when="2099-01-01T11:00") == 422
    assert post(client, when="2099-01-01T10:30") == 200
    with main.transaction() as db:
        key = db.execute(
            "SELECT appt_id FROM appointments WHERE slot_datetime LIKE '2099%'"
        ).fetchone()[0]
    assert post(client, "complete", id=key) == 422


@pytest.mark.parametrize(
    "sample,table,code",
    [
        ("break", "appointments", 422),
        ("duplicate", "appointments", 409),
        ("status", "appointments", 422),
        ("shift", "work_slots", 422),
    ],
)
def test_negative_files(client, sample, table, code):
    before = rows(client)
    body = Path(f"data/sample/negative/{sample}.csv").read_bytes()
    response = client.post("/api/import/" + table, headers=ADMIN, content=body)
    assert response.status_code == code
    assert rows(client) == before
    with main.transaction() as db:
        assert db.execute("SELECT count(*) FROM work_slots").fetchone()[0] == 21
        assert db.execute("SELECT count(*) FROM appointments").fetchone()[0] == 135


def test_import_examples(client):
    for expected in (1, 0):
        for table, sample in [("work_slots", "shift"), ("appointments", "visit")]:
            body = Path(f"data/examples/{sample}.csv").read_bytes()
            assert client.post(
                "/api/import/" + table, headers=ADMIN, content=body
            ).json() == {"added": expected}
    result = client.get(
        "/api/schedule?start=2026-12-21&end=2026-12-21", headers=DESK
    ).json()["rows"]
    assert [(r["slots_booked"], r["slots_total"]) for r in result] == [(1, 5)]


def test_report_contract(client):
    result = client.get("/api/report" + DATES, headers=ADMIN)
    assert result.status_code == 200
    assert result.headers["content-type"].startswith("text/csv")
    assert (
        result.content.decode("utf-8").splitlines()
        == Path("data/report.csv").read_text().splitlines()
    )
