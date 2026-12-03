# Configuración de Superset para MediCitas. Todo secreto llega por entorno.
import os

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]
SQLALCHEMY_DATABASE_URI = (
    f"postgresql+psycopg2://superset:{os.environ['SUPERSET_DB_PASSWORD']}@analitica-db:5432/superset"
)

# Caché de resultados en un Redis propio (no el de la API). La invalida el DAG
# al empezar y al terminar cada publicación; además expira a la hora.
_REDIS = {
    "CACHE_TYPE": "RedisCache",
    "CACHE_REDIS_HOST": "superset-redis",
    "CACHE_REDIS_PORT": 6379,
}
CACHE_CONFIG = {**_REDIS, "CACHE_KEY_PREFIX": "superset_meta_", "CACHE_REDIS_DB": 0, "CACHE_DEFAULT_TIMEOUT": 3600}
DATA_CACHE_CONFIG = {**_REDIS, "CACHE_KEY_PREFIX": "superset_datos_", "CACHE_REDIS_DB": 1, "CACHE_DEFAULT_TIMEOUT": 3600}
FILTER_STATE_CACHE_CONFIG = {**_REDIS, "CACHE_KEY_PREFIX": "superset_filtro_", "CACHE_REDIS_DB": 2, "CACHE_DEFAULT_TIMEOUT": 86400}
EXPLORE_FORM_DATA_CACHE_CONFIG = {**_REDIS, "CACHE_KEY_PREFIX": "superset_form_", "CACHE_REDIS_DB": 3, "CACHE_DEFAULT_TIMEOUT": 86400}

# Sin registro público, sin SQL Lab para roles de clínica (se controla por rol),
# sin conexiones a bases locales tipo SQLite.
AUTH_USER_REGISTRATION = False
PREVENT_UNSAFE_DB_CONNECTIONS = True
WTF_CSRF_ENABLED = True
FEATURE_FLAGS = {"DASHBOARD_RBAC": True}
# El rol público no ve nada.
PUBLIC_ROLE_LIKE = None
TALISMAN_ENABLED = False
BABEL_DEFAULT_LOCALE = "es"
LANGUAGES = {"es": {"flag": "es", "name": "Español"}, "en": {"flag": "us", "name": "English"}}
# Las consultas al warehouse pueden tardar unos segundos con Spark en modo local.
SQLLAB_TIMEOUT = 120
SUPERSET_WEBSERVER_TIMEOUT = 120
