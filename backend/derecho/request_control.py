"""Cooperative request cancellation without reusing an in-flight model slot."""
from contextlib import contextmanager
import queue
import subprocess
import threading
import time

_local = threading.local()
_gates = {'gemma': threading.Lock(), 'whisper': threading.Lock()}

class RequestCancelled(RuntimeError):
    pass

class RequestExpired(RuntimeError):
    pass

class ServiceBusy(RuntimeError):
    pass

@contextmanager
def request_context(event, seconds=150):
    previous = getattr(_local, 'control', None)
    _local.control = (event, time.monotonic() + seconds)
    try:
        checkpoint()
        yield
    finally:
        _local.control = previous

def checkpoint():
    control = getattr(_local, 'control', None)
    if control:
        event, deadline = control
        if event.is_set():
            raise RequestCancelled('Request cancelled')
        if time.monotonic() >= deadline:
            raise RequestExpired('Request took too long. Please retry with a shorter question or sentence.')

def service_call(name, function):
    """Stop waiting promptly; keep the service busy until its request really ends.

    An HTTP disconnect cannot promise to stop remote inference. The slot remains
    held in the worker until completion, so cancelled work cannot pile up.
    """
    checkpoint()
    gate = _gates[name]
    if not gate.acquire(blocking=False):
        raise ServiceBusy('The local model is finishing an earlier request. Please try again shortly.')
    if not getattr(_local, 'control', None):
        try:
            return function()
        finally:
            gate.release()
    result = queue.Queue(maxsize=1)
    def work():
        try:
            result.put((True, function()))
        except BaseException as error:
            result.put((False, error))
        finally:
            gate.release()
    threading.Thread(target=work, daemon=True).start()
    while True:
        checkpoint()
        try:
            ok, value = result.get(timeout=.05)
        except queue.Empty:
            continue
        checkpoint()
        if ok:
            return value
        raise value

def run_process(command, *, timeout, **kwargs):
    """Terminate local CLI/playback processes on cancellation; bound their runtime."""
    if not getattr(_local, 'control', None):
        return subprocess.run(command, timeout=timeout, **kwargs)
    checkpoint()
    check = kwargs.pop('check', False)
    capture = kwargs.pop('capture_output', False)
    if capture:
        kwargs['stdout'] = kwargs['stderr'] = subprocess.PIPE
    input_data = kwargs.pop('input', None)
    if input_data is not None:
        kwargs['stdin'] = subprocess.PIPE
    process = subprocess.Popen(command, **kwargs)
    deadline = time.monotonic() + timeout
    try:
        while True:
            checkpoint()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout)
            try:
                out, err = process.communicate(input=input_data, timeout=min(.1, remaining))
                break
            except subprocess.TimeoutExpired:
                input_data = None
                continue
        if check and process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command, output=out, stderr=err)
        checkpoint()
        return subprocess.CompletedProcess(command, process.returncode, out, err)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill(); process.communicate()
