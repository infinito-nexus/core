import os
import sys


def main(argv: list[str]) -> None:
    """
    Args:
        argv: CPU count N (INFINITO_WORKER_CPU), then the command; the command
            runs on the first N CPUs it may use, all of them when N is larger,
            and is exec'd in place so its exit status is the caller's.
    """
    count, command = int(argv[0]), argv[1:]
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:count])
    os.execvp(command[0], command)  # noqa: S606 - argv comes from run.sh, not from input


if __name__ == "__main__":
    main(sys.argv[1:])
