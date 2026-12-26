"""Start the public enquiry site's process: python -m app.public_run"""
import uvicorn

from .config import load_settings
from .public import create_public_app

if __name__ == "__main__":
    uvicorn.run(create_public_app(load_settings()), host="127.0.0.1", port=8001,
                access_log=False, proxy_headers=False)
