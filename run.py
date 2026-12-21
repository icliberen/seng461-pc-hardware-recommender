import os

from dotenv import load_dotenv

load_dotenv()

from app import create_app  # noqa: E402 - load .env before importing app config

app = create_app()

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT") or "5000"),
    )
