import contextlib
import os
import signal
import subprocess
import sys
import threading

PREFIX = "program: "
LINE_MAX_BYTES = 16000
DRAIN_SECONDS = 5
SIGNIN_LOG = "ERPNEXT_SIGNIN_LOG_FD"
FORWARDED = (
    signal.SIGHUP,
    signal.SIGINT,
    signal.SIGQUIT,
    signal.SIGTERM,
    signal.SIGUSR1,
    signal.SIGUSR2,
)


def beginnings(stream):
    """
    Args:
        stream: the output of a program.

    Yields:
        The first ``LINE_MAX_BYTES`` bytes of each of its lines.
    """
    starts = True
    while piece := stream.readline(LINE_MAX_BYTES):
        if starts:
            yield piece
        starts = piece.endswith(b"\n")


def marked(line):
    """
    Args:
        line: the bytes of one line of a program.

    Returns:
        The line behind ``PREFIX``, its control characters escaped, at most
        ``LINE_MAX_BYTES`` bytes long.
    """
    text = line.decode(errors="backslashreplace").rstrip("\r\n")
    visible = "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode()
        for char in text
    )
    room = LINE_MAX_BYTES - len(PREFIX) - 1
    return f"{PREFIX}{visible.encode()[:room].decode(errors='ignore')}\n".encode()


def copy(source, target):
    """
    Args:
        source: the output of a program.
        target: the stream its marked lines go to.
    """
    for line in beginnings(source):
        with contextlib.suppress(OSError):
            target.write(marked(line))
            target.flush()


def exit_code(pid):
    """
    Args:
        pid: the process to wait for; every other child that ends meanwhile is
            collected too.

    Returns:
        Its exit code, as a shell reports it.
    """
    while True:
        ended, status = os.wait()
        if ended == pid:
            code = os.waitstatus_to_exitcode(status)
            return code if code >= 0 else 128 - code


def run(command):
    """
    Args:
        command: the program and its arguments. It finds the number of the
            descriptor that takes sign-in lines in ``ERPNEXT_SIGNIN_LOG_FD``.

    Returns:
        The exit code of the program, whose output went through ``marked`` to
        the standard output.
    """
    signin_log = os.dup(sys.stderr.fileno())
    program = subprocess.Popen(
        command,
        env={**os.environ, SIGNIN_LOG: str(signin_log), "PYTHONUNBUFFERED": "1"},
        pass_fds=(signin_log,),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    def forward(number, _frame):
        with contextlib.suppress(ProcessLookupError):
            os.kill(program.pid, number)

    for number in FORWARDED:
        signal.signal(number, forward)
    reader = threading.Thread(
        target=copy, args=(program.stdout, sys.stdout.buffer), daemon=True
    )
    reader.start()
    program.returncode = exit_code(program.pid)
    reader.join(DRAIN_SECONDS)
    return program.returncode


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
