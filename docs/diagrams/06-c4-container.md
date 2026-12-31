# 06 — C4 Container

life-goals-api เป็นบริการเดี่ยวหนึ่งเรื่อง (Goals) มีฐานข้อมูลของตัวเอง โค้ดร่วมมาจาก `platform-cellkit` 2.0.2 ที่ล็อกรุ่นไว้ repo นี้ไม่มีโค้ด API กลางของตัวเอง ถือ `cell.yaml`, migrations, ไฟล์สำหรับปล่อยงาน ขั้นตอนธุรกิจอยู่ใน [01](01-business-process.md)

อ่านจาก commit `04a487544d` เมื่อ 2026-12-31

```mermaid
flowchart TB
  CALLER["ผู้เรียก: เว็บ, MCP, งานอัตโนมัติ (ถือ token ของตัวเอง)"]
  subgraph RW["Railway project life-goals-api (Docker image เดียว)"]
    API["goals-api: FastAPI, healthcheck /health, หลับเมื่อไม่มีคนใช้"]
    PUB["goals-publisher: goals-publish, cron 5 * * * * UTC, จบแล้วปิด"]
  end
  subgraph LOCAL["เครื่องของเจ้าของ"]
    MCP["goals-mcp: stdio"]
    DBT["goals-db: migrate, provision"]
  end
  DB[("Neon Postgres: 8 ตารางข้อมูล, outbox, RLS ต่อ workspace")]
  EP["empire-platform: สิทธิ์ การบันทึกการทำงาน audit"]
  CALLER -->|HTTPS, Bearer JWT| API
  MCP -->|HTTPS, token ของผู้เรียก| API
  API -->|role goals_api| DB
  API -->|decide ก่อนอ่าน, execution รอบการเขียน| EP
  DBT -->|role goals_migrator| DB
  API -->|graph events ทันทีหลังเขียน เมื่อมี publisher token| EP
  PUB -->|role goals_publisher| DB
  PUB -->|graph events ที่ค้าง| EP
```

## ส่วนประกอบ

| ส่วน | รันที่ไหน | ทำอะไร |
|---|---|---|
| `goals-api` | Railway | API ของทุกทรัพยากรด้านล่าง ตรวจ JWT เอง แล้วถามสิทธิ์ที่ empire-platform |
| `goals-publisher` | Railway cron `5 * * * *` UTC | ส่ง event ใน outbox ที่ยังไม่ถึงปลายทาง เฉพาะ workspace ของ publisher token |
| `goals-mcp` | เครื่องที่เปิด MCP | เครื่องมือ `goals.<resource>.*` เรียก API ด้วย token ของผู้เรียก |
| `goals-db` | เครื่องของเจ้าของ | สร้างฐานข้อมูลและรัน migration ไม่ได้รันเองตอนปล่อย |

## ข้อมูล

| ทรัพยากร | เส้นทาง | ตาราง | ส่ง event |
|---|---|---|---|
| goal | `/v1/goals` | `goals` | ใช่ |
| goal-task | `/v1/goal-tasks` | `goal_tasks` | ใช่ |
| goal-metric | `/v1/goal-metrics` | `goal_metrics` | ไม่ |
| goal-portfolio-mapping | `/v1/goal-portfolio-mappings` | `goal_portfolio_mappings` | ไม่ |
| productivity-goal | `/v1/productivity-goals` | `productivity_goals` | ไม่ |
| goal-project-link | `/v1/goal-project-links` | `goal_project_links` | ไม่ |
| goal-context-link | `/v1/goal-context-links` | `goal_context_links` | ไม่ |
| goal-task-project-link | `/v1/goal-task-project-links` | `goal_task_project_links` | ไม่ |

ความสัมพันธ์ในฐานข้อมูลเดียวกัน (foreign key):

```mermaid
erDiagram
  goal ||--o{ goal_task : "goal_id"
  goal ||--o{ goal_metric : "goal_id"
  goal ||--o{ goal_portfolio_mapping : "goal_id"
  goal ||--o{ goal_portfolio_mapping : "canonical_goal_id"
  goal ||--o{ goal_project_link : "goal_id"
  goal ||--o{ goal_context_link : "goal_id"
  goal_task ||--o{ goal_task_project_link : "goal_task_id"
```

ช่องที่เก็บ id ไว้เฉย ๆ ไม่มีใครตรวจว่ามีจริง: `goal-project-link.project_id`, `goal-context-link.context_id`, `goal-task-project-link.project_id`

## เมื่อบางส่วนล่ม

| ล่ม | ผล |
|---|---|
| empire-platform | อ่านและเขียนไม่ได้ (503) ตั้งใจให้เป็นแบบนี้ เพราะไม่รู้สิทธิ์ก็ไม่ให้ผ่าน `/health` ยังตอบปกติ |
| ฐานข้อมูล Neon | อ่านและเขียนไม่ได้ `/health` ยังตอบปกติ เพราะบอกแค่ว่าโปรแกรมเปิดอยู่ `platform-cellkit` 2.0.2 ยังไม่มี `/readyz` ที่ตรวจฐานข้อมูล |
| เฉพาะส่วนรับ event ของ empire-platform | การเขียนสำเร็จตามปกติ event ค้างใน outbox แล้วส่งใหม่ในรอบถัดไป เฉพาะ workspace ของ publisher token |

## ปล่อยและย้อนกลับ

รวมเข้า `main` แล้ว Railway ปล่อยเองหลัง CI ผ่าน ทุกบริการอยู่ Singapore ใกล้ฐานข้อมูล ย้อนกลับด้วยการ redeploy รุ่นก่อนใน Railway ส่วน migration เพิ่มไฟล์ใหม่ต่อท้ายเท่านั้น จึงไม่ย้อนตามโค้ด

Sources: `cell.yaml`, `pyproject.toml`, `.railway/railway.ts`, `Dockerfile`, `db/roles.sql`, `migrations/`; `platform-cellkit` 2.0.2: `app.py`, `platform.py`, `db.py`, `publisher.py`
