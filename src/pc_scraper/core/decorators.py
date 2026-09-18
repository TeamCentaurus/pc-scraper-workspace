import functools
import logging
import time
import requests

logger = logging.getLogger(__name__)

def validate_request(func):
    """Decorador para manejar excepciones de red en los métodos de scraping."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (AttributeError, requests.RequestException) as e:
            logger.error(f"Error en {func.__name__}: {e}")
            return []  # Devolvemos lista vacía para no romper iteradores posteriores
    return wrapper

def retry_and_consolidate(func):
    """Decorador que ejecuta el scraper y elimina duplicados basados en el 'code'."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        data = []
        codes = set()
        # Intentamos obtener la categoría de forma segura desde los argumentos
        category = args[1][0] if len(args) > 1 and isinstance(args[1], tuple) else "Desconocida"
        
        for r in range(15):
            articles = func(*args, **kwargs)
            if not articles:
                break
                
            for article in articles:
                if article.get("code") not in codes:
                    codes.add(article["code"])
                    data.append(article)
            
            logger.info(f"Iteración {r} finalizada para la categoría: {category}")
            time.sleep(2)
            
            # Si ya recolectamos elementos, podemos romper o continuar
            if len(data) >= len(articles):
                break
        return data
    return wrapper