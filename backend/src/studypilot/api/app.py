"""App factory: `uvicorn studypilot.api.app:create_app --factory`."""

from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(
        title="StudyPilot",
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        generate_unique_id_function=lambda route: route.name,
    )

    @app.get("/api/health")
    async def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    return app
