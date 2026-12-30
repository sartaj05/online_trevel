"""Small FastAPI adapters for the existing template-oriented route layer."""

from contextvars import ContextVar
from json import JSONDecodeError, loads
import inspect
import re
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode

from fastapi import HTTPException
from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.requests import Request as StarletteRequest
from starlette.responses import HTMLResponse, JSONResponse as StarletteJSONResponse, RedirectResponse, Response as StarletteResponse


_app_context = ContextVar("roamly_app")
_request_context = ContextVar("roamly_request")
_url_routes = {}


class _AppProxy:
    def __getattr__(self, name):
        return getattr(_app_context.get(), name)


class _RequestProxy:
    def __getattr__(self, name):
        return getattr(_request_context.get(), name)


class _SessionProxy:
    def _session(self):
        return _request_context.get().raw.session

    def __getitem__(self, key):
        return self._session()[key]

    def __setitem__(self, key, value):
        self._session()[key] = value

    def get(self, key, default=None):
        return self._session().get(key, default)

    def setdefault(self, key, default=None):
        return self._session().setdefault(key, default)


current_app = _AppProxy()
request = _RequestProxy()
session = _SessionProxy()


class FormValues(dict):
    """Dictionary with the form access needed by the template-oriented routes."""

    def get(self, key, default=None, type=None):
        value = super().get(key, default)
        if type is not None and value is not None:
            try:
                return type(value)
            except (TypeError, ValueError):
                return default
        return value


class EntityTagSet:
    def __init__(self, header_value):
        self.header_value = header_value or ""

    def contains(self, etag):
        candidates = {item.strip().replace('W/', '').strip('"') for item in self.header_value.split(',')}
        return etag.strip('"') in candidates or "*" in candidates


class CompatRequest:
    def __init__(self, raw_request, body):
        self.raw = raw_request
        self.args = raw_request.query_params
        self.headers = raw_request.headers
        self.method = raw_request.method
        self.path = raw_request.url.path
        self.url = str(raw_request.url)
        self.referrer = raw_request.headers.get("referer")
        self.if_none_match = EntityTagSet(raw_request.headers.get("if-none-match"))
        self.form = self._parse_form(body)
        self._body = body

    def _parse_form(self, body):
        if not body or "application/x-www-form-urlencoded" not in self.headers.get("content-type", ""):
            return FormValues()
        values = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
        return FormValues({key: items[-1] for key, items in values.items()})

    def get_json(self, silent=False):
        if not self._body:
            return None
        try:
            return loads(self._body.decode("utf-8"))
        except (JSONDecodeError, UnicodeDecodeError):
            if silent:
                return None
            raise HTTPException(status_code=400, detail="Invalid JSON body")

    @property
    def endpoint(self):
        return getattr(self.raw.state, "endpoint", None)


class Response(StarletteResponse):
    def __init__(self, content=b"", mimetype=None, status_code=200, headers=None):
        super().__init__(content=content, status_code=status_code, headers=headers, media_type=mimetype)


class JSONResponse(StarletteJSONResponse):
    def get_data(self):
        return self.body

    def set_data(self, value):
        self.body = value
        if "content-length" in self.headers:
            del self.headers["content-length"]

    def set_etag(self, value):
        self.headers["ETag"] = f'"{value}"'

    def get_etag(self):
        value = self.headers.get("ETag", "").strip('"')
        return value, False


def jsonify(payload=None, **kwargs):
    return JSONResponse(kwargs if kwargs else payload)


def redirect(location, code=302):
    return RedirectResponse(location, status_code=code)


def abort(code, description=None):
    raise HTTPException(status_code=code, detail=description or "Request could not be completed")


def flash(message, category="message"):
    values = session.get("_flashes", [])
    values.append((category, message))
    session["_flashes"] = values


def get_flashed_messages(with_categories=False):
    values = session.get("_flashes", [])
    session["_flashes"] = []
    return values if with_categories else [message for _, message in values]


def register_url_route(name, path):
    _url_routes.setdefault(name, path)


def url_for(endpoint, _external=False, **values):
    if endpoint == "static":
        path = "/static/" + quote(str(values.pop("filename", "")), safe="/")
    else:
        path = _url_routes.get(endpoint)
        if path is None:
            raise RuntimeError(f"Unknown route endpoint: {endpoint}")
        for key in list(values):
            marker = "{" + key + "}"
            if marker in path:
                path = path.replace(marker, quote(str(values.pop(key)), safe=""))
        if values:
            path += "?" + urlencode(values)
    if not _external:
        return path
    try:
        raw_url = _request_context.get().raw.url
        return f"{raw_url.scheme}://{raw_url.netloc}{path}"
    except LookupError:
        return f"http://localhost{path}"


def set_context(app, compat_request):
    return _app_context.set(app), _request_context.set(compat_request)


def reset_context(tokens):
    app_token, request_token = tokens
    _app_context.reset(app_token)
    _request_context.reset(request_token)


def build_template_environment(template_dir):
    return Environment(
        loader=FileSystemLoader(Path(template_dir)),
        autoescape=select_autoescape(["html", "xml"]),
    )


def render_template(template_name, **context):
    app = _app_context.get()
    values = {"request": request, "url_for": url_for, "csrf_token": lambda: session.get("csrf_token", ""), "get_flashed_messages": get_flashed_messages}
    for processor in getattr(app.state, "context_processors", []):
        values.update(processor())
    values.update(context)
    html = app.state.templates.get_template(template_name).render(values)
    return HTMLResponse(html)


class FastAPIRouter:
    """Route decorators that register the existing synchronous handlers with FastAPI."""

    def __init__(self):
        self.routes = []
        self.context_processors = []

    def _add(self, path, methods, function):
        self.routes.append((path, tuple(methods), function))
        return function

    def get(self, path):
        return lambda function: self._add(path, ("GET",), function)

    def post(self, path):
        return lambda function: self._add(path, ("POST",), function)

    def route(self, path, methods=("GET",)):
        return lambda function: self._add(path, methods, function)

    def app_context_processor(self, function):
        self.context_processors.append(function)
        return function

    def register(self, app):
        app.state.context_processors = self.context_processors
        for raw_path, methods, function in self.routes:
            path = re.sub(r"<(?:(?:int|float|path|uuid):)?([^>]+)>", r"{\1}", raw_path)
            path_types = {}
            for match in re.finditer(r"<(?:(int|float|path|uuid):)?([^>]+)>", raw_path):
                path_types[match.group(2)] = {"int": int, "float": float}.get(match.group(1), str)
            register_url_route(f"main.{function.__name__}", path)

            def make_endpoint(handler, handler_path_types=path_types):
                async def endpoint(raw_request: StarletteRequest, **path_values):
                    raw_request.state.endpoint = f"main.{handler.__name__}"
                    body = await raw_request.body()
                    compat_request = CompatRequest(raw_request, body)
                    tokens = set_context(app, compat_request)
                    try:
                        if session.get("csrf_token") is None:
                            import secrets

                            session["csrf_token"] = secrets.token_urlsafe(32)
                        result = handler(**path_values)
                        if inspect.isawaitable(result):
                            result = await result
                        if isinstance(result, tuple) and len(result) == 2:
                            response, status_code = result
                            if isinstance(response, StarletteResponse):
                                response.status_code = status_code
                                return response
                            return Response(response, status_code=status_code)
                        return result
                    finally:
                        from .db import close_db

                        close_db()
                        reset_context(tokens)

                endpoint.__name__ = handler.__name__
                endpoint.__signature__ = inspect.Signature(
                    [
                        inspect.Parameter("raw_request", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=StarletteRequest),
                        *[
                            inspect.Parameter(name, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=annotation)
                            for name, annotation in handler_path_types.items()
                        ],
                    ]
                )
                return endpoint

            endpoint = make_endpoint(function)
            for method in methods:
                operation_name = f"main_{function.__name__}_{method.lower()}_{len(app.routes)}"
                app.add_api_route(path, endpoint, methods=[method], name=operation_name)
