import signal
import sys


def stop(number, _frame):
    print(f"stopped by {signal.Signals(number).name}")
    sys.exit(3)


signal.signal(signal.SIGTERM, stop)
print("ready")
signal.pause()
