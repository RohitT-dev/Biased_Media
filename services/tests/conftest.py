import os

# Unit tests never touch a real database or network.
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
