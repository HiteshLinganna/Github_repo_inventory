from .current_env import ENV

if ENV == "prod":
    from .config_prod import *
else:
    from .config_dev import *
