import os

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///data/out/golden.db")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-change-me")
GAPS_PUBLIC = os.getenv("GAPS_PUBLIC", "true").lower() == "true"
CORS_ORIGINS = [o for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:5174").split(",") if o]
PACK_DIR = os.getenv("PACK_DIR", "data/out/packs")
