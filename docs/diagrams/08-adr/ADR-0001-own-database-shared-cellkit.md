# ADR-0001 — บริการเดี่ยวที่มีฐานข้อมูลของตัวเอง ใช้ชุดโค้ดร่วมที่ล็อกรุ่น

- Status: accepted (บันทึกย้อนหลัง 2026-12-31 จากโค้ดที่ใช้อยู่)
- Date of decision: 2026-10-10 (commit แรก `11982ca`); ย้ายชุดโค้ดร่วมไปเป็นแพ็กเกจ 2026-11-12

## Context

ข้อมูลเรื่อง Goals ต้องเปลี่ยน ปล่อย สำรอง และให้สิทธิ์ได้โดยไม่กระทบเรื่องอื่น ขณะที่การตรวจสิทธิ์ audit และรูปแบบ API ควรเหมือนกันทุกบริการ

## Decision

- `cell.yaml` เป็นที่เดียวที่บอกทรัพยากร ช่องข้อมูล และกฎ (8 ทรัพยากร) เส้นทาง API, SQL และเครื่องมือ MCP มาจากไฟล์นี้
- ข้อมูลอยู่ใน Neon ของบริการนี้เอง แยกบัญชีฐานข้อมูลตามงาน: `goals_migrator`, `goals_api`, `goals_publisher` และบังคับ row-level security ต่อ workspace
- ไม่เก็บสิทธิ์เอง: ส่ง token ของผู้เรียกไปถาม empire-platform ทุกครั้ง ถามไม่ได้ถือว่าไม่อนุญาต
- การเขียนอยู่ใน transaction เดียวกับ outbox และผูกกับ execution ของ empire-platform เพื่อให้มี audit
- โค้ดร่วมคือ `platform-cellkit` 2.0.2 ล็อกรุ่นใน `uv.lock` แต่ละบริการเลื่อนรุ่นเองได้

## Consequences

- แก้ชุดโค้ดร่วมที่เดียว แต่ต้องเลื่อนรุ่นทีละบริการ
- empire-platform เป็นจุดที่ทุกบริการพึ่งพา ถ้าล่ม บริการนี้อ่านและเขียนไม่ได้ แม้ฐานข้อมูลของตัวเองยังดี
- ความถูกต้องของ id ที่ชี้ข้ามบริการไม่มี foreign key ช่วยตรวจ

## Alternatives considered

[ต้องยืนยัน] ไม่พบบันทึกทางเลือกอื่นใน repo นี้

## Evidence

`cell.yaml`, `pyproject.toml`, `db/roles.sql`, `migrations/`, `.railway/railway.ts`, `AGENTS.md` (ย้ายชุดโค้ดร่วม 2026-11-12); `platform-cellkit` 2.0.2 `app.py`, `platform.py`, `db.py`
