"""Run provers in separate processes and enforce time and RAM limits."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import warnings
from contextlib import nullcontext
from multiprocessing.connection import Connection
from pathlib import Path

from .memory import process_tree, rss_bytes
from .prover import Status, ThmProver


def warmup_solver(solver: ThmProver, problems) -> None:
    """Load and solve each warm-up, then wait for GPU work; do not save metrics.

    UNKNOWN is allowed. The parent process enforces the warm-up limits.
    """
    for problem in problems:
        solver.load(problem)
        if not isinstance(solver.solve(), Status):
            raise TypeError("warm-up solve() must return a Status")
    synchronize_cuda()


def synchronize_cuda():
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_initialized():
        torch.cuda.synchronize()


def _factory_bytes(factory):
    import cloudpickle

    module = sys.modules.get(getattr(factory, "__module__", ""))
    registered = module is not None and module.__name__ in cloudpickle.list_registry_pickle_by_value()
    register = module is not None and module.__name__ != "__main__" and not registered
    if register:
        cloudpickle.register_pickle_by_value(module)
    try:
        return cloudpickle.dumps(factory)
    finally:
        if register:
            cloudpickle.unregister_pickle_by_value(module)


class _RunFailure(Exception):
    """A timeout, memory failure or worker crash, rather than a programming error."""
    def __init__(self, reason, seconds=None):
        self.reason, self.seconds = reason, seconds
        super().__init__(reason)


class WorkerSession:
    """Reuse one worker process per prover, replacing it after resource failures.

    Reuse the solver instance only when supports_warmup is True. Otherwise,
    construct a new solver for each repetition within the same worker process.
    """
    def __init__(self, factory, warmups, *, time_limit_s, memory_limit_mib,
                 warmup_time_limit_s, limit_grace_s, expected_label=None):
        if os.name != "posix" or not hasattr(signal, "SIGUSR1"):
            raise RuntimeError("isolated benchmarks require POSIX signals")
        if memory_limit_mib is not None and not Path("/proc/self/status").is_file():
            raise RuntimeError("RAM limits require Linux /proc")
        self.factory, self.warmups = factory, warmups
        self.time_limit_s, self.memory_limit_mib = time_limit_s, memory_limit_mib
        self.warmup_time_limit_s, self.limit_grace_s = warmup_time_limit_s, limit_grace_s
        self.expected_label = expected_label
        self.label = self.supports_warmup = self.supports_native_equality = None
        self.process = self.commands = self.responses = self.directory = None
        self.skipped_warmups = set()
        self.last_ram_check = 0.0

    def __enter__(self):
        self.directory = tempfile.TemporaryDirectory(prefix="tpbench-worker-")
        try:
            self.path = Path(self.directory.name)
            (self.path / "factory.pkl").write_bytes(_factory_bytes(self.factory))
            for name in ("tmp", "inductor", "triton"):
                (self.path / name).mkdir()
            # Start the worker when solve() is called. If creating the solver
            # runs out of memory or crashes, record a failed run and continue.
            return self
        except BaseException:
            self.__exit__(*sys.exc_info())
            raise

    def __exit__(self, exc_type=None, *_):
        cleanup_error = None
        try:
            if self.process is not None and self.process.poll() is None:
                try:
                    self._send(("stop",))
                    if self._wait(2)[0] != "stopped":
                        raise RuntimeError("invalid worker shutdown response")
                except _RunFailure:
                    pass  # Keep recorded results even if the worker fails during shutdown.
                except (RuntimeError, ValueError, TypeError) as exc:
                    cleanup_error = exc
        finally:
            try:
                self._dispose()
            finally:
                if self.directory is not None:
                    self.directory.cleanup()
                    self.directory = None
        if cleanup_error is not None and exc_type is None:
            raise cleanup_error

    def _dispose(self):
        process = self.process
        if process is not None:
            for pid in process_tree(process.pid):
                if pid != process.pid:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
        for pipe in (self.commands, self.responses):
            if pipe is not None:
                pipe.close()
        self.process = self.commands = self.responses = None

    def _send(self, message):
        try:
            self.commands.send(message)
        except (BrokenPipeError, EOFError, OSError) as exc:
            self._dispose()
            raise _RunFailure("worker_crash") from exc

    def _receive(self):
        try:
            message = self.responses.recv()
        except (EOFError, OSError) as exc:
            self._dispose()
            raise _RunFailure("worker_crash") from exc
        if message[0] == "failed":
            _, reason, seconds = message
            if reason == "memory_oom" and self.memory_limit_mib is not None:
                reason = "memory_limit"
            self._dispose()
            raise _RunFailure(reason, seconds)
        if message[0] == "error":
            _, detail, kind = message
            exception = {"ValueError": ValueError, "TypeError": TypeError}.get(kind, RuntimeError)
            raise exception(f"benchmark worker failed:\n{detail}")
        return message

    def _over_memory(self, *, force=False):
        if self.memory_limit_mib is None:
            return False
        now = time.perf_counter()
        if not force and now - self.last_ram_check < .1:
            return False
        self.last_ram_check = now
        rss = rss_bytes(process_tree(self.process.pid))
        return rss is not None and rss > self.memory_limit_mib * 1048576

    def _wait(self, timeout=60, *, timeout_reason="worker_crash"):
        start = time.perf_counter()
        while True:
            ready = self.responses.poll(.01)
            if self._over_memory():
                raise _RunFailure("memory_limit")
            if ready:
                return self._receive()
            if timeout is not None and time.perf_counter() - start >= timeout:
                raise _RunFailure(timeout_reason)
            if self.process.poll() is not None:
                raise _RunFailure("worker_crash")

    def _start_worker(self):
        command_read, command_write = os.pipe()
        result_read, result_write = os.pipe()
        env = dict(os.environ)
        env["PYTHONOPTIMIZE"] = str(sys.flags.optimize)
        env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(p or os.getcwd() for p in sys.path))
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["TMPDIR"] = str(self.path / "tmp")
        env.setdefault("TORCHINDUCTOR_CACHE_DIR", str(self.path / "inductor"))
        env.setdefault("TRITON_CACHE_DIR", str(self.path / "triton"))
        env.setdefault("TORCHINDUCTOR_FX_GRAPH_CACHE", "1")
        env.setdefault("TORCHINDUCTOR_AUTOGRAD_CACHE", "1")
        try:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "tpbench.worker",
                 str(command_read), str(result_write), str(self.path / "factory.pkl")],
                pass_fds=(command_read, result_write), start_new_session=True, env=env)
        except BaseException:
            os.close(command_write)
            os.close(result_read)
            raise
        finally:
            os.close(command_read)
            os.close(result_write)
        self.commands = Connection(command_write, readable=False, writable=True)
        self.responses = Connection(result_read, readable=True, writable=False)
        self.last_ram_check = 0.0
        ready = self._wait()
        if ready[0] != "ready":
            raise RuntimeError("invalid worker startup response")
        _, label, supports, native_equality = ready
        if self.expected_label is not None and label != self.expected_label:
            raise ValueError(f"prover configuration differs from saved results: "
                             f"{label!r} != {self.expected_label!r}; use a new prover key or result file")
        if self.label is not None and (label != self.label or supports != self.supports_warmup or
                                      native_equality != self.supports_native_equality):
            raise ValueError("factory changed prover configuration under one prover key")
        self.label, self.supports_warmup = label, supports
        self.supports_native_equality = native_equality

    def _ensure_worker(self):
        if self.process is not None:
            return
        while True:
            self._start_worker()
            if not self.supports_warmup:
                return
            start = time.perf_counter()
            for index, problem in enumerate(self.warmups):
                if index in self.skipped_warmups:
                    continue
                try:
                    self._send(("warmup", (problem,)))
                    remaining = max(0, self.warmup_time_limit_s - (time.perf_counter() - start))
                    if self._wait(remaining, timeout_reason="time_limit")[0] != "warmed":
                        raise RuntimeError("invalid warm-up response")
                except _RunFailure as exc:
                    # Skip this test for the rest of the session, including replacements.
                    self.skipped_warmups.add(index)
                    warnings.warn(f"Skipping failed warm-up {index + 1} "
                                  f"({problem.source}) for {self.label}: {exc.reason}", RuntimeWarning)
                    self._dispose()
                    break
            else:
                return
            # Restart and run all non-skipped warm-ups, including earlier successes.

    def solve(self, problem, sampler=None):
        """Return the answer, solve time, measurements and any failure reason.

        Interrupted runs retain any metrics the worker sends before cleanup.
        Metrics remain missing if the worker is killed before sending them,
        including timeouts with no cleanup grace period.
        """
        start = None
        try:
            self._ensure_worker()
            self._send(("load", problem))
            if self._wait()[0] != "loaded":
                raise RuntimeError("invalid worker load response")
            self._send(("solve",))
            if self._wait()[0] != "started":
                raise RuntimeError("invalid worker solve response")
            with (sampler if sampler is not None else nullcontext()):
                start = time.perf_counter()
                self._send(("go",))
                reason = deadline = None
                while True:
                    ready = self.responses.poll(.01)
                    elapsed = time.perf_counter() - start
                    # Stop immediately at the RAM limit to protect the machine.
                    # Unlike a timeout, a memory failure gets no extra cleanup time.
                    if self._over_memory(force=ready):
                        self._dispose()
                        raise _RunFailure("memory_limit", elapsed)
                    if reason is None:
                        if self.time_limit_s is not None and elapsed >= self.time_limit_s and not ready:
                            reason = "time_limit"
                        if reason is not None:
                            deadline = time.perf_counter() + self.limit_grace_s
                            try:
                                os.kill(self.process.pid, signal.SIGUSR1)
                            except ProcessLookupError:
                                self._dispose()
                                raise _RunFailure(reason, elapsed)
                    if ready:
                        try:
                            result = self._receive()
                        except _RunFailure as exc:
                            if exc.seconds is None:
                                exc.seconds = elapsed
                            raise
                        break
                    if deadline is not None and time.perf_counter() >= deadline:
                        self._dispose()
                        raise _RunFailure(reason, elapsed)
                    if self.process.poll() is not None:
                        self._dispose()
                        raise _RunFailure(reason or "worker_crash", elapsed)
                if sampler is not None:
                    sampler.stop_sampling()
                return self._finish_result(result, reason, deadline)
        except _RunFailure as exc:
            seconds = exc.seconds if exc.seconds is not None else (
                time.perf_counter() - start if start is not None else 0.0)
            self._dispose()
            return Status.UNKNOWN, seconds, {}, exc.reason

    def _finish_result(self, result, reason, deadline):
        if result[0] != "finished":
            raise RuntimeError("invalid worker solve result")
        _, status, seconds, interrupted = result
        if reason is None and self.time_limit_s is not None and seconds > self.time_limit_s:
            reason, deadline = "time_limit", time.perf_counter() + self.limit_grace_s
        if interrupted and reason is None:
            raise RuntimeError("unexpected solver interruption")
        if reason is not None and self.limit_grace_s == 0:
            self._dispose()
            return Status.UNKNOWN, seconds, {}, reason
        self._send(("recover",) if reason is not None else ("release",))
        finish_deadline = deadline if reason is not None else time.perf_counter() + 60
        custom = {}
        try:
            measured = self._wait(max(0, finish_deadline - time.perf_counter()))
            if measured[0] != "metrics":
                raise RuntimeError("invalid worker metrics response")
            custom = measured[1]
            idle = self._wait(max(0, finish_deadline - time.perf_counter()))
            if idle[0] != "idle":
                raise RuntimeError("invalid worker recovery response")
            if reason is not None and self._over_memory(force=True):
                self._dispose()
        except _RunFailure as exc:
            self._dispose()
            if reason is None or exc.reason == "memory_limit":
                reason = exc.reason
            # Keep metrics already received, even if cleanup requires killing
            # the worker. Before the metrics message arrives, they remain absent.
        except (RuntimeError, ValueError, TypeError):
            self._dispose()
            if reason is None:
                raise
        return (Status.UNKNOWN, seconds, custom, reason) if reason else (status, seconds, custom, None)
