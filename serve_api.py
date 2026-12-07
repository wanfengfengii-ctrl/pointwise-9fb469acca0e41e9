import argparse
from pathlib import Path

from desk.http_service import DEFAULT_SEED, create_server


def main():
    parser = argparse.ArgumentParser(description="石桥读剧馆 HTTP 服务")
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, default=Path("rehearsal.sqlite"))
    args = parser.parse_args()
    with create_server(args.db, DEFAULT_SEED, args.port) as service:
        class ApiHandler(service.RequestHandlerClass):
            def do_GET(self):
                if self.path == "/healthz":
                    self._send_json(200, {"status": "ready"})
                else:
                    self._send_json(404, {"status": "not_found"})

        service.RequestHandlerClass = ApiHandler
        try:
            service.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
