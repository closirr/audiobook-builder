#!/usr/bin/env python3
"""
Audiobook Builder - генерирует аудиофайлы для каждой главы книги из EPUB.
"""

import argparse
import asyncio
import sys
import json
import time
from pathlib import Path
from bs4 import BeautifulSoup
import warnings
from bs4 import XMLParsedAsHTMLWarning

import edge_tts
import ebooklib
from ebooklib import epub

# Подавляем предупреждение о парсинге XML как HTML
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)


def load_config(config_path: str = "config.json") -> dict:
    """
    Загружает конфигурацию из JSON файла.
    
    Args:
        config_path: Путь к файлу конфигурации
    
    Returns:
        dict: Словарь с настройками
    """
    default_config = {
        "voice": "ru-RU-DmitryNeural",
        "rate": "+5%",
        "max_part_length": 18000,
        "start_from_chapter": 1,
        "parallelize_chapter_parts": True,
        "max_parallel_parts": 5,
        "parallelize_chapters": False,
        "max_parallel_chapters": 3
    }
    
    config_file = Path(config_path)
    if not config_file.exists():
        print(f"⚠️ Файл конфигурации {config_path} не найден, используются настройки по умолчанию")
        return default_config
    
    try:
        with open(config_file, 'r', encoding='utf-8') as f:
            user_config = json.load(f)
        
        # Объединяем с настройками по умолчанию
        config = {**default_config, **user_config}
        return config
    except json.JSONDecodeError as e:
        print(f"❌ Ошибка парсинга конфигурации {config_path}: {e}")
        print(f"   Используются настройки по умолчанию")
        return default_config
    except Exception as e:
        print(f"❌ Ошибка загрузки конфигурации {config_path}: {e}")
        print(f"   Используются настройки по умолчанию")
        return default_config


class ProgressBar:
    """Класс для отображения прогресс-бара в консоли."""
    
    def __init__(self, total: int, width: int = 30, desc: str = ""):
        """
        Args:
            total: Общее количество элементов
            width: Ширина прогресс-бара в символах
            desc: Описание процесса
        """
        self.total = total
        self.width = width
        self.desc = desc
        self.start_time = None
        self.current = 0
    
    def start(self):
        """Запускает отсчет времени."""
        self.start_time = time.time()
        self.current = 0
    
    def update(self, value: int = 1):
        """Обновляет прогресс."""
        self.current = min(self.current + value, self.total)
        self._display()
    
    def _display(self):
        """Отображает прогресс-бар."""
        if self.start_time is None:
            return
        
        elapsed = time.time() - self.start_time
        percent = (self.current / self.total * 100) if self.total > 0 else 0
        
        # Вычисляем оставшееся время
        if self.current > 0:
            avg_time_per_item = elapsed / self.current
            remaining = avg_time_per_item * (self.total - self.current)
            eta_str = f"ETA: {self._format_time(remaining)}"
        else:
            eta_str = "ETA: вычисляется..."
        
        # Вычисляем скорость
        if elapsed > 0:
            speed = self.current / elapsed
            speed_str = f"{speed:.1f}/с"
        else:
            speed_str = "..."
        
        # Рисуем прогресс-бар
        filled = int(self.width * self.current / self.total) if self.total > 0 else 0
        bar = "█" * filled + "░" * (self.width - filled)
        
        # Формируем строку
        status = f"\r{self.desc} [{bar}] {percent:5.1f}% ({self.current}/{self.total}) | {speed_str} | {eta_str}"
        print(status, end="", flush=True)
    
    def finish(self):
        """Завершает отображение прогресс-бара."""
        elapsed = time.time() - self.start_time if self.start_time else 0
        total_time = self._format_time(elapsed)
        print(f"\r{self.desc} [{'█' * self.width}] 100.0% ({self.total}/{self.total}) | Завершено за {total_time}    ")
    
    def _format_time(self, seconds: float) -> str:
        """Форматирует время в удобочитаемый формат."""
        if seconds < 60:
            return f"{int(seconds)}с"
        elif seconds < 3600:
            mins = int(seconds // 60)
            secs = int(seconds % 60)
            return f"{mins}м {secs}с"
        else:
            hours = int(seconds // 3600)
            mins = int((seconds % 3600) // 60)
            return f"{hours}ч {mins}м"


def parse_epub(epub_path: str):
    """
    Парсит EPUB файл и извлекает главы.
    
    Returns:
        list: [(номер_главы, название_главы, текст_главы), ...]
    """
    try:
        book = epub.read_epub(epub_path)
        chapters = []
        
        # Получаем название книги
        book_title = book.get_metadata('DC', 'title')
        book_name = book_title[0][0] if book_title else Path(epub_path).stem
        
        # Используем spine для правильного порядка глав
        spine_items = []
        for spine_item in book.spine:
            # spine содержит кортежи (item_id, 'linear'/'no')
            item_id = spine_item[0] if isinstance(spine_item, tuple) else spine_item
            item = book.get_item_with_id(item_id)
            
            if item and item.get_type() == ebooklib.ITEM_DOCUMENT:
                # Пропускаем навигацию и обложку
                item_name = item.get_name().lower()
                if 'nav' in item_name or 'cover' in item_name:
                    continue
                # Пропускаем не-HTML файлы
                if not item.get_name().endswith(('.html', '.xhtml')):
                    continue
                spine_items.append(item)
        
        # Если spine пустой, используем старый метод
        if not spine_items:
            items = list(book.get_items_of_type(ebooklib.ITEM_DOCUMENT))
            chapter_items = []
            for item in items:
                if 'nav' in item.get_name().lower() or 'cover' in item.get_name().lower():
                    continue
                if not item.get_name().endswith(('.html', '.xhtml')):
                    continue
                chapter_items.append(item)
            chapter_items.sort(key=lambda x: x.get_name())
            spine_items = chapter_items
        
        for i, item in enumerate(spine_items, 1):
            # Получаем содержимое
            content = item.get_content().decode('utf-8')
            file_name = item.get_name()
            
            # Парсим XHTML/XML
            soup = BeautifulSoup(content, 'xml')
            
            # Извлекаем название из заголовка или имени файла
            title_tag = soup.find(['h1', 'h2', 'h3'])
            if title_tag:
                chapter_title = title_tag.get_text().strip()
            else:
                chapter_title = f"Глава {i}"
            
            # Извлекаем весь текст без HTML тегов
            text = soup.get_text(separator=' ', strip=True)
            
            # Очищаем от лишних пробелов
            text = ' '.join(text.split())
            
            if text:
                # Добавляем информацию о файле для отладки
                chapters.append((i, chapter_title, text, file_name))
        
        return book_name, chapters
        
    except Exception as e:
        print(f"❌ Ошибка парсинга EPUB: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


def split_text_into_parts(text: str, max_length: int = 18000) -> list[str]:
    """
    Разбивает текст на части не длиннее max_length символов.
    Разбивает по предложениям, чтобы не обрывать текст посередине.
    
    Args:
        text: Текст для разбиения
        max_length: Максимальная длина части (по умолчанию 18,000)
    
    Returns:
        list: Список частей текста
    """
    if len(text) <= max_length:
        return [text]
    
    import re
    
    # Разбиваем по предложениям (точка, восклицательный знак, вопросительный знак)
    # Используем регулярное выражение для более точного разбиения
    sentence_endings = re.compile(r'([.!?]+\s+)')
    sentences = sentence_endings.split(text)
    
    # Объединяем разделители с предложениями
    parts = []
    i = 0
    while i < len(sentences):
        if i + 1 < len(sentences) and re.match(r'^[.!?]+\s+$', sentences[i + 1]):
            # Есть разделитель после предложения
            sentence = sentences[i] + sentences[i + 1]
            i += 2
        else:
            sentence = sentences[i]
            i += 1
        
        if sentence.strip():
            parts.append(sentence)
    
    # Если не удалось разбить по предложениям, разбиваем по абзацам
    if not parts:
        parts = text.split('\n\n')
        if not parts:
            parts = text.split('\n')
    
    # Формируем финальные части
    result_parts = []
    current_part = ""
    
    for sentence in parts:
        sentence = sentence.strip()
        if not sentence:
            continue
        
        # Если одно предложение длиннее max_length, разбиваем его по словам
        if len(sentence) > max_length:
            # Сохраняем текущую часть если есть
            if current_part:
                result_parts.append(current_part.strip())
                current_part = ""
            
            # Разбиваем длинное предложение по словам
            words = sentence.split()
            for word in words:
                if len(current_part) + len(word) + 1 > max_length:
                    if current_part:
                        result_parts.append(current_part.strip())
                        current_part = word
                    else:
                        # Слово слишком длинное, добавляем как есть
                        result_parts.append(word)
                else:
                    current_part += (" " + word if current_part else word)
        else:
            # Проверяем, поместится ли предложение в текущую часть
            if len(current_part) + len(sentence) + 2 > max_length:
                if current_part:
                    result_parts.append(current_part.strip())
                    current_part = sentence
                else:
                    result_parts.append(sentence)
            else:
                current_part += (" " + sentence if current_part else sentence)
    
    # Добавляем последнюю часть
    if current_part.strip():
        result_parts.append(current_part.strip())
    
    return result_parts


async def generate_part_audio(part_text: str, part_file: Path, part_num: int, total_parts: int, voice: str, rate: str):
    """
    Генерирует аудио для одной части главы с визуализацией прогресса.
    
    Args:
        part_text: Текст части
        part_file: Путь к файлу для сохранения
        part_num: Номер части
        total_parts: Всего частей
        voice: Голос TTS
        rate: Скорость речи
    """
    try:
        desc = f"         Часть {part_num}/{total_parts} ({len(part_text):,} символов)"
        print(f"{desc}...")
        
        start_time = time.time()
        
        # Оценка времени на основе длины текста
        # Примерно 150 символов = 1 секунда аудио, скорость генерации ~0.3x реального времени
        estimated_audio_duration = len(part_text) / 150
        estimated_gen_time = max(estimated_audio_duration * 0.3, 1.0)  # минимум 1 секунда
        
        # Создаем прогресс-бар
        progress_bar = ProgressBar(
            total=int(estimated_gen_time * 10),  # 10 обновлений в секунду
            width=25,
            desc="            "
        )
        progress_bar.start()
        
        # Запускаем генерацию
        communicate = edge_tts.Communicate(text=part_text, voice=voice, rate=rate)
        
        async def save_audio():
            await communicate.save(str(part_file))
        
        async def update_progress():
            update_interval = 0.1
            while True:
                await asyncio.sleep(update_interval)
                elapsed = time.time() - start_time
                current_step = int(elapsed * 10)
                if current_step < progress_bar.total:
                    progress_bar.update(max(0, current_step - progress_bar.current))
                # Проверяем завершение через небольшую задержку
                if elapsed >= estimated_gen_time * 0.95:
                    break
        
        # Запускаем оба процесса
        save_task = asyncio.create_task(save_audio())
        progress_task = asyncio.create_task(update_progress())
        
        await save_task
        progress_task.cancel()
        
        # Завершаем прогресс-бар
        elapsed = time.time() - start_time
        progress_bar.total = max(progress_bar.total, int(elapsed * 10))
        progress_bar.current = progress_bar.total
        progress_bar.finish()
        
        file_size = part_file.stat().st_size
        elapsed_str = progress_bar._format_time(elapsed)
        print(f"            ✅ Сохранено: {file_size:,} байт | Время: {elapsed_str}")
        
    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"\n         ❌ Ошибка генерации части {part_num}: {e}")
        raise


async def generate_chapter_audio(text: str, output_path: str, voice: str = "ru-RU-DmitryNeural", rate: str = "+5%", max_part_length: int = 18000, parallelize_parts: bool = True, max_parallel_parts: int = 5):
    """
    Генерирует аудиофайл для главы. Если глава слишком длинная, разбивает на части.
    
    Args:
        text: Текст главы
        output_path: Путь для сохранения MP3 (базовое имя, без номера части)
        voice: Голос TTS
        rate: Скорость речи
        max_part_length: Максимальная длина части в символах
        parallelize_parts: Включить параллельную генерацию частей
        max_parallel_parts: Максимальное количество параллельных частей
    """
    try:
        if not text.strip():
            print(f"⚠️ Пропущена пустая глава: {output_path}")
            return
        
        # Разбиваем текст на части если нужно
        parts = split_text_into_parts(text, max_part_length)
        
        if len(parts) == 1:
            # Глава короткая, генерируем один файл
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            
            print(f"   Генерация: {out.name} ({len(text):,} символов)...")
            
            start_time = time.time()
            estimated_audio_duration = len(text) / 150
            estimated_gen_time = max(estimated_audio_duration * 0.3, 1.0)
            
            progress_bar = ProgressBar(
                total=int(estimated_gen_time * 10),
                width=25,
                desc="      Прогресс"
            )
            progress_bar.start()
            
            communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
            
            async def save_with_progress():
                await communicate.save(str(out))
            
            async def update_progress():
                update_interval = 0.1
                while True:
                    await asyncio.sleep(update_interval)
                    elapsed = time.time() - start_time
                    current_step = int(elapsed * 10)
                    if current_step < progress_bar.total:
                        progress_bar.update(max(0, current_step - progress_bar.current))
                    if elapsed >= estimated_gen_time * 0.95:
                        break
            
            save_task = asyncio.create_task(save_with_progress())
            progress_task = asyncio.create_task(update_progress())
            
            await save_task
            progress_task.cancel()
            
            elapsed = time.time() - start_time
            progress_bar.total = max(progress_bar.total, int(elapsed * 10))
            progress_bar.current = progress_bar.total
            progress_bar.finish()
            
            file_size = out.stat().st_size
            elapsed_str = progress_bar._format_time(elapsed)
            print(f"      ✅ Сохранено: {file_size:,} байт | Время: {elapsed_str}")
        else:
            # Глава длинная, разбиваем на части
            base_path = Path(output_path)
            base_name = base_path.stem
            base_dir = base_path.parent
            base_dir.mkdir(parents=True, exist_ok=True)
            
            print(f"   Глава разбита на {len(parts)} частей (максимум {max_part_length:,} символов на часть)")
            
            if parallelize_parts and len(parts) > 1:
                # Параллельная генерация частей
                semaphore = asyncio.Semaphore(max_parallel_parts)
                
                async def generate_with_semaphore(part_num, part_text):
                    async with semaphore:
                        part_file = base_dir / f"{base_name}_part{part_num}.mp3"
                        await generate_part_audio(part_text, part_file, part_num, len(parts), voice, rate)
                
                # Создаем задачи для всех частей
                tasks = [
                    generate_with_semaphore(part_num, part_text)
                    for part_num, part_text in enumerate(parts, 1)
                ]
                
                # Ждем завершения всех задач
                await asyncio.gather(*tasks)
            else:
                # Последовательная генерация частей
                for part_num, part_text in enumerate(parts, 1):
                    part_file = base_dir / f"{base_name}_part{part_num}.mp3"
                    await generate_part_audio(part_text, part_file, part_num, len(parts), voice, rate)
        
    except Exception as e:
        print(f"❌ Ошибка генерации аудио: {e}")
        import traceback
        traceback.print_exc()


async def process_audiobook(epub_path: str, config: dict):
    """
    Обрабатывает EPUB книгу и генерирует аудиофайлы для каждой главы.
    
    Args:
        epub_path: Путь к EPUB файлу
        config: Словарь с настройками из конфига
    """
    print(f"📚 Обработка книги: {epub_path}")
    
    # Парсим EPUB
    book_name, chapters = parse_epub(epub_path)
    
    if not chapters:
        print("❌ Не найдено глав в книге")
        return
    
    # Получаем настройки из конфига
    start_from_chapter = config.get("start_from_chapter", 1)
    voice = config.get("voice", "ru-RU-DmitryNeural")
    rate = config.get("rate", "+5%")
    max_part_length = config.get("max_part_length", 18000)
    parallelize_parts = config.get("parallelize_chapter_parts", True)
    max_parallel_parts = config.get("max_parallel_parts", 5)
    
    # Фильтруем главы, начиная с указанного номера
    total_chapters = len(chapters)
    if start_from_chapter > 1:
        filtered_chapters = [ch for ch in chapters if ch[0] >= start_from_chapter]
        if not filtered_chapters:
            print(f"❌ Главы с номером {start_from_chapter} и выше не найдены")
            return
        print(f"✅ Всего глав в книге: {total_chapters}, начиная с главы {start_from_chapter}: {len(filtered_chapters)}")
        chapters = filtered_chapters
    else:
        print(f"✅ Найдено глав: {len(chapters)}")
    
    print(f"📖 Название книги: {book_name}\n")
    
    # Создаем папку для результатов
    output_dir = Path("output") / book_name
    output_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"🎙️ Генерация аудио с голосом {voice} ({rate} скорость)...")
    if parallelize_parts:
        print(f"   Параллелизация частей глав: включена (макс. {max_parallel_parts} одновременно)\n")
    else:
        print(f"   Параллелизация частей глав: выключена\n")
    
    if start_from_chapter > 1:
        print(f"⏩ Пропускаем главы до {start_from_chapter}, начинаем с главы {start_from_chapter}\n")
    
    # Генерируем аудио для каждой главы (последовательно)
    for chapter_data in chapters:
        chapter_num = chapter_data[0]
        chapter_title = chapter_data[1]
        chapter_text = chapter_data[2]
        file_name = chapter_data[3] if len(chapter_data) > 3 else "unknown"
        
        output_file = output_dir / f"chapter_{chapter_num:02d}.mp3"
        
        print(f"Глава {chapter_num}: {chapter_title}")
        print(f"   Исходный файл: {file_name}")
        await generate_chapter_audio(
            text=chapter_text,
            output_path=str(output_file),
            voice=voice,
            rate=rate,
            max_part_length=max_part_length,
            parallelize_parts=parallelize_parts,
            max_parallel_parts=max_parallel_parts
        )
        print()  # Пустая строка между главами
    
    print(f"\n✅ Готово! Аудиофайлы сохранены в: {output_dir.resolve()}")


def find_epub_in_input():
    """Находит первый EPUB файл в папке input/."""
    input_dir = Path("input")
    if not input_dir.exists():
        print("❌ Папка input/ не найдена")
        return None
    
    epub_files = list(input_dir.glob("*.epub"))
    if not epub_files:
        print("❌ Не найдено EPUB файлов в папке input/")
        return None
    
    return str(epub_files[0])


async def main_async():
    """Основная асинхронная функция."""
    parser = argparse.ArgumentParser(
        description="Генератор аудиокниг из EPUB файлов",
        formatter_class=argparse.RawTextHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  python audiobook_builder.py --list-chapters  # показать список глав\n"
            "  python audiobook_builder.py input/my_book.epub\n"
            "  python audiobook_builder.py  # автоматически найдет EPUB в input/\n"
            "  python audiobook_builder.py --start-from 4  # начать с 4-й главы\n"
        ),
    )
    
    parser.add_argument(
        "epub_path",
        nargs="?",
        help="Путь к EPUB файлу (если не указан, ищет в input/)"
    )
    
    parser.add_argument(
        "--start-from",
        type=int,
        default=1,
        help="Номер главы, с которой начинать генерацию (по умолчанию: 1)"
    )
    
    parser.add_argument(
        "--list-chapters",
        action="store_true",
        help="Показать список всех глав в книге и выйти"
    )
    
    args = parser.parse_args()
    
    # Загружаем конфигурацию
    config = load_config()
    
    # Определяем путь к EPUB
    if args.epub_path:
        epub_path = args.epub_path
    else:
        epub_path = find_epub_in_input()
        if not epub_path:
            sys.exit(1)
    
    # Проверяем существование файла
    if not Path(epub_path).exists():
        print(f"❌ Файл не найден: {epub_path}")
        sys.exit(1)
    
    # Если запрошен список глав, показываем и выходим
    if args.list_chapters:
        book_name, chapters = parse_epub(epub_path)
        print(f"📚 Книга: {book_name}")
        print(f"✅ Всего глав: {len(chapters)}\n")
        print("Список глав:")
        for chapter_data in chapters:
            chapter_num = chapter_data[0]
            chapter_title = chapter_data[1]
            chapter_text = chapter_data[2]
            file_name = chapter_data[3] if len(chapter_data) > 3 else "unknown"
            print(f"  {chapter_num:2d}. {chapter_title} ({len(chapter_text):,} символов) [{file_name}]")
        return
    
    # Если указан start-from в командной строке, переопределяем значение из конфига
    if args.start_from != 1:
        config["start_from_chapter"] = args.start_from
    
    # Проверяем валидность номера начальной главы
    start_from_chapter = config.get("start_from_chapter", 1)
    if start_from_chapter < 1:
        print(f"❌ Номер начальной главы должен быть >= 1, получено: {start_from_chapter}")
        sys.exit(1)
    
    # Обрабатываем книгу
    await process_audiobook(epub_path, config)


def main():
    """Точка входа."""
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
