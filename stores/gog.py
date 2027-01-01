"""GOG.com"""
from stores.base import BaseStore


class GogStore(BaseStore):
    slug = "gog"
    name = "GOG"
    match_titles = ("GOG", "GOG.com")
