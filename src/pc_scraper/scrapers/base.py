from datetime import datetime
from typing import Optional, Dict
import requests

class BaseScraper:
    """Clase base para todos los scrapers de tiendas de hardware."""
    
    def __init__(
        self, 
        url_base: str, 
        ent_tags: Optional[Dict] = None, 
        brands_id: Optional[Dict] = None, 
        categories_id: Optional[Dict] = None, 
        scrape_date: Optional[datetime] = None
    ):
        self.url_base = url_base
        self.ent_tags = ent_tags or {}
        self.brands_id = brands_id or {}
        self.categories_id = categories_id or {}
        self.scrape_date = scrape_date or datetime.now()
        
        # Cada instancia posee su propia sesión segura para hilos
        self.session = requests.Session()
        self.session.headers.update({
            'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36'
        })

    def __str__(self):
        return f"Scraper activo para: {self.url_base}"