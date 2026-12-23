#!/usr/bin/env bash
set -euo pipefail

cd /home/antonio/antoniosantos.io-django

git pull

source .venv/bin/activate

pip install -r requirements.txt

# Left over from the old Tailwind build; it breaks collectstatic if it stays.
rm -f blog/static/blog/style.css

python manage.py migrate
python manage.py publish_birdex_robots
python manage.py collectstatic --noinput

sudo systemctl restart django-blog
