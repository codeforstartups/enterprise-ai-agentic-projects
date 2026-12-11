"""Simple FastAPI agent that calls OpenAI with a system prompt and a user prompt."""

import logging
import os

from fastapi import FastAPI, HTTPException
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("agent")

# --- Configuration (read from environment) ---------------------------------
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
DEFAULT_SYSTEM_PROMPT = os.getenv(
    "DEFAULT_SYSTEM_PROMPT",
    "You are a concise, helpful assistant. Answer clearly and accurately.",
)

app = FastAPI(
    title="Simple OpenAI Agent",
    description="A minimal FastAPI agent that calls OpenAI with a system + user prompt.",
    version="1.0.0",
)

# The client is created once and reused. It picks up OPENAI_API_KEY from env.
client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None


# --- Request / response models ----------------------------------------------
class AskRequest(BaseModel):
    user_prompt: str = Field(..., description="The user's question or instruction.")
    system_prompt: str | None = Field(
        default=None,
        description="Optional system prompt. Falls back to the server default.",
    )
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)


class AskResponse(BaseModel):
    model: str
    answer: str


# --- Routes ------------------------------------------------------------------
@app.get("/health", tags=["system"])
def health() -> dict:
    """Liveness/readiness probe for ECS / load balancers."""
    return {"status": "ok", "openai_configured": client is not None}


@app.post("/ask", response_model=AskResponse, tags=["agent"])
def ask(request: AskRequest) -> AskResponse:
    """Send a system + user prompt to OpenAI and return the model's reply."""
    if client is None:
        raise HTTPException(
            status_code=500,
            detail="OPENAI_API_KEY is not set on the server.",
        )

    system_prompt = request.system_prompt or DEFAULT_SYSTEM_PROMPT

    try:
        completion = client.chat.completions.create(
            model=OPENAI_MODEL,
            temperature=request.temperature,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
        )
    except OpenAIError as exc:
        logger.exception("OpenAI call failed")
        raise HTTPException(status_code=502, detail=f"OpenAI error: {exc}") from exc

    answer = completion.choices[0].message.content or ""
    return AskResponse(model=OPENAI_MODEL, answer=answer.strip())
