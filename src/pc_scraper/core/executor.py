import concurrent.futures
import functools
from typing import List, Optional, Tuple, Callable
from pc_scraper.core.decorators import retry_and_consolidate

class ScraperExecutor:
    def __init__(self, max_workers: Optional[int] = None):
        self.max_workers = max_workers

    def executor_page(self, categories: List[Tuple], func: Callable) -> List[Tuple]:
        """Ejecuta concurrentemente la paginación de las categorías."""
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            couples = list(executor.map(func, categories))
        return couples
    
    @retry_and_consolidate
    def executor_thread(self, couple: Tuple, func: Callable) -> List[dict]:
        """Descarga las páginas de una categoría concurrentemente."""
        category, page_number = couple
        articles = []
        
        if category and page_number:
            partial_func = functools.partial(func, couple)
            with concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                results = executor.map(partial_func, range(page_number))  
            for result in results:
                articles.extend(result)
                
        return articles