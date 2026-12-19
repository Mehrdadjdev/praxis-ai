from fastapi import FastAPI

app = FastAPI(
    title="Praxis AI",
    description="Accounts-payable operations agent",
    version="0.1.0",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "praxis-ai"}
