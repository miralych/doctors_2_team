"""SlotDoc: one SQLite transaction per change, local clinic time."""

import csv
import io
import os
import re
import sqlite3
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
DB = os.getenv("SLOTDOC_DB", ROOT / "slotdoc.sqlite")
SCHEMA = """
CREATE TABLE IF NOT EXISTS doctors(doctor_id TEXT PRIMARY KEY, fio TEXT, specialty TEXT);
CREATE TABLE IF NOT EXISTS patients(patient_code TEXT PRIMARY KEY, fio TEXT, birth_year INT);
CREATE TABLE IF NOT EXISTS work_slots(doctor_id TEXT REFERENCES doctors, date TEXT,
 start_time TEXT, end_time TEXT, slot_minutes INT, break_start TEXT, break_end TEXT,
 PRIMARY KEY(doctor_id,date));
CREATE TABLE IF NOT EXISTS appointments(appt_id TEXT PRIMARY KEY, doctor_id TEXT REFERENCES doctors,
 slot_datetime TEXT, status TEXT CHECK(status IN ('booked','completed','canceled')),
 patient_code TEXT REFERENCES patients);
CREATE UNIQUE INDEX IF NOT EXISTS occupied ON appointments(doctor_id,slot_datetime)
 WHERE status!='canceled';
CREATE TABLE IF NOT EXISTS audit(ts TEXT, actor TEXT, action TEXT, target TEXT, reason TEXT);
"""


@contextmanager
def transaction(write=False):
    with closing(sqlite3.connect(DB)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def require(ok, message, code=422):
    if not ok:
        raise HTTPException(code, message)


def log(db, actor, action, target, reason=""):
    db.execute(
        "INSERT INTO audit VALUES (?,?,?,?,?)",
        (datetime.now().isoformat(timespec="seconds"), actor, action, target, reason),
    )


def grid(row):
    def stamp(value):
        require(re.fullmatch(r"[0-9]{2}:[0-9]{2}", value), "Время: ЧЧ:ММ")
        return datetime.strptime(row["date"] + "T" + value, "%Y-%m-%dT%H:%M")

    start, end = stamp(row["start_time"]), stamp(row["end_time"])
    minutes = int(row["slot_minutes"])
    require(5 <= minutes <= 720 and start < end, "Проверьте смену и длительность")
    a = b = end
    if row["break_start"] or row["break_end"]:
        a, b = stamp(row["break_start"]), stamp(row["break_end"])
        require(start <= a < b <= end, "Неверный перерыв")
    step = timedelta(minutes=minutes)
    result = []
    while start + step <= end:
        if start + step <= a or start >= b:
            result.append(start.isoformat(timespec="minutes"))
        start += step
    require(result, "В смене нет доступных слотов")
    return result


def insert(db, table, values):
    try:
        db.execute(
            f"INSERT INTO {table} VALUES ({','.join('?' * len(values))})", values
        )
    except sqlite3.IntegrityError:
        raise HTTPException(
            409, "Слот занят, ключ повторяется или не найден врач/пациент"
        )


def book(db, values):
    _, doctor, when, status, _ = values
    shift = db.execute(
        "SELECT * FROM work_slots WHERE doctor_id=? AND date=?", (doctor, when[:10])
    ).fetchone()
    require(shift and when in grid(shift), "Время вне сетки или перерыв")
    require(status in ("booked", "completed", "canceled"), "Неверный статус")
    if status == "completed":
        require(datetime.fromisoformat(when) <= datetime.now(), "Приём ещё не начался")
    insert(db, "appointments", values)


def load(db, table, text):
    require(
        table in ("doctors", "patients", "work_slots", "appointments"),
        "Неизвестный CSV",
    )
    columns = list(db.execute(f"PRAGMA table_info({table})"))
    keys = [r["name"] for r in columns if r["pk"]]
    where = " AND ".join(f"{key}=?" for key in keys)
    rows = csv.DictReader(io.StringIO(text), strict=True)
    require(rows.fieldnames == [r["name"] for r in columns], "Проверьте заголовок CSV")
    count = 0
    for row in rows:
        try:
            require(
                None not in row
                and all(
                    v is not None
                    and len(v) <= 100
                    and (v.strip() or k.startswith("break_"))
                    and not v.startswith(("=", "+", "-", "@"))
                    for k, v in row.items()
                ),
                "Неверные поля",
            )
            if table == "appointments":
                require(
                    re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}", row["appt_id"]),
                    "Неверный код записи",
                )
            if table == "work_slots":
                require(
                    row["slot_minutes"].isdigit()
                    and str(int(row["slot_minutes"])) == row["slot_minutes"],
                    "Длительность: целые минуты",
                )
                grid(row)
                require(
                    date.fromisoformat(row["date"]).isoformat() == row["date"],
                    "Дата: ГГГГ-ММ-ДД",
                )
            old = db.execute(
                f"SELECT * FROM {table} WHERE {where}", [row[k] for k in keys]
            ).fetchone()
            values = list(row.values())
            if old:
                require(
                    list(map(str, old)) == values,
                    "Ключ уже существует с другими данными",
                    409,
                )
                continue
            if table == "appointments":
                book(db, values)
            else:
                insert(db, table, values)
            count += 1
        except (ValueError, HTTPException) as exc:
            raise HTTPException(
                getattr(exc, "status_code", 422),
                f"Строка {rows.line_num}: {getattr(exc, 'detail', 'неверная дата или время')}",
            )
    if count:
        log(db, "admin", "Импорт", table, str(count))
    return count


@asynccontextmanager
async def lifespan(app):
    with transaction() as db:
        db.executescript(SCHEMA)
    with transaction(True) as db:
        if not db.execute("SELECT 1 FROM doctors").fetchone():
            for name in ("doctors", "patients", "work_slots", "appointments"):
                load(
                    db,
                    name,
                    (ROOT / "data" / "sample" / (name + ".csv")).read_text(
                        encoding="utf-8"
                    ),
                )
    yield


app = FastAPI(title="SlotDoc", lifespan=lifespan)


@app.post("/api/import/{table}")
async def upload(table: str, request: Request, x_role: str = Header()):
    require(x_role == "admin", "Только администратор", 403)
    require(table in ("work_slots", "appointments"), "Неизвестный CSV")
    body = await request.body()
    require(len(body) <= 1_000_000, "Файл больше 1 МБ")
    try:
        with transaction(True) as db:
            return {"added": load(db, table, body.decode("utf-8-sig"))}
    except (UnicodeError, csv.Error):
        raise HTTPException(422, "Нужен CSV в UTF-8")


class Operation(BaseModel):
    action: str
    doctor: str = ""
    when: str = ""
    patient: str = ""
    id: str = ""
    reason: str = Field("", max_length=150)


@app.post("/api/visit")
def visit(op: Operation, x_role: str = Header()):
    require(x_role == "desk", "Только регистратура", 403)
    require(op.action in ("book", "cancel", "move", "complete"), "Неизвестная операция")
    doctor, patient = op.doctor, op.patient
    with transaction(True) as db:
        if op.action != "book":
            old = db.execute(
                "SELECT * FROM appointments WHERE appt_id=? AND status='booked'",
                (op.id,),
            ).fetchone()
            require(old, "Запись уже изменена", 409)
            doctor, patient = old["doctor_id"], old["patient_code"]
            status = "canceled"
            if op.action == "complete":
                require(
                    datetime.fromisoformat(old["slot_datetime"]) <= datetime.now(),
                    "Приём ещё не начался",
                )
                status = "completed"
            else:
                require(op.reason.strip(), "Укажите причину")
                require(
                    op.action != "move" or op.when != old["slot_datetime"],
                    "Выберите другое время",
                )
            db.execute(
                "UPDATE appointments SET status=? WHERE appt_id=?", (status, op.id)
            )
            log(db, x_role, op.action, op.id, op.reason)
        if op.action in ("book", "move"):
            key = uuid4().hex
            book(db, [key, doctor, op.when, "booked", patient])
            log(db, x_role, "book", key, op.id if op.action == "move" else "")
    return {"ok": True}


def schedule(db, start, end, doctor, specialty, role):
    require(role in ("desk", "admin", "doctor"), "Выберите роль", 403)
    require(start <= end, "Проверьте даты")
    doctors = [
        dict(d)
        for d in db.execute("SELECT * FROM doctors")
        if role != "doctor" or d["doctor_id"] == "D1"
    ]
    allowed = {
        d["doctor_id"]: d
        for d in doctors
        if (not doctor or doctor == d["doctor_id"])
        and (not specialty or specialty == d["specialty"])
    }
    visits = {}
    for a in db.execute(
        "SELECT * FROM appointments WHERE substr(slot_datetime,1,10) BETWEEN ? AND ?",
        (start.isoformat(), end.isoformat()),
    ):
        visits.setdefault((a["doctor_id"], a["slot_datetime"][:10]), []).append(dict(a))
    result = []
    for shift in db.execute(
        "SELECT * FROM work_slots WHERE date BETWEEN ? AND ? ORDER BY date,doctor_id",
        (start.isoformat(), end.isoformat()),
    ):
        doc = shift["doctor_id"]
        if doc not in allowed:
            continue
        times = grid(shift)
        records = visits.get((doc, shift["date"]), [])
        active = {a["slot_datetime"]: a for a in records if a["status"] != "canceled"}
        result.append(
            {
                **dict(shift),
                **allowed[doc],
                "times": times,
                "active": active,
                "slots_total": len(times),
                "slots_booked": len(active),
                "slots_canceled": len(records) - len(active),
                "utilization": round(100 * len(active) / len(times), 2),
            }
        )
    return doctors, result


@app.get("/api/schedule")
def read(
    start: date,
    end: date,
    x_role: str = Header(),
    doctor: str = "",
    specialty: str = "",
):
    with transaction() as db:
        doctors, rows = schedule(db, start, end, doctor, specialty, x_role)
        return {
            "doctors": doctors,
            "rows": rows,
            "patients": [r[0] for r in db.execute("SELECT patient_code FROM patients")]
            if x_role == "desk"
            else [],
            "audit": [
                dict(r)
                for r in db.execute("SELECT * FROM audit ORDER BY rowid DESC LIMIT 100")
            ]
            if x_role == "admin"
            else [],
        }


@app.get("/api/report")
def report(
    start: date,
    end: date,
    x_role: str = Header(),
    doctor: str = "",
    specialty: str = "",
):
    with transaction() as db:
        _, rows = schedule(db, start, end, doctor, specialty, x_role)
    buf = io.StringIO()
    out = csv.DictWriter(
        buf,
        ["doctor_id", "date", "slots_total", "slots_booked", "utilization"],
        extrasaction="ignore",
    )
    out.writeheader()
    out.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv")


app.mount("/", StaticFiles(directory=ROOT / "src/static", html=True))
