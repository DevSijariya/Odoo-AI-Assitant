# providers must load first: models read the adapter registry at import time
from . import providers
from . import models
