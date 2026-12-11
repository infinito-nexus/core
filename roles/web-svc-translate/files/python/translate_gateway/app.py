"""HTTP routes of the translation gateway, in LibreTranslate's shapes."""

from __future__ import annotations

import asyncio

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from translate_gateway.errors import GatewayError, NoBackendError

NAME = "Infinito.Nexus Translation Gateway"
UNPROCESSABLE = 422
UNAVAILABLE = 503
BATCH_CONCURRENCY = 8
AUTO = "auto"
DETECTED_CONFIDENCE = 1


async def _payload(request: Request) -> dict:
    """Return the request body, whether it arrived as JSON or as a form.

    discourse-translator posts ``application/x-www-form-urlencoded``, which
    ``json()`` answers with a 500, and repeats ``q`` for a batch, which a
    plain ``dict(form)`` would silently cut to its last value.

    Args:
        request: the incoming request.
    """
    media = request.headers.get("content-type", "").partition(";")[0].strip()
    if media != "application/x-www-form-urlencoded":
        return await request.json()
    form = await request.form()
    body = dict(form)
    repeated = form.getlist("q")
    if len(repeated) > 1:
        body["q"] = repeated
    return body


def create_app(gateway, engines, *, detector=None):
    """The ASGI application serving the LibreTranslate API over *gateway*.

    Args:
        gateway: the Gateway deciding what answers a translation.
        engines: ``{name: engine}``, read for the language catalogue.
        detector: the engine asked to detect a language, or None to use the
            first engine that offers detection.

    Returns:
        The FastAPI application.
    """
    app = FastAPI(
        title=NAME, telemetry={"tracing": False, "metrics": False, "logs": False}
    )

    def _detector():
        if detector is not None:
            return detector
        return next((e for e in engines.values() if hasattr(e, "detect")), None)

    async def _candidate(engine, text):
        language = await asyncio.to_thread(engine.detect, text)
        return {"language": language, "confidence": DETECTED_CONFIDENCE}

    async def _detected(texts):
        """Args:
            texts: the strings whose language the caller left to ``auto``.

        Returns:
            One ``{"language", "confidence"}`` candidate per string, or None
            when no backend detects or detection failed.
        """
        engine = _detector()
        if engine is None:
            return None
        limit = asyncio.Semaphore(BATCH_CONCURRENCY)

        async def _one(text):
            async with limit:
                return await _candidate(engine, text)

        try:
            return list(await asyncio.gather(*(_one(text) for text in texts)))
        except (OSError, ValueError):
            return None

    async def _reply(content, source, text):
        """Args:
            content: the ``translatedText`` body answered so far.
            source: the source language the caller sent.
            text: the caller's ``q``, a string or a list of strings.

        Returns:
            The response, carrying ``detectedLanguage`` for an ``auto`` source
            the way LibreTranslate does.
        """
        if source == AUTO:
            batch = isinstance(text, list)
            detected = await _detected(text if batch else [text])
            if detected is not None:
                content["detectedLanguage"] = detected if batch else detected[0]
        return JSONResponse(content=content)

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    async def _root() -> JSONResponse:
        """Name the service and where its schema lives.

        It answers rather than redirecting to ``/docs``, and it serves HEAD
        beside GET, because both health checks start here: the webserver one
        HEAD-requests every vhost and accepts only 200, 301 or 302, and the
        CSP one follows redirects and renders what it lands on. Swagger UI
        loads its assets from an external CDN this deployment forbids, so a
        redirect into it failed the deploy on a gateway that was healthy.
        """
        return JSONResponse(content={"service": NAME, "schema": "/docs"})

    @app.exception_handler(GatewayError)
    async def _refuse(_request: Request, exc: GatewayError) -> JSONResponse:
        """Answer an error rather than the untranslated source text.

        A caller handed back its own string with a 200 stores it as a
        translation, and that mistake outlives every later fix.
        """
        status = UNAVAILABLE if isinstance(exc, NoBackendError) else UNPROCESSABLE
        return JSONResponse(status_code=status, content={"error": str(exc)})

    @app.post("/translate")
    async def translate(request: Request) -> JSONResponse:
        body = await _payload(request)
        text = body.get("q")
        target = body.get("target")
        if not text or not target:
            return JSONResponse(
                status_code=UNPROCESSABLE,
                content={"error": "'q' and 'target' are required"},
            )
        source = body.get("source")
        fmt = body.get("format") or "text"
        protected = tuple(body.get("protected") or ())
        exclude = tuple(body.get("exclude") or ())
        if not isinstance(text, list):
            engine, answer = await gateway.translate(
                source, target, text, fmt=fmt, protected=protected, exclude=exclude
            )
            return await _reply(
                {"translatedText": answer, "engine": engine}, source, text
            )

        if len(protected) == len(text) and all(
            isinstance(entry, list) for entry in protected
        ):
            per_item = [tuple(entry) for entry in protected]
        else:
            per_item = [protected] * len(text)
        answered = await gateway.translate_each(
            source,
            target,
            text,
            per_item,
            concurrency=BATCH_CONCURRENCY,
            fmt=fmt,
            exclude=exclude,
            partial=bool(body.get("partial")),
        )
        return await _reply(
            {
                "translatedText": [answer for _, answer in answered],
                "engine": [engine for engine, _ in answered],
            },
            source,
            text,
        )

    @app.post("/detect")
    async def detect(request: Request) -> JSONResponse:
        body = await _payload(request)
        text = body.get("q")
        if not text:
            return JSONResponse(
                status_code=UNPROCESSABLE, content={"error": "'q' is required"}
            )
        engine = _detector()
        if engine is None:
            return JSONResponse(
                status_code=UNAVAILABLE,
                content={"error": "no backend offers language detection"},
            )
        return JSONResponse(content=[await _candidate(engine, text)])

    async def _pairs_of(engine):
        """What *engine* offers: its declaration, else what it reports itself.

        A backend that declares nothing still serves every pair it is asked
        for, so leaving it out of the catalogue made the gateway advertise
        an empty language list while translating fine.
        """
        declared = getattr(engine, "pairs", None)
        if declared:
            return set(declared)
        reader = getattr(engine, "catalogue", None)
        if reader is None:
            return set()
        try:
            return await asyncio.to_thread(reader)
        except Exception:
            return set()

    @app.get("/languages")
    async def languages() -> JSONResponse:
        reported = await asyncio.gather(
            *(_pairs_of(engine) for engine in engines.values())
        )
        pairs = sorted(set().union(*reported) if reported else set())
        catalogue: dict[str, list[str]] = {}
        for source, target in pairs:
            catalogue.setdefault(source, []).append(target)
        return JSONResponse(
            content=[
                {"code": code, "name": code, "targets": targets}
                for code, targets in sorted(catalogue.items())
            ]
        )

    return app
