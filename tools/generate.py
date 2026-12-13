"""Rebuild the synthetic week. Run from repository root."""

import csv
from datetime import date, timedelta
from pathlib import Path


def write(name, header, rows):
    with Path(f"data/sample/{name}.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header.split())
        writer.writerows(rows)


doctors = [
    ("D1", "Соколова Анна Ильинична", "Терапевт"),
    ("D2", "Мельников Иван Олегович", "Кардиолог"),
    ("D3", "Романова Мария Петровна", "Терапевт"),
]
write("doctors", "doctor_id fio specialty", doctors)
write(
    "patients",
    "patient_code fio birth_year",
    [(f"P{i:03}", f"Пациент {i:03}", 1960 + i % 45) for i in range(1, 151)],
)
shifts, visits = [], []
for d, (doctor, *_) in enumerate(doctors):
    for day in range(7):
        dt = date(2026, 12, 14) + timedelta(days=day)
        shifts.append((doctor, dt, "09:00", "14:00", 30, "12:00", "12:30"))
        for j in range(10):
            if j == 6 or (j + day * 3 + d) % 7 in (0, 4):
                continue
            n = len(visits) + 1
            visits.append(
                (
                    f"A{n:03}",
                    doctor,
                    f"{dt}T{9 + j // 2:02}:{j % 2 * 30:02}",
                    "canceled" if n % 17 == 0 else "booked",
                    f"P{n:03}",
                )
            )
write(
    "work_slots",
    "doctor_id date start_time end_time slot_minutes break_start break_end",
    shifts,
)
write("appointments", "appt_id doctor_id slot_datetime status patient_code", visits)
