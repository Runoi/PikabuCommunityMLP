import streamlit as st
import pandas as pd
import sqlite3
import plotly.express as px
from wordcloud import WordCloud
import matplotlib.pyplot as plt
from datetime import datetime
import ruptures as rpt

# --- 1. Настройки и загрузка данных ---
st.set_page_config(page_title="Аналитика сообщества Pikabu", layout="wide", page_icon="📊")

DB_FILE = "pikabu_mlp_full.db"
COMMUNITY = "MLP" 

@st.cache_data(ttl=3600)
def load_data(db_path):
    with sqlite3.connect(db_path) as conn:
        df = pd.read_sql_query("SELECT * FROM posts", conn)
    
    df['datetime'] = pd.to_datetime(df['datetime'], errors='coerce')
    df.dropna(subset=['datetime'], inplace=True)
    df['tags'] = df['tags'].str.split(',')
    
    df['media_count'] = 0
    df.loc[df['image_urls'].str.len() > 2, 'media_count'] = df['image_urls'].str.count(',') + 1
    df.loc[df['video_urls'].str.len() > 2, 'media_count'] += df['video_urls'].str.count(',') + 1
    df.loc[df['gif_urls'].str.len() > 2, 'media_count'] += df['gif_urls'].str.count(',') + 1
    
    df['day_of_week'] = df['datetime'].dt.day_name()
    df['hour_of_day'] = df['datetime'].dt.hour
    
    # 1. Словарь для перевода
    day_map = {
        'Monday': 'Понедельник', 'Tuesday': 'Вторник', 'Wednesday': 'Среда',
        'Thursday': 'Четверг', 'Friday': 'Пятница', 'Saturday': 'Суббота',
        'Sunday': 'Воскресенье'
    }
    # 2. Создаем новую русифицированную колонку
    df['day_of_week_rus'] = df['datetime'].dt.day_name().map(day_map)
    
    return df

@st.cache_data(ttl=3600)
def find_changepoint(df):
    views_series = df.set_index('datetime').resample('M')['views'].sum()
    views_series = views_series[views_series > 0]
    if len(views_series) < 3: return None
    points = views_series.values.reshape(-1, 1)
    algo = rpt.Binseg(model="l2").fit(points)
    result = algo.predict(n_bkps=1)
    if not result or len(result) <= 1: return None
    changepoint_index = result[0]
    return views_series.index[changepoint_index - 1]

try:
    df_full = load_data(DB_FILE)
    EVENT_DATE_AWARE = find_changepoint(df_full)
    
    # ### ИЗМЕНЕНИЕ: Сразу делаем дату "наивной" ###
    EVENT_DATE = EVENT_DATE_AWARE.tz_localize(None) if pd.notna(EVENT_DATE_AWARE) else None
    
except Exception as e:
    st.error(f"Ошибка загрузки или анализа данных: {e}")
    st.info("Убедитесь, что файл базы данных находится в той же папке, что и скрипт дашборда.")
    st.stop()

# --- 2. Боковая панель с фильтрами ---
st.sidebar.header("Фильтры")

if EVENT_DATE:
    analysis_mode = st.sidebar.radio(
        "Выберите режим анализа:",
        ('Общий период', 'До открытия', 'После открытия'),
        horizontal=True
    )
    if analysis_mode == 'До открытия':
        # Сравниваем "наивные" даты
        df_filtered_by_mode = df_full[df_full['datetime'].dt.tz_localize(None) < EVENT_DATE]
        st.sidebar.success(f"Анализ 'Закрытого' периода (до {EVENT_DATE.strftime('%b %Y')})")
    elif analysis_mode == 'После открытия':
        # Сравниваем "наивные" даты
        df_filtered_by_mode = df_full[df_full['datetime'].dt.tz_localize(None) >= EVENT_DATE]
        st.sidebar.success(f"Анализ 'Открытого' периода (после {EVENT_DATE.strftime('%b %Y')})")
    else:
        df_filtered_by_mode = df_full
else:
    st.sidebar.info("Точка перелома не найдена, доступен только общий анализ.")
    df_filtered_by_mode = df_full
    analysis_mode = 'Общий период'

if df_filtered_by_mode.empty:
    st.warning("Нет данных для выбранного режима. Скрипт остановлен.")
    st.stop()

min_date = df_filtered_by_mode['datetime'].min().date()
max_date = df_filtered_by_mode['datetime'].max().date()

date_range = st.sidebar.date_input(
    "Выберите период",
    value=(min_date, max_date),
    min_value=min_date, max_value=max_date,
    key="global_date_range"
)

# Сравниваем только календарные даты
df = df_filtered_by_mode[
    (df_filtered_by_mode['datetime'].dt.date >= date_range[0]) &  # type: ignore
    (df_filtered_by_mode['datetime'].dt.date <= date_range[1]) # type: ignore
].copy()

# --- 3. Основная часть с вкладками ---
st.title(f"📊 Интерактивная аналитика сообщества '{COMMUNITY}'")
st.markdown(f"**Режим анализа:** `{analysis_mode}`")

tab1, tab2, tab3, tab4 = st.tabs([
    "📈 Обзор Сообщества", 
    "✍️ Анализ Авторов", 
    "🏷️ Анализ Тегов", 
    "🖼️ Анализ Контента"
])

# --- ВКЛАДКА 1: ОБЗОР СООБЩЕСТВА (ИСПРАВЛЕНА) ---
with tab1:
    st.header("Общая статистика за выбранный период")
    
    if df.empty:
        st.warning("Нет данных для отображения в выбранном периоде. Попробуйте изменить фильтры.")
    else:
        # ... KPI блок ...
        total_posts = len(df); total_views = df['views'].sum()
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Всего постов", f"{total_posts:,}")
        col2.metric("Суммарно просмотров", f"{total_views:,}")
        col3.metric("Макс. просмотров", f"{df['views'].max():,}")
        col4.metric("Мин. просмотров", f"{df['views'].min():,}")
        st.markdown("---")
        
        # ### ИЗМЕНЕНИЕ: В `if` теперь сравниваются наивные даты ###
        # Мы можем использовать date_range напрямую, т.к. EVENT_DATE теперь тоже наивная
        start_date_naive = date_range[0] # type: ignore
        end_date_naive = date_range[1] # type: ignore
        
        col_dyn_1, col_dyn_2 = st.columns(2)
        with col_dyn_1:
            st.subheader("Динамика публикаций")
            posts_over_time = df.set_index('datetime').resample('M').size().reset_index(name='Количество постов')
            fig_time_posts = px.line(posts_over_time, x='datetime', y='Количество постов', title="Количество постов по месяцам")
            if analysis_mode == 'Общий период' and EVENT_DATE and start_date_naive <= EVENT_DATE.date() <= end_date_naive:
                fig_time_posts.add_vline(x=EVENT_DATE, line_width=2, line_dash="dash", line_color="red")
            st.plotly_chart(fig_time_posts, use_container_width=True)

        with col_dyn_2:
            st.subheader("Динамика просмотров")
            views_over_time = df.set_index('datetime').resample('M')['views'].sum().reset_index(name='Сумма просмотров')
            fig_time_views = px.area(views_over_time, x='datetime', y='Сумма просмотров', title="Сумма просмотров по месяцам")
            if analysis_mode == 'Общий период' and EVENT_DATE and start_date_naive <= EVENT_DATE.date() <= end_date_naive:
                fig_time_views.add_vline(x=EVENT_DATE, line_width=2, line_dash="dash", line_color="red")
            st.plotly_chart(fig_time_views, use_container_width=True)
        
        if analysis_mode == 'Общий период' and EVENT_DATE:
            st.info(f"💡 Красная линия отмечает **{EVENT_DATE.strftime('%B %Y')}** — дату, автоматически определенную как точка перелома в активности сообщества.")

        
        st.markdown("---")
        st.header("Анализ активности по времени")
        
        col_activity_1, col_activity_2 = st.columns([1, 2]) # Левая колонка уже, правая шире
        
        with col_activity_1:
            st.subheader("По дням недели")
            
            # 1. Готовим данные для графика по дням
            days_order = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
            # Считаем посты и сразу сортируем
            posts_by_day = df['day_of_week_rus'].value_counts().reindex(days_order)
            
            # 2. Создаем bar chart с помощью Plotly для красоты
            fig_days = px.bar(
                posts_by_day,
                x=posts_by_day.index,
                y=posts_by_day.values,
                labels={'x': 'День недели', 'y': 'Количество постов'},
                title="Общее количество постов по дням недели"
            )
            fig_days.update_layout(xaxis={'categoryorder':'array', 'categoryarray':days_order})
            st.plotly_chart(fig_days, use_container_width=True)

        with col_activity_2:
            st.subheader("По часам суток (UTC)")
            
            # 1. Русский порядок дней
            days_order_rus = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
            
            selected_day = st.selectbox(
                "Выберите день для детализации (или все дни)",
                options=["Все дни"] + days_order_rus
            )

            # ### ИЗМЕНЕНИЕ: Исправлена логика усреднения ###
            if selected_day == "Все дни":
                hourly_df = df
                title_hourly = "Среднее количество постов по часам (за все дни)"
                
                # Считаем общее количество постов за каждый час
                posts_by_hour_total = hourly_df['hour_of_day'].value_counts()
                
                # Считаем количество уникальных дней в выборке
                num_days = hourly_df['datetime'].dt.date.nunique()
                
                # Считаем правильное среднее
                posts_by_hour = posts_by_hour_total / num_days if num_days > 0 else posts_by_hour_total
            else:
                hourly_df = df[df['day_of_week_rus'] == selected_day]
                title_hourly = f"Общее количество постов по часам ({selected_day})"
                posts_by_hour = hourly_df['hour_of_day'].value_counts()
            
            # Убедимся, что все часы присутствуют (заполняем нулями)
            posts_by_hour = posts_by_hour.reindex(range(24), fill_value=0).sort_index()

            fig_hourly = px.line(
                posts_by_hour,
                x=posts_by_hour.index,
                y=posts_by_hour.values,
                title=title_hourly,
                labels={'x': 'Час суток', 'y': 'Количество постов'}
            )
            fig_hourly.update_traces(mode='lines+markers')
            fig_hourly.update_layout(yaxis_title="Кол-во постов") # Улучшаем подпись оси
            st.plotly_chart(fig_hourly, use_container_width=True)
            
        st.markdown("---")
        col_top_1, col_top_2 = st.columns(2)
        with col_top_1:
            st.subheader("Топ 10 постов по рейтингу (плюсам)")
            st.dataframe(df.sort_values(by='upvotes', ascending=False).head(10)[['title', 'author_name', 'rating', 'upvotes', 'downvotes', 'views']])
        with col_top_2:
            st.subheader("Топ 10 постов по анти-рейтингу (минусам)")
            st.dataframe(df.sort_values(by='downvotes', ascending=False).head(10)[['title', 'author_name', 'rating', 'upvotes', 'downvotes', 'views']])

# --- ВКЛАДКА 2: АНАЛИЗ АВТОРОВ ---
with tab2:
    st.header("Статистика по авторам")
    if df.empty:
        st.warning("Нет данных для анализа.")
    else:
        col_author_1, col_author_2 = st.columns(2)
        with col_author_1:
            st.subheader("Топ авторов по количеству постов")
            top_authors_posts = df['author_name'].value_counts().head(10)
            st.bar_chart(top_authors_posts)
        with col_author_2:
            st.subheader("Топ авторов по суммарному рейтингу")
            top_authors_rating = df.groupby('author_name')['rating'].sum().sort_values(ascending=False).head(10)
            st.bar_chart(top_authors_rating)
        
        st.markdown("---")
        st.header("Индивидуальная статистика автора")
        author_input = st.text_input("Введите ник или ID автора")
        if author_input:
            try:
                author_id_input = int(author_input)
                author_df = df[df['author_id'] == author_id_input]
            except ValueError:
                author_df = df[df['author_name'].str.lower() == author_input.lower()]
            if not author_df.empty:
                author_name = author_df['author_name'].iloc[0]
                st.subheader(f"Статистика для автора: {author_name}")
                first_post_date = author_df['datetime'].min().strftime('%d-%m-%Y')
                last_post_date = author_df['datetime'].max().strftime('%d-%m-%Y')
                author_col1, author_col2, author_col3 = st.columns(3)
                author_col1.metric("Всего постов", len(author_df))
                author_col2.metric("Первый пост", first_post_date)
                author_col3.metric("Последний пост", last_post_date)
                st.subheader("График постов автора по месяцам")
                author_posts_time = author_df.set_index('datetime').resample('M').size().reset_index(name='Количество постов')
                fig_author_time = px.bar(author_posts_time, x='datetime', y='Количество постов')
                st.plotly_chart(fig_author_time, use_container_width=True)
            else:
                st.warning("Автор не найден в выбранном периоде.")

# --- ВКЛАДКА 3: АНАЛИЗ ТЕГОВ ---
with tab3:
    st.header("Статистика по тегам")

    # Проверяем, есть ли вообще данные для анализа в выбранном периоде
    if df.empty or df['tags'].dropna().empty:
        st.warning("Нет тегов для анализа в выбранном периоде.")
    else:
        # 1. Подготовка данных: "взрываем" (explode) список тегов
        # Теперь каждая строка содержит один пост и один тег из него
        tags_df = df.dropna(subset=['tags']).explode('tags')
        tags_df['tags'] = tags_df['tags'].str.strip()
        tags_df = tags_df[tags_df['tags'] != '']
        
        # 2. Исключаем обязательный "шумовой" тег из дальнейшего анализа
        tags_df = tags_df[tags_df['tags'].str.lower() != 'my little pony']
        
        # 3. Агрегация: считаем метрики для каждого тега
        tag_stats = tags_df.groupby('tags').agg(
            post_count=('story_id', 'count'),
            avg_rating=('rating', 'mean'),
            avg_views=('views', 'mean')
        ).sort_values(by='post_count', ascending=False).reset_index()
        
        # Округляем средние значения для лучшей читаемости
        tag_stats['avg_rating'] = tag_stats['avg_rating'].round(1)
        tag_stats['avg_views'] = tag_stats['avg_views'].round(0).astype(int)

        st.subheader("Топ 30 самых популярных тегов")
        
        top_n = 30
        # Защита от случая, когда тегов меньше 30
        if len(tag_stats) < top_n:
            top_n = len(tag_stats)

        # 4. Визуализация: Горизонтальный Bar Chart
        if top_n > 0:
            top_tags_chart_data = tag_stats.head(top_n).sort_values(by='post_count', ascending=True)
            fig_tags = px.bar(
                top_tags_chart_data,
                x='post_count',
                y='tags',
                orientation='h',
                title=f"Топ {top_n} тегов по количеству постов",
                labels={'post_count': 'Количество постов', 'tags': 'Тег'}
            )
            fig_tags.update_layout(yaxis={'categoryorder':'total ascending'})
            st.plotly_chart(fig_tags, use_container_width=True)

            # 5. Таблица с детальной статистикой
            st.subheader(f"Детальная статистика по Топ {top_n} тегам")
            st.dataframe(tag_stats.head(top_n), use_container_width=True)
        else:
            st.info("После фильтрации не осталось тегов для отображения топа.")
        
        st.markdown("---")
        
        # 6. Анализ конкретного тега
        st.header("Анализ конкретного тега")
        if not tag_stats.empty:
            all_unique_tags = sorted(tag_stats['tags'].unique())
            selected_tags_str = st.multiselect("Выберите один или несколько тегов для анализа", options=all_unique_tags)
            
            if selected_tags_str:
                # Фильтруем исходный DataFrame, чтобы найти посты, содержащие ВСЕ выбранные теги
                tag_search_df = df[df['tags'].apply(lambda tags: all(tag in tags for tag in selected_tags_str if tags))].copy()
                
                st.subheader(f"Статистика для постов с тегом(ами): `{', '.join(selected_tags_str)}`")
                
                if not tag_search_df.empty:
                    st.metric("Найдено постов", len(tag_search_df))
                    
                    # Ищем лучший и худший пост по РЕЙТИНГУ
                    best_post = tag_search_df.loc[tag_search_df['rating'].idxmax()]
                    worst_post = tag_search_df.loc[tag_search_df['rating'].idxmin()]
                    
                    col_tag1, col_tag2 = st.columns(2)
                    with col_tag1:
                        st.write("**🏆 Лучший пост по рейтингу**")
                        st.write(f"_{best_post['title']}_")
                        st.write(
                            f"Автор: **{best_post['author_name']}** | "
                            f"Рейтинг: **{best_post['rating']}** "
                            f"(👍{best_post['upvotes']} / 👎{best_post['downvotes']})"
                        )
                        st.write(f"Просмотры: {best_post['views']:,}")
                        st.write(f"[Ссылка на пост]({best_post['url']})")
                    
                    with col_tag2:
                        st.write("**📉 Худший пост по рейтингу**")
                        st.write(f"_{worst_post['title']}_")
                        st.write(
                            f"Автор: **{worst_post['author_name']}** | "
                            f"Рейтинг: **{worst_post['rating']}** "
                            f"(👍{worst_post['upvotes']} / 👎{worst_post['downvotes']})"
                        )
                        st.write(f"Просмотры: {worst_post['views']:,}")
                        st.write(f"[Ссылка на пост]({worst_post['url']})")
                else:
                    st.warning("Посты с таким сочетанием тегов не найдены.")
# --- ВКЛАДКА 4: АНАЛИЗ КОНТЕНТА ---
with tab4:
    st.header("Анализ эффективности типов контента")

    if df.empty:
        st.warning("Нет данных для анализа.")
    else:
        # --- Блок с общей статистикой (остается без изменений) ---
        has_links_count = df['has_external_links'].sum()
        has_video_count = df['has_video'].sum()
        has_gif_count = df['has_gif'].sum()
        multi_media_count = df[df['media_count'] >= 2].shape[0]
        
        content_col1, content_col2, content_col3, content_col4 = st.columns(4)
        content_col1.metric("С внешними ссылками", f"{has_links_count:,}")
        content_col2.metric("С видео", f"{has_video_count:,}")
        content_col3.metric("С гифками", f"{has_gif_count:,}")
        content_col4.metric("С >1 медиа", f"{multi_media_count:,}")
        
        st.markdown("---")
        
        # ### ИЗМЕНЕНИЕ: Заменяем box plots на bar charts со средними значениями ###
        st.subheader("Сравнение среднего рейтинга и просмотров")
        
        # 1. Создаем категории для анализа
        df_content = df.copy()
        df_content['content_type'] = 'Текст/Картинки'
        df_content.loc[df_content['has_gif'] == 1, 'content_type'] = 'С гифкой'
        df_content.loc[df_content['has_video'] == 1, 'content_type'] = 'С видео'

        # 2. Агрегируем данные
        content_stats = df_content.groupby('content_type').agg(
            post_count=('story_id', 'count'),
            avg_rating=('rating', 'mean'),
            median_rating=('rating', 'median'),
            avg_views=('views', 'mean'),
            median_views=('views', 'median')
        ).reset_index()

        # 3. Визуализируем
        col_chart1, col_chart2 = st.columns(2)

        with col_chart1:
            st.write("**Средний рейтинг по типам контента**")
            fig_rating_bar = px.bar(
                content_stats,
                x='content_type',
                y='avg_rating',
                color='content_type',
                text_auto='.1f', # type: ignore
                title="Средний рейтинг",
                labels={'content_type': 'Тип контента', 'avg_rating': 'Средний рейтинг'}
            )
            st.plotly_chart(fig_rating_bar, use_container_width=True)

        with col_chart2:
            st.write("**Среднее количество просмотров по типам контента**")
            fig_views_bar = px.bar(
                content_stats,
                x='content_type',
                y='avg_views',
                color='content_type',
                text_auto=True, # Показываем значение на столбце
                title="Средние просмотры",
                labels={'content_type': 'Тип контента', 'avg_views': 'Средние просмотры'}
            )
            st.plotly_chart(fig_views_bar, use_container_width=True)

        # 4. Показываем таблицу с точными данными
        st.subheader("Детальная статистика по типам контента")
        st.dataframe(content_stats.sort_values(by='avg_rating', ascending=False), use_container_width=True)
        st.info("💡 **Среднее (mean)** показывает общую тенденцию, но может быть искажено выбросами (очень популярными постами). **Медиана (median)** показывает значение 'типичного' поста и более устойчива к выбросам.")