import asyncio
import sqlite3
import time
from typing import List

import aiohttp
import aiosqlite
from tqdm import tqdm

# --- Конфигурация ---
DB_FILE = "pikabu_mlp_full.db"
VIEWS_API_URL = "https://d.pikabu.ru/counters/story/{story_id}"
CONCURRENCY_LIMIT = 20 # Можно поставить повыше, т.к. запросы очень легкие

class ViewsUpdater:
    """Класс для обновления просмотров в базе данных."""

    def __init__(self, db_file: str):
        self._db_file = db_file
        self._headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}

    def get_ids_to_update(self) -> List[int]:
        """Получает из БД список ID постов с нулевыми просмотрами."""
        print(f"Подключение к базе данных '{self._db_file}' для поиска постов...")
        try:
            with sqlite3.connect(self._db_file) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT story_id FROM posts WHERE views = 0 OR views IS NULL")
                ids = [row[0] for row in cursor.fetchall()]
                print(f"Найдено {len(ids)} постов для обновления просмотров.")
                return ids
        except Exception as e:
            print(f"Ошибка при чтении из БД: {e}")
            return []

    async def _fetch_and_update_views(self, session: aiohttp.ClientSession, db_conn: aiosqlite.Connection, story_id: int, pbar: tqdm):
        """Получает просмотры для одного поста и обновляет БД."""
        url = VIEWS_API_URL.format(story_id=story_id)
        try:
            timeout = aiohttp.ClientTimeout(total=15)
            async with session.get(url, timeout=timeout) as response:
                response.raise_for_status()
                data = await response.json()
                views = data.get('data', {}).get('v', 0)
                
                if views > 0:
                    await db_conn.execute("UPDATE posts SET views = ? WHERE story_id = ?", (views, story_id))
                    await db_conn.commit()

        except Exception as e:
            # Не выводим ошибку для таймаутов, просто пропускаем
            if not isinstance(e, asyncio.TimeoutError):
                # Уменьшаем "шум" в логах
                # print(f"Ошибка для {story_id}: {e}")
                pass
        finally:
            pbar.update(1)

    async def run(self):
        """Запускает процесс обновления просмотров."""
        story_ids = self.get_ids_to_update()
        if not story_ids:
            print("Все просмотры уже обновлены. Завершение.")
            return

        db_conn = await aiosqlite.connect(self._db_file)
        semaphore = asyncio.Semaphore(CONCURRENCY_LIMIT)
        
        async with aiohttp.ClientSession(headers=self._headers) as session:
            with tqdm(total=len(story_ids), desc="Обновление просмотров") as pbar:
                tasks = []
                for story_id in story_ids:
                    task = asyncio.create_task(self._fetch_and_update_views(session, db_conn, story_id, pbar))
                    tasks.append(task)
                
                await asyncio.gather(*tasks)

        await db_conn.close()

async def main():
    updater = ViewsUpdater(db_file=DB_FILE)
    await updater.run()

if __name__ == "__main__":
    start_time = time.time()
    asyncio.run(main())
    end_time = time.time()
    print(f"\nОбновление завершено! Время выполнения: {end_time - start_time:.2f} секунд.")