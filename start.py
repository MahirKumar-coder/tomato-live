import os
import sys
import time
import signal
import subprocess

from core import init


def shutdown(signum, frame):

    raise SystemExit(0)


def main():

    port = os.getenv(
        "PORT",
        "8000"
    )

    init()

    print(
        "Database initialized",
        flush=True
    )

    signal.signal(
        signal.SIGTERM,
        shutdown
    )

    processes = []

    try:

        worker = subprocess.Popen([

            sys.executable,

            "dispatch.py"
        ])

        processes.append(worker)

        print(
            "Dispatch worker started",
            flush=True
        )

        api = subprocess.Popen([

            sys.executable,

            "-m",

            "uvicorn",

            "main:app",

            "--host",

            "0.0.0.0",

            "--port",

            port,

            "--workers",

            "1"
        ])

        processes.append(api)

        print(
            f"API running on port {port}",
            flush=True
        )

        while True:

            for process in processes:

                if process.poll() is not None:

                    print(
                        "A required process stopped",
                        flush=True
                    )

                    raise SystemExit(1)

            time.sleep(1)

    except KeyboardInterrupt:

        print("Stopping services...")

    finally:

        for process in processes:

            if process.poll() is None:

                process.terminate()

        for process in processes:

            try:

                process.wait(timeout=5)

            except subprocess.TimeoutExpired:

                process.kill()

                process.wait()


if __name__ == "__main__":

    main()