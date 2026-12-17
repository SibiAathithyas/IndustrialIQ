
import multiprocessing
import uvicorn

from src.api import app


def main():
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000,
        log_level="info",
        access_log=True
    )


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
