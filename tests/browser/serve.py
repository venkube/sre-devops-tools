"""Serve the assembled site only under the test project's URL prefix."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


PREFIX = "/projects/eks-compatibility-explorer/"


class ProjectHandler(SimpleHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        pass

    def send_head(self):
        if not self.path.startswith(PREFIX):
            self.send_error(404, "Outside the project URL")
            return None
        self.path = "/" + self.path[len(PREFIX):]
        request_path = urlsplit(self.path).path
        candidate = Path(self.directory).joinpath(request_path.lstrip("/"))
        if not candidate.is_file() and not candidate.is_dir():
            self.path = "/404.html"
        return super().send_head()


if __name__ == "__main__":
    directory = Path(__file__).resolve().parents[2] / "public"
    handler = partial(ProjectHandler, directory=str(directory))
    with ThreadingHTTPServer(("127.0.0.1", 4173), handler) as server:
        server.serve_forever()
