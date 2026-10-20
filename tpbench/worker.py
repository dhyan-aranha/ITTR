"""Run a prover in a separate process without importing the caller's script.

Load the function that creates the prover from a trusted local file; loading it
can execute Python code. The worker handles time interruptions, so prover code
does not need its own limit handling.
"""
from __future__ import annotations

import gc
import os
import signal
import sys
import time
import traceback
from multiprocessing.connection import Connection
from pathlib import Path

import cloudpickle

from .limits import synchronize_cuda, warmup_solver
from .memory import process_tree
from .prover import Status, ThmProver


class _LimitInterrupt(BaseException):
    pass


_solving = False


def _interrupt(_signal, _frame):
    if _solving:
        raise _LimitInterrupt()


def _cleanup(solver, existing_children):
    """Wait for GPU work to finish and clean up after an interrupted solve."""
    synchronize_cuda()
    for pid in process_tree(os.getpid()):
        if pid != os.getpid() and pid not in existing_children:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    solver.close()
    gc.collect()


def _construct(factory):
    solver = factory()
    if not isinstance(solver, ThmProver):
        raise TypeError("factory must construct a ThmProver")
    if type(solver.supports_warmup) is not bool:
        raise TypeError("supports_warmup must be a boolean")
    if type(solver.supports_native_equality) is not bool:
        raise TypeError("supports_native_equality must be a boolean")
    return solver


def _resource_failure(exc):
    if isinstance(exc, MemoryError):
        return "memory_oom"
    torch = sys.modules.get("torch")
    oom = getattr(getattr(torch, "cuda", None), "OutOfMemoryError", None)
    if isinstance(oom, type) and isinstance(exc, oom):
        return "gpu_oom"
    # Older CUDA/PyTorch versions sometimes use a plain RuntimeError.
    if isinstance(exc, RuntimeError) and any(text in str(exc).lower() for text in
            ("cuda out of memory", "cuda error: out of memory", "cuda error: memory allocation")):
        return "gpu_oom"
    return None


def main():
    global _solving
    commands = Connection(int(sys.argv[1]), readable=True, writable=False)
    responses = Connection(int(sys.argv[2]), readable=False, writable=True)
    signal.signal(signal.SIGUSR1, _interrupt)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGUSR1})
    solver = None
    solve_start = None
    try:
        factory = cloudpickle.loads(Path(sys.argv[3]).read_bytes())
        solver = _construct(factory)
        label, reusable = solver.label, solver.supports_warmup
        native_equality = solver.supports_native_equality
        responses.send(("ready", label, reusable, native_equality))
        while True:
            command = commands.recv()
            kind = command[0]
            if kind == "stop":
                if solver is not None:
                    closing, solver = solver, None
                    closing.close()
                responses.send(("stopped",))
                break
            if kind == "warmup":
                if not reusable:
                    raise RuntimeError("warm-up requested for an unsupported prover")
                warmup_solver(solver, command[1])
                responses.send(("warmed",))
            elif kind == "load":
                if solver is None:
                    solver = _construct(factory)
                    if (solver.label != label or solver.supports_warmup != reusable or
                            solver.supports_native_equality != native_equality):
                        raise ValueError("factory changed prover configuration under one prover key")
                solver.load(solver.prepare_problem(command[1]))
                synchronize_cuda()
                responses.send(("loaded",))
            elif kind == "solve":
                interrupted = False
                existing_children = set(process_tree(os.getpid()))
                responses.send(("started",))
                if commands.recv()[0] != "go":
                    raise RuntimeError("invalid solve start command")
                start = solve_start = time.perf_counter()
                _solving = True
                try:
                    status = solver.solve()
                    synchronize_cuda()
                    if not isinstance(status, Status):
                        raise TypeError("solve() must return a Status")
                except _LimitInterrupt:
                    interrupted = True
                    status = Status.UNKNOWN
                finally:
                    _solving = False
                seconds = time.perf_counter() - start
                solve_start = None
                responses.send(("finished", status, seconds, interrupted))
                # Cleanup is not part of solve time. Wait for the main process
                # to decide whether this worker should recover or return metrics.
                followup = commands.recv()
                if followup[0] == "recover":
                    _cleanup(solver, existing_children)
                    custom = {}
                elif followup[0] == "release":
                    custom = solver.metrics()
                else:
                    raise RuntimeError("invalid worker follow-up")
                if not reusable:
                    closing, solver = solver, None
                    if followup[0] != "recover":
                        closing.close()
                responses.send(("idle", custom))
            else:
                raise RuntimeError(f"invalid worker command: {kind}")
    except EOFError:
        pass
    except BaseException as exc:
        _solving = False
        try:
            reason = _resource_failure(exc)
            if reason is not None:
                seconds = time.perf_counter() - solve_start if solve_start is not None else None
                responses.send(("failed", reason, seconds))
            else:
                responses.send(("error", traceback.format_exc(), type(exc).__name__))
        except (BrokenPipeError, EOFError, OSError):
            pass
    finally:
        _solving = False
        try:
            if solver is not None:
                solver.close()
        except BaseException:
            # The main process already has the error, or has disconnected.
            # Do not hide that error with another one from cleanup.
            pass
        finally:
            commands.close()
            responses.close()


if __name__ == "__main__":
    main()
