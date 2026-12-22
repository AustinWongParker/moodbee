from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_migrate import Migrate

# Memory storage for now (one server process). Use Redis if the app ever runs several processes.
limiter = Limiter(key_func=get_remote_address, storage_uri="memory://")
migrate = Migrate()
