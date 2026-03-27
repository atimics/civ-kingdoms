"""Quick OpenRouter PKCE auth flow to get an API key."""

import hashlib
import base64
import secrets
import http.server
import threading
import webbrowser
from urllib.parse import urlparse, parse_qs
import httpx

PORT = 3000
code_verifier = secrets.token_urlsafe(48)

# Generate S256 code challenge
digest = hashlib.sha256(code_verifier.encode()).digest()
code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

received_code = None
server_done = threading.Event()


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        global received_code
        params = parse_qs(urlparse(self.path).query)
        if "code" in params:
            received_code = params["code"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h1>Got it! You can close this tab.</h1><p>Exchanging code for API key...</p>")
            server_done.set()
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h1>Waiting for OpenRouter auth...</h1>")

    def log_message(self, format, *args):
        pass  # Suppress logs


def main():
    global received_code

    auth_url = (
        f"https://openrouter.ai/auth"
        f"?callback_url=http://localhost:{PORT}"
        f"&code_challenge={code_challenge}"
        f"&code_challenge_method=S256"
    )

    print(f"Opening OpenRouter auth in your browser...")
    print(f"If it doesn't open, go to:\n{auth_url}\n")

    server = http.server.HTTPServer(("", PORT), Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    webbrowser.open(auth_url)

    print("Waiting for authorization...")
    server_done.wait(timeout=120)
    server.shutdown()

    if not received_code:
        print("Timed out waiting for auth code.")
        return

    print(f"Got auth code: {received_code[:20]}...")
    print("Exchanging for API key...")

    response = httpx.post(
        "https://openrouter.ai/api/v1/auth/keys",
        json={
            "code": received_code,
            "code_verifier": code_verifier,
            "code_challenge_method": "S256",
        },
    )

    if response.status_code == 200:
        key = response.json().get("key", "")
        print(f"\n{'='*60}")
        print(f"YOUR OPENROUTER API KEY:")
        print(f"{key}")
        print(f"{'='*60}")
        print(f"\nTo use it, run:")
        print(f"  export OPENROUTER_API_KEY={key}")
        print(f"\nOr restart civ-kingdoms with:")
        print(f"  python -m civ_kingdoms.main --api-key {key}")
    else:
        print(f"Error exchanging code: {response.status_code} {response.text}")


if __name__ == "__main__":
    main()
