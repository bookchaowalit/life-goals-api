"""Exercise Goals' actual HTTP entry point and SQL transactions during replacement."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from cellkit.platform import Action
from cellkit.testing import ISSUER, FakePlatform


class ExecutionGate:
    """Pause one authorization response while the Goals process is replaced."""

    def __init__(self, step):
        self.step = step
        self.entered = threading.Event()
        self.released = threading.Event()
        self.respond = True

    def wait(self, step):
        if self.step == step and not self.entered.is_set():
            self.entered.set()
            return self.released.wait(8) and self.respond
        return True


@contextmanager
def platform_http(platform, gate):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            token = self.headers["Authorization"].removeprefix("Bearer ")
            channel = self.headers["X-Empire-Channel"]
            if self.path == "/v1/authz/decide":
                action = Action(
                    data["action"], data["resource_type"], data["resource_id"]
                )
                allowed = platform.decide(token, channel, action)
                status, result = 200, {"decision": "allow" if allowed else "deny"}
            elif self.path == "/v1/executions":
                action = Action(
                    data["action"], data["resource_type"], data["resource_id"]
                )
                execution, replayed, state = platform.begin(
                    token,
                    channel,
                    action,
                    data["idempotency_key"],
                    None,
                    data.get("also"),
                )
                if not gate.wait("before-commit"):
                    return
                status, result = (
                    201,
                    {
                        "execution_id": str(execution),
                        "replayed": replayed,
                        "status": state,
                    },
                )
            elif self.path.startswith("/v1/executions/") and self.path.endswith(
                "/finish"
            ):
                if not gate.wait("after-commit"):
                    return
                platform.finish(
                    token, channel, uuid.UUID(self.path.split("/")[-2]), data
                )
                status, result = 200, {}
            else:
                status, result = 404, {}
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(result).encode())
            except (BrokenPipeError, ConnectionResetError):
                pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            gate.released.set()
            server.shutdown()
            thread.join(timeout=5)


@contextmanager
def goals_process(harness, tmp_path, platform_url, name):
    socket_link = tmp_path / "solo-goals"
    if not socket_link.is_symlink():
        socket_link.symlink_to(harness.cluster.socket_dir, target_is_directory=True)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {
        key: os.environ[key]
        for key in ("PATH", "PYTHONPATH", "TMPDIR")
        if key in os.environ
    }
    env.update(
        CELL_APP_ROOT=str(harness.cell.root),
        XDG_RUNTIME_DIR=str(tmp_path),
        GOALS_JWT_PUBLIC_KEY_PEM=harness.public_key,
        GOALS_JWT_ISSUER=ISSUER,
        EMPIRE_PLATFORM_URL=platform_url,
        CELL_GRACEFUL_SHUTDOWN_SECONDS="1",
        HOST="127.0.0.1",
        PORT=str(port),
    )
    log = tmp_path / f"{name}.log"
    with log.open("wb") as stream, httpx.Client(trust_env=False, timeout=8) as client:
        process = subprocess.Popen(
            [str(Path(sys.executable).with_name("goals-api"))],
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    health = client.get(f"{url}/health", timeout=0.2)
                except httpx.TransportError:
                    time.sleep(0.02)
                    continue
                if health.is_success:
                    break
            else:
                pytest.fail(f"goals-api did not start: {log.read_text()}")
            yield process, url, log
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


def sigterm_drain(process, log):
    process.terminate()
    deadline = time.monotonic() + 4
    while process.poll() is None and time.monotonic() < deadline:
        if "Shutting down" in log.read_text():
            return
        time.sleep(0.02)
    pytest.fail("goals-api did not start draining after SIGTERM")


def post_goal(url, headers):
    with httpx.Client(trust_env=False, timeout=8) as client:
        try:
            return client.post(
                f"{url}/v1/goals", headers=headers, json={"title": "Drain rehearsal"}
            )
        except (httpx.RemoteProtocolError, httpx.ReadError):
            return None


@pytest.fixture
def deploy_request(harness):
    platform = FakePlatform()
    actor, workspace = uuid.uuid4(), uuid.uuid4()
    platform.grants[actor] = set(harness.cell.permissions())
    key = str(uuid.uuid4())
    return (
        platform,
        workspace,
        {**harness.token(actor, workspace), "Idempotency-Key": key},
    )


def committed(harness, workspace):
    with harness.cluster.connect("postgres", autocommit=True) as conn:
        return conn.execute(
            """SELECT
                 (SELECT array_agg(id) FROM goals.goals WHERE workspace_id = %s),
                 (SELECT array_agg(record_id) FROM goals.create_keys WHERE workspace_id = %s),
                 (SELECT array_agg(execution_id) FROM goals.outbox
                  WHERE workspace_id = %s AND type = 'goals.goal.created')""",
            (workspace, workspace, workspace),
        ).fetchone()


def test_create_finishes_after_sigterm(harness, tmp_path, deploy_request):
    platform, workspace, headers = deploy_request
    gate = ExecutionGate("before-commit")
    with (
        platform_http(platform, gate) as authz,
        ThreadPoolExecutor(1) as worker,
        goals_process(harness, tmp_path, authz, "old") as (process, url, log),
    ):
        pending = worker.submit(post_goal, url, headers)
        assert gate.entered.wait(4)
        assert committed(harness, workspace)[0] is None
        sigterm_drain(process, log)
        gate.released.set()
        response = pending.result(timeout=5)
        assert response is not None
        assert response.status_code == 201
        process.wait(timeout=5)
    record_id = response.json()["id"]
    execution = platform.keys[headers["Idempotency-Key"]]
    assert committed(harness, workspace) == ([record_id], [record_id], [execution])
    assert platform.executions[execution]["status"] == "succeeded"


@pytest.mark.parametrize("step", ["before-commit", "after-commit"])
def test_retry_after_process_loss_uses_one_record_and_execution(
    harness, tmp_path, deploy_request, step
):
    platform, workspace, headers = deploy_request
    gate = ExecutionGate(step)
    with platform_http(platform, gate) as authz, ThreadPoolExecutor(1) as worker:
        with goals_process(harness, tmp_path, authz, "old") as (process, url, log):
            pending = worker.submit(post_goal, url, headers)
            assert gate.entered.wait(4)
            execution = platform.keys[headers["Idempotency-Key"]]
            records, reservation, events = committed(harness, workspace)
            assert reservation is not None
            assert len(reservation) == 1
            if step == "before-commit":
                assert (records, events) == (None, None)
            else:
                assert (records, events) == (reservation, [execution])
            sigterm_drain(process, log)
            try:
                process.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            gate.respond = False
            gate.released.set()
            interrupted = pending.result(timeout=5)
            assert interrupted is None or interrupted.is_server_error
        assert committed(harness, workspace) == (records, reservation, events)
        assert platform.executions[execution]["status"] == "running"
        with goals_process(harness, tmp_path, authz, "replacement") as (_, url, _):
            response = post_goal(url, headers)
            assert response is not None
            assert response.status_code == 201
    assert response.json()["id"] == reservation[0]
    assert committed(harness, workspace) == (reservation, reservation, [execution])
    assert len(platform.executions) == 1
    assert platform.executions[execution]["status"] == "succeeded"
