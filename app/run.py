"""Start the app, reachable from this computer only: python -m app.run

People reach it through Caddy (python -m app.gateway), never directly.
"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, access_log=False,
                proxy_headers=False)  # only the gate's own headers are used
