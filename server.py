#!/usr/bin/env python3
import json
import os
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, List, Optional
from urllib.parse import parse_qs, urlparse


@dataclass
class Task:
    id: int
    title: str
    details: str
    budget: float
    category: str
    location: str
    requesterName: str
    taskerName: Optional[str]
    status: str
    createdAt: str


class TaskStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: List[Task] = []
        self._next_id = 1
        self._seed()

    def _seed(self) -> None:
        self.create_task(
            title="Mount TV on wall",
            details="Need 55-inch TV mounted and cables hidden.",
            budget=120,
            category="Handyman",
            location="Miami Beach",
            requester_name="Sophia",
        )
        self.create_task(
            title="IKEA dresser assembly",
            details="MALM 6-drawer dresser, tools available.",
            budget=80,
            category="Furniture Assembly",
            location="Downtown Miami",
            requester_name="Ethan",
        )

    def list_tasks(self, status: Optional[str] = None) -> List[Task]:
        with self._lock:
            if status:
                return [t for t in self._tasks if t.status == status]
            return list(self._tasks)

    def create_task(
        self,
        title: str,
        details: str,
        budget: float,
        category: str,
        location: str,
        requester_name: str,
    ) -> Task:
        with self._lock:
            task = Task(
                id=self._next_id,
                title=title,
                details=details,
                budget=budget,
                category=category,
                location=location,
                requesterName=requester_name,
                taskerName=None,
                status="open",
                createdAt=datetime.now(timezone.utc).isoformat(),
            )
            self._tasks.insert(0, task)
            self._next_id += 1
            return task

    def assign_task(self, task_id: int, tasker_name: str) -> Optional[Task]:
        with self._lock:
            task = self._find(task_id)
            if not task or task.status != "open":
                return None
            task.taskerName = tasker_name
            task.status = "assigned"
            return task

    def complete_task(self, task_id: int) -> Optional[Task]:
        with self._lock:
            task = self._find(task_id)
            if not task or task.status != "assigned":
                return None
            task.status = "completed"
            return task

    def _find(self, task_id: int) -> Optional[Task]:
        return next((t for t in self._tasks if t.id == task_id), None)


STORE = TaskStore()


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "TaskRabbitCloneMVP/1.0"

    def _set_headers(self, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _write_json(self, payload: Dict, status=200):
        self._set_headers(status)
        self.wfile.write(json.dumps(payload).encode("utf-8"))

    def _read_json(self) -> Dict:
        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length == 0:
            return {}
        body = self.rfile.read(content_length)
        return json.loads(body.decode("utf-8"))

    def log_message(self, fmt, *args):
        return

    def do_OPTIONS(self):
        self._set_headers(204)

    def do_GET(self):
        parsed = urlparse(self.path)

        if parsed.path == "/health":
            return self._write_json({"ok": True, "service": "taskrabbit-clone-mvp"})

        if parsed.path == "/api/tasks":
            status_filter = parse_qs(parsed.query).get("status", [None])[0]
            tasks = [asdict(t) for t in STORE.list_tasks(status=status_filter)]
            return self._write_json({"tasks": tasks})

        return self._write_json({"error": "Not found"}, status=404)

    def do_POST(self):
        parsed = urlparse(self.path)

        if parsed.path == "/api/tasks":
            payload = self._read_json()
            required = [
                "title",
                "details",
                "budget",
                "category",
                "location",
                "requesterName",
            ]
            missing = [f for f in required if f not in payload]
            if missing:
                return self._write_json({"error": f"Missing fields: {', '.join(missing)}"}, status=400)
            try:
                budget = float(payload["budget"])
            except (TypeError, ValueError):
                return self._write_json({"error": "budget must be numeric"}, status=400)

            task = STORE.create_task(
                title=str(payload["title"]).strip(),
                details=str(payload["details"]).strip(),
                budget=budget,
                category=str(payload["category"]).strip(),
                location=str(payload["location"]).strip(),
                requester_name=str(payload["requesterName"]).strip(),
            )
            return self._write_json({"task": asdict(task)}, status=201)

        if parsed.path.startswith("/api/tasks/") and parsed.path.endswith("/assign"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) != 4:
                return self._write_json({"error": "Not found"}, status=404)
            try:
                task_id = int(parts[2])
            except ValueError:
                return self._write_json({"error": "Invalid task id"}, status=400)

            payload = self._read_json()
            tasker_name = str(payload.get("taskerName", "")).strip()
            if not tasker_name:
                return self._write_json({"error": "taskerName is required"}, status=400)

            task = STORE.assign_task(task_id, tasker_name)
            if not task:
                return self._write_json(
                    {"error": "Task not found or unavailable for assignment"},
                    status=409,
                )
            return self._write_json({"task": asdict(task)}, status=200)

        if parsed.path.startswith("/api/tasks/") and parsed.path.endswith("/complete"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) != 4:
                return self._write_json({"error": "Not found"}, status=404)
            try:
                task_id = int(parts[2])
            except ValueError:
                return self._write_json({"error": "Invalid task id"}, status=400)

            task = STORE.complete_task(task_id)
            if not task:
                return self._write_json(
                    {"error": "Task not found or unavailable for completion"},
                    status=409,
                )
            return self._write_json({"task": asdict(task)}, status=200)

        return self._write_json({"error": "Not found"}, status=404)


def run() -> None:
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8080"))
    server = ThreadingHTTPServer((host, port), RequestHandler)
    print(f"TaskRabbit MVP API running at http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    run()
