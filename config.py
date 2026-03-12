"""
Elexa Digital — Configuration Management
==========================================
Production-grade config with environment variable support.
Swap providers (Groq → OpenAI → Claude) by changing env vars only.
"""

import os
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Config:
    # ── LLM Provider ──────────────────────────────────────────────
    LLM_PROVIDER: str = "groq"  # "groq" | "openai" | "anthropic"
    GROQ_API_KEY: str = ""
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""
    LLM_MODEL: str = "llama-3.3-70b-versatile"  # Default Groq model

    # ── Database ──────────────────────────────────────────────────
    DATABASE_URL: str = "sqlite:///./elexa_digital.db"

    # ── Auth / JWT ────────────────────────────────────────────────
    JWT_SECRET: str = "elexa-digital-secret-change-in-prod-2025"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRY_HOURS: int = 24

    # ── Payment (Stripe mock for demo) ────────────────────────────
    STRIPE_SECRET_KEY: str = ""
    PAYMENT_MODE: str = "demo"  # "demo" | "live"

    # ── Restaurant Defaults ──────────────────────────────────────
    RESTAURANT_NAME: str = "Elexa Demo Restaurant"
    RESTAURANT_CURRENCY: str = "USD"
    TAX_RATE: float = 0.0875  # 8.75% default US tax

    # ── Server ────────────────────────────────────────────────────
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    DEBUG: bool = True
    CORS_ORIGINS: list = field(default_factory=lambda: ["*"])

    @classmethod
    def from_env(cls) -> "Config":
        """Load config from environment variables with fallbacks."""
        return cls(
            LLM_PROVIDER=os.getenv("LLM_PROVIDER", "groq"),
            GROQ_API_KEY=os.getenv("GROQ_API_KEY", ""),
            OPENAI_API_KEY=os.getenv("OPENAI_API_KEY", ""),
            ANTHROPIC_API_KEY=os.getenv("ANTHROPIC_API_KEY", ""),
            LLM_MODEL=os.getenv("LLM_MODEL", "llama-3.3-70b-versatile"),
            DATABASE_URL=os.getenv("DATABASE_URL", "sqlite:///./elexa_digital.db"),
            JWT_SECRET=os.getenv("JWT_SECRET", "elexa-digital-secret-change-in-prod-2025"),
            JWT_EXPIRY_HOURS=int(os.getenv("JWT_EXPIRY_HOURS", "24")),
            STRIPE_SECRET_KEY=os.getenv("STRIPE_SECRET_KEY", ""),
            PAYMENT_MODE=os.getenv("PAYMENT_MODE", "demo"),
            RESTAURANT_NAME=os.getenv("RESTAURANT_NAME", "Elexa Demo Restaurant"),
            TAX_RATE=float(os.getenv("TAX_RATE", "0.0875")),
            HOST=os.getenv("HOST", "0.0.0.0"),
            PORT=int(os.getenv("PORT", "8000")),
            DEBUG=os.getenv("DEBUG", "true").lower() == "true",
        )

    @property
    def active_api_key(self) -> str:
        keys = {
            "groq": self.GROQ_API_KEY,
            "openai": self.OPENAI_API_KEY,
            "anthropic": self.ANTHROPIC_API_KEY,
        }
        return keys.get(self.LLM_PROVIDER, "")

    @property
    def active_base_url(self) -> Optional[str]:
        urls = {
            "groq": "https://api.groq.com/openai/v1",
            "openai": "https://api.openai.com/v1",
            "anthropic": None,  # Uses native SDK
        }
        return urls.get(self.LLM_PROVIDER)


settings = Config.from_env()
