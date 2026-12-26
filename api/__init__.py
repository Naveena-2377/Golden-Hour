from .env_file import load_api_env

# Load api/.env before any module reads os.environ (settings, v2 config, providers).
load_api_env()
