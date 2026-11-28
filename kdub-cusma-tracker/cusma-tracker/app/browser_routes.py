"""Call the application's read-only view functions directly inside a browser worker."""
import re
from types import SimpleNamespace
from urllib.parse import parse_qsl, quote, unquote, urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape


class Jinja2Templates:
    def __init__(self, directory):
        self.env = Environment(loader=FileSystemLoader(directory), autoescape=select_autoescape())

    def TemplateResponse(self, request, template, context, status_code=200):
        return Response(self.env.get_template(template).render(context), status_code=status_code)


class Response:
    def __init__(self, text, status_code=200, **kwargs):
        self.body = text.encode("utf-8")
        self.status_code = status_code


class HTTPException(Exception):
    pass


def Form(default, **kwargs):
    # Signature defaults for server-only POST handlers, which are never registered here.
    return default


class Request:
    def __init__(self, router, path):
        self.router = router
        self.url = SimpleNamespace(path=path)

    def url_for(self, name, **params):
        return SimpleNamespace(path=self.router.names[name].format(
            **{key: quote(str(value), safe="") for key, value in params.items()}))


class SnapshotRoutes:
    def __init__(self):
        self.routes = []
        self.names = {}

    def get(self, path):
        def register(view):
            pattern = re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", path)
            self.routes.append((re.compile(pattern), view))
            self.names[view.__name__] = path
            return view
        return register

    def post(self, path):
        return lambda view: view

    def fetch(self, route):
        url = urlsplit(route)
        for pattern, view in self.routes:
            match = pattern.fullmatch(url.path)
            if not match:
                continue
            args = {k: unquote(v) for k, v in match.groupdict().items()}
            args.update(parse_qsl(url.query))
            for k in ("doc_id", "claim"):
                if k in args:
                    args[k] = int(args[k])
            if "request" in view.__annotations__:
                args["request"] = Request(self, url.path)
            response = view(**args)
            if response.status_code != 200:
                raise ValueError(f"Could not render workspace route {route} ({response.status_code}).")
            return response.body
        raise ValueError(f"Unknown workspace route {route}")


class SnapshotClient:
    def __init__(self, routes):
        self.routes = routes

    def get(self, path):
        body = self.routes.fetch(path)
        return SimpleNamespace(content=body, text=body.decode("utf-8"), raise_for_status=lambda: None)
