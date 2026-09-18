import requests
import logging
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

HEADERS = {
    'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36'
}

def all_brands(urls: list[str]) -> list[dict]:
    """Retorna una lista de diccionarios con las marcas encontradas."""
    brand_all = set()
    for url in urls:
        try:
            response = requests.get(url, headers=HEADERS, timeout=10)
            soup = BeautifulSoup(response.text, 'html.parser')
            
            if 'impacto' in url:
                brands = soup.find_all('div', class_='card border-1 my-2', attrs={"title": True})
                for b in brands: brand_all.add(str(b['title']).upper())
            elif 'sercoplus' in url:
                brands = soup.find_all('img', class_='img-thumbnail', attrs={"alt": True})
                for b in brands: brand_all.add(str(b['alt']).upper())
            elif 'cyccomputer' in url:
                li_elements = soup.find('li', class_='level-1 parent')
                if li_elements:
                    brands = li_elements.find_all('li', class_='menu-item item-line')
                    for b in brands: brand_all.add(b.find('a').text.upper()) # type: ignore
        except requests.RequestException as e:
            logger.warning(f"No se pudieron extraer marcas de {url}: {e}")
            
    return [{'name': brand} for brand in brand_all]

def fetch_brand(title: str, brands: list) -> str:
    """Busca la marca en el título del producto priorizando la coincidencia más a la izquierda."""
    dict_brands = {" CM ": "COOLER MASTER", " RYZEN ": "AMD", " PROART ": "ASUS", " WD ": "WESTERN DIGITAL"}
    coincidencias = {}
    title = title.upper()
    
    for brand in brands:
        indice = title.find(brand.upper())
        if indice != -1:
            coincidencias[indice] = brand

    if coincidencias:
        return coincidencias[min(coincidencias.keys())]
        
    for key, value in dict_brands.items():
        indice_two = title.find(key)
        if indice_two != -1:
            coincidencias[indice_two] = value
            
    if coincidencias:
        return coincidencias[min(coincidencias.keys())]
        
    return 'OTROS'