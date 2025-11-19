import asyncio
import re
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import List, Optional, Tuple

import aiohttp
import aiosqlite
import pandas as pd
from bs4 import BeautifulSoup, Tag
from tqdm import tqdm

# ... (Конфигурация, PostData, PostParser, SQLiteStorage остаются БЕЗ ИЗМЕНЕНИЙ) ...
# --- 1. Конфигурация ---
COMMUNITY = "mlp"
CONCURRENCY_LIMIT = 15
DB_FILE = f"pikabu_{COMMUNITY}_full.db"
# --- 2. Модель данных ---
@dataclass
class PostData:
    story_id: int; url: Optional[str]; title: Optional[str]; datetime: Optional[str]
    author_name: Optional[str] = None; author_id: Optional[int] = None
    rating: int = 0; upvotes: int = 0; downvotes: int = 0; views: int = 0
    tags: List[str] = field(default_factory=list); image_urls: List[str] = field(default_factory=list)
    has_video: int = 0; video_urls: List[str] = field(default_factory=list)
    has_gif: int = 0; gif_urls: List[str] = field(default_factory=list)
    has_external_links: int = 0; external_links: List[str] = field(default_factory=list)
# --- 3. Парсер ---
class PostParser:
    @staticmethod
    def _parse_rating_details(label: str) -> tuple[int, int]:
        upvotes, downvotes = 0, 0
        if not label: return upvotes, downvotes
        up_match = re.search(r'(\d+)\s*плюс', label)
        if up_match: upvotes = int(up_match.group(1))
        down_match = re.search(r'(\d+)\s*минус', label)
        if down_match: downvotes = int(down_match.group(1))
        return upvotes, downvotes
    @classmethod
    def parse_page(cls, html: str) -> List[PostData]:
        soup = BeautifulSoup(html, 'lxml')
        stories = soup.select('article.story')
        return [post for story in stories if (post := cls._parse_story_article(story))]
    @classmethod
    def _parse_story_article(cls, article_soup: Tag) -> Optional[PostData]:
        story_id_val = article_soup.get('data-story-id')
        if not story_id_val: return None
        title_element = article_soup.select_one('h2.story__title a')
        datetime_element = article_soup.select_one('time.story__datetime')
        author_name, author_id = None, None
        author_element = article_soup.select_one('a.story__user-link.user__nick')
        if author_element:
            author_name = str(author_element.get('data-name', ''))
            author_id_val = author_element.get('data-id')
            if author_id_val:
                try: author_id = int(str(author_id_val))
                except (ValueError, TypeError): author_id = None
        rating, upvotes, downvotes = 0, 0, 0
        rating_element = article_soup.select_one('.story__rating-count')
        if rating_element:
            try: rating = int(rating_element.text.strip())
            except (ValueError, TypeError): rating = 0
            rating_label = str(rating_element.get('aria-label', ''))
            upvotes, downvotes = cls._parse_rating_details(rating_label)
        image_urls = [str(img['data-src']) for img in article_soup.select('img.story-image__image[data-src]')]
        video_urls = [str(player['data-source']) for player in article_soup.select('div.player[data-type="video"][data-source]')]
        gif_urls = [str(player['data-source']) for player in article_soup.select('div.player[data-type="gifx"][data-source]')]
        external_links_list = [str(a['href']) for a in article_soup.select('.story-block_type_text a[href][rel*="nofollow"]')]
        try:
            url_val = title_element.get('href') if title_element else None
            if not url_val: return None
            title_val = title_element.text.strip() if title_element else None
            datetime_val = datetime_element.get('datetime') if datetime_element else None
            if not title_val or not datetime_val: return None
            return PostData(story_id=int(str(story_id_val)), url=str(url_val), title=title_val, datetime=str(datetime_val), author_name=author_name, author_id=author_id, rating=rating, upvotes=upvotes, downvotes=downvotes, views=0, tags=[tag.text.strip() for tag in article_soup.select('.tags__tag')], image_urls=image_urls, has_video=1 if video_urls else 0, video_urls=video_urls, has_gif=1 if gif_urls else 0, gif_urls=gif_urls, has_external_links=1 if external_links_list else 0, external_links=external_links_list)
        except (ValueError, TypeError) as e:
            print(f"Ошибка парсинга поста {story_id_val}: {e}")
            return None
# --- 4. Хранилище ---
class SQLiteStorage:
    def __init__(self, db_file: str): self._db_file = db_file; self._conn: Optional[aiosqlite.Connection] = None
    async def connect(self):
        self._conn = await aiosqlite.connect(self._db_file)
        await self._conn.execute('''
            CREATE TABLE IF NOT EXISTS posts (
                story_id INTEGER PRIMARY KEY, url TEXT UNIQUE, title TEXT,
                datetime TEXT, author_name TEXT, author_id INTEGER,
                rating INTEGER, upvotes INTEGER, downvotes INTEGER,
                views INTEGER, tags TEXT, image_urls TEXT,
                has_video INTEGER, video_urls TEXT, has_gif INTEGER, gif_urls TEXT,
                has_external_links INTEGER, external_links TEXT
            )'''); await self._conn.commit()
    async def save_posts(self, posts: List[PostData]):
        if not posts or not self._conn: return
        posts_to_insert = [asdict(post) for post in posts]
        for p_dict in posts_to_insert:
            for key, value in p_dict.items():
                if isinstance(value, list): p_dict[key] = ','.join(value)
        try:
            await self._conn.executemany('''
                INSERT OR IGNORE INTO posts (
                    story_id, url, title, datetime, author_name, author_id,
                    rating, upvotes, downvotes, views, tags, image_urls, 
                    has_video, video_urls, has_gif, gif_urls,
                    has_external_links, external_links
                ) VALUES (
                    :story_id, :url, :title, :datetime, :author_name, :author_id,
                    :rating, :upvotes, :downvotes, :views, :tags, :image_urls,
                    :has_video, :video_urls, :has_gif, :gif_urls,
                    :has_external_links, :external_links
                )''', posts_to_insert); await self._conn.commit()
        except Exception as e: print(f"Ошибка при массовой записи в БД: {e}")
    # ### НОВЫЙ МЕТОД ###
    async def update_post_views(self, story_id: int, views: int):
        """Обновляет количество просмотров для одного поста."""
        if not self._conn: return
        try:
            await self._conn.execute(
                "UPDATE posts SET views = ? WHERE story_id = ?",
                (views, story_id)
            )
            await self._conn.commit()
        except Exception as e:
            print(f"Ошибка при обновлении просмотров для {story_id}: {e}")
    async def close(self):
        if self._conn: await self._conn.close()

# --- 5. Скрапер (ОБНОВЛЕН) ---
class PikabuScraper:
    """Оркестрирует процесс сбора данных: страницы, поиск, API."""
    SEARCH_URL = "https://pikabu.ru/community/{community_name}/search?d={d_from}&D={d_to}&page={page_num}"
    VIEWS_API_URL = "https://d.pikabu.ru/counters/story/{story_id}"
    PIKABU_EPOCH = date(2008, 1, 1)

    def __init__(self, community_name: str, storage: SQLiteStorage, parser: PostParser):
        self._community_name = community_name
        self._storage = storage
        self._parser = parser
        self._headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}

    def _date_to_pikabu_day(self, target_date: date) -> int:
        return (target_date - self.PIKABU_EPOCH).days

    def _generate_monthly_periods(self, start_date: date, end_date: date):
        current = start_date
        while current >= end_date:
            month_start = date(current.year, current.month, 1)
            yield month_start, current
            current = month_start - timedelta(days=1)

    async def _fetch(self, session: aiohttp.ClientSession, url: str) -> Optional[bytes]:
        try:
            timeout = aiohttp.ClientTimeout(total=30)
            async with session.get(url, timeout=timeout) as response:
                response.raise_for_status()
                return await response.read()
        except Exception as e:
            if not isinstance(e, asyncio.TimeoutError): print(f"Ошибка при запросе к {url}: {e}")
            return None

    
    async def _fetch_and_update_views(self, session: aiohttp.ClientSession, story_id: int):
        """Получает просмотры для одного поста и обновляет БД, используя response.json()."""
        url = self.VIEWS_API_URL.format(story_id=story_id)
        try:
            # Таймаут для API можно сделать поменьше
            timeout = aiohttp.ClientTimeout(total=15)
            async with session.get(url, timeout=timeout) as response:
                response.raise_for_status()
                
                # Правильный и современный способ получить JSON
                data = await response.json()
                
                views = data.get('data', {}).get('v', 0)
                if views > 0:
                    await self._storage.update_post_views(story_id, views)
        except Exception as e:
            # Эта ошибка теперь будет ловить и сетевые проблемы, и проблемы с парсингом JSON
            print(f"Ошибка при получении/обработке просмотров для {story_id}: {e}")

    async def _scrape_page_and_get_ids(self, session: aiohttp.ClientSession, url: str) -> Optional[List[int]]:
        """Парсит страницу, сохраняет посты и возвращает их ID."""
        html_bytes = await self._fetch(session, url)
        if not html_bytes: return None
        
        html = html_bytes.decode('windows-1251', errors='ignore')
        posts = self._parser.parse_page(html)
        if not posts: return None
            
        await self._storage.save_posts(posts)
        return [post.story_id for post in posts]

    async def run_archive_scraper(self, start_date: date, end_date: date, concurrency: int):
        """Запускает полный скрапинг архива по месяцам, включая просмотры."""
        await self._storage.connect()
        date_periods = list(self._generate_monthly_periods(start_date, end_date))
        
        async with aiohttp.ClientSession(headers=self._headers) as session:
            for month_start, month_end in tqdm(date_periods, desc="Сбор по месяцам"):
                d_from = self._date_to_pikabu_day(month_start)
                d_to = self._date_to_pikabu_day(month_end)
                
                page_num = 1
                while True:
                    search_url = self.SEARCH_URL.format(community_name=self._community_name, d_from=d_from, d_to=d_to, page_num=page_num)
                    
                    story_ids = await self._scrape_page_and_get_ids(session, search_url)
                    if not story_ids:
                        break # Посты за этот месяц на этой странице кончились
                    
                    # Запускаем сбор просмотров для найденных постов
                    views_tasks = [self._fetch_and_update_views(session, story_id) for story_id in story_ids]
                    await asyncio.gather(*views_tasks)
                    
                    page_num += 1
                    await asyncio.sleep(1.0) # Увеличим задержку, т.к. делаем много запросов
        
        await self._storage.close()


# --- 6. Точка входа в приложение ---
async def main():
    print(f"Запускаем полный парсинг АРХИВА сообщества '{COMMUNITY}'...")
    print(f"База данных: {DB_FILE}")
    
    START_DATE = date.today()
    END_DATE = date(2011, 1, 1)
    
    storage = SQLiteStorage(db_file=DB_FILE)
    parser = PostParser()
    scraper = PikabuScraper(community_name=COMMUNITY, storage=storage, parser=parser)
    await scraper.run_archive_scraper(start_date=START_DATE, end_date=END_DATE, concurrency=CONCURRENCY_LIMIT)


if __name__ == "__main__":
    start_time = time.time()
    asyncio.run(main())
    end_time = time.time()
    print(f"\nСбор архива завершен! Время выполнения: {end_time - start_time:.2f} секунд.")
    try:
        conn = sqlite3.connect(DB_FILE)
        df = pd.read_sql_query("SELECT * FROM posts", conn)
        conn.close()
        print(f"\nПроверка итоговых данных...")
        print(f"Всего в базе {len(df)} записей.")
        if not df.empty:
            print(f"Собраны посты с {df['datetime'].min()} по {df['datetime'].max()}")
            print(f"Среднее количество просмотров (для > 0): {df[df['views'] > 0]['views'].mean():.0f}")
            print("Топ-5 постов по просмотрам:")
            print(df.sort_values(by='views', ascending=False)[['author_name', 'title', 'rating', 'views']].head().to_string())
    except Exception as e:
        print(f"Не удалось прочитать базу данных: {e}")