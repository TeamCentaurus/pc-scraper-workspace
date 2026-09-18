import logging
import asyncio
import json
import sys
from pathlib import Path

# Apuntar únicamente a la carpeta 'src'
SRC_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(SRC_DIR))

# Importaciones limpias desde la misma raíz (src/)
from config.setting import path_data_base
from pc_scraper.scrapers.cgscomputer import CGSComputerScraper
from pc_scraper.scrapers.cscomputer import ComputerShopperScraper
from pc_scraper.scrapers.memorykings import MemoryKingsScraper
from pc_scraper.scrapers.impacto import ImpactoScraper


with open(path_data_base, "r", encoding="utf-8") as f:
    shops_data = json.load(f)

shop_data = shops_data.get('003')
categories = shop_data.get('categories')
result = []
for item in categories:
    if isinstance(item['url'], list):
        for u in item['url']:
            new_item = item.copy()
            new_item['url'] = u
            result.append(new_item)
    else:
        result.append(item)

data_002 = shops_data.get('002')
categories_002 = data_002.get('categories')

data_001 = shops_data.get('001')
categories_001 = data_001.get('categories')

data_004 = shops_data.get('004')
categories_004 = data_004.get('categories')
# ==========================================
# Ejecución del Script de Prueba
# ==========================================
if __name__ == '__main__':
    # scraper = MemoryKingsScraper()
    # productos_totales = []

    # for categoria in result:
    #     nombre_cat = categoria.get('name', 'Desconocida')
    #     logging.info(f"Procesando categoría: {nombre_cat}")
        
    #     # Como scrape_category es un generador (yield), iteramos y acumulamos
    #     for producto in scraper.scrape_category(categoria):
    #         productos_totales.append(producto)

    # logging.info(f"Scraping finalizado. Total de productos recopilados: {len(productos_totales)}")
    
    
    # productos_shop = []
    # count_shop = 0

    # logging.basicConfig(level=logging.INFO)
    # scraper = ComputerShopperScraper()

    # for categoria in categories_002:
    #     nombre_cat = categoria.get('name', 'Desconocida')
    #     logging.info(f"Procesando categoría: {nombre_cat}")

    #     productos_en_categoria = []
    
    #     for producto in scraper.scrape_category(categoria):
    #         productos_en_categoria.append(producto)

    #     count_cat = len(productos_en_categoria)
    #     logging.info(f"Total de productos encontrados en {nombre_cat}: {count_cat}")

    #     productos_shop.append(
    #         { 
    #             "categoria": nombre_cat, 
    #             "cantidad_productos": count_cat,
    #             "productos": productos_en_categoria 
    #          }
    #     )
    #     count_shop += count_cat
            
    # logging.info(f"Scraping finalizado. Total de productos recopilados: {count_shop}")


    # productos_shop = []

    # async def main():
    #     # productos_shop = []
    #     count_shop = 0
        
    #     logging.basicConfig(level=logging.INFO)
    #     scraper = CGSComputerScraper()

    #     for categoria in categories_001:
    #         nombre_cat = categoria.get('name', 'Desconocida')
    #         logging.info(f"Procesando categoría: {nombre_cat}")
        
    #         # Ejecutamos el método principal de la clase
    #         productos_en_categoria = await scraper.scrape_category(categoria)

    #         count_cat = len(productos_en_categoria)
    #         logging.info(f"Total de productos encontrados en {nombre_cat}: {count_cat}")

    #         productos_shop.append(
    #                     { 
    #                         "categoria": nombre_cat, 
    #                         "cantidad_productos": count_cat,
    #                         "productos": productos_en_categoria 
    #                      }
    #                 )
    #         count_shop += count_cat

    #     logging.info(f"Scraping finalizado. Total de productos recopilados: {count_shop}")

    # asyncio.run(main())

    productos_shop = []

    async def main():
        # productos_shop = []
        count_shop = 0
        
        logging.basicConfig(level=logging.INFO)
        scraper = ImpactoScraper()

        for categoria in categories_004:
            url_cat = categoria.get('url', 'Desconocida')
            nombre_cat = categoria.get('name', 'Desconocida')
            logging.info(f"Procesando categoría: {nombre_cat}")
        
            # Ejecutamos el método principal de la clase
            productos_en_categoria = await scraper.scrape_category(url_cat)

            count_cat = len(productos_en_categoria)
            logging.info(f"Total de productos encontrados en {nombre_cat}: {count_cat}")

            productos_shop.append(
                        { 
                            "categoria": nombre_cat, 
                            "cantidad_productos": count_cat,
                            "productos": productos_en_categoria 
                         }
                    )
            count_shop += count_cat

        logging.info(f"Scraping finalizado. Total de productos recopilados: {count_shop}")

    asyncio.run(main())

    # -------------------------------------------------------------
    # OPCIÓN 1: Guardar en un archivo JSON bien formateado (Legible)
    # -------------------------------------------------------------
    archivo_json = "resultado_productos.json"
    with open(archivo_json, "w", encoding="utf-8") as f:
        json.dump(productos_shop, f, ensure_ascii=False, indent=4)
    logging.info(f"Resultados guardados exitosamente en: {archivo_json}")