web: flask --app run init-db && gunicorn --bind 0.0.0.0:${PORT:-5000} "app:create_app('production')"
