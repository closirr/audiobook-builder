#!/usr/bin/env python3
"""
Создает тестовую EPUB книгу для тестирования audiobook builder.
"""

import ebooklib
from ebooklib import epub
from pathlib import Path

# Читаем sample.txt для использования в главах
sample_text = """Жопа орла дымилась.

Запах опаленных перьев прекрасно сочетался с неумелым, но столь искренним матом какого-то полуголого тощего хренососа с чучелом дымящегося орла на макушке.

— Ну⁈ Ну⁈ НУ⁈ Ты пронзил эту суку⁈ Пронзил его⁈

— Да все уже, все! Иглы Роббура держат надежно, амиго! Глянь, как распахало его руку!

— Глянь как распахало жопу моего орла! Дерьмо! Если бы он чуть не промахнулся…

— Зря мы назвали его чупандо бастардо. Зря! Пусть бы бежал дальше голожопый…

— А нож? Теперь у меня такой нож… И револьвер!

— А кровь? Ты видишь, сколько на нем крови? А ведь это не его кровь! И нож был весь в крови… Зря ты назвал его макако суджу! Теперь Рами сдох!

— Ну…

— И Бонита сдохла! Он ей шею свернул! А я даже не понял, как!

— Колючки хорошо воткнул?"""

def create_test_book():
    """Создает тестовую EPUB книгу с несколькими главами."""
    
    # Создаем книгу
    book = epub.EpubBook()
    
    # Метаданные
    book.set_identifier('test_book_001')
    book.set_title('Тестовая книга')
    book.set_language('ru')
    book.add_author('Тестовый автор')
    
    # Главы
    chapters = [
        ("Глава 1: Начало", sample_text[:len(sample_text)//3]),
        ("Глава 2: Развитие", sample_text[len(sample_text)//3:2*len(sample_text)//3]),
        ("Глава 3: Заключение", sample_text[2*len(sample_text)//3:]),
        ("Глава 4: Эпилог", sample_text)  # Полный текст для разнообразия
    ]
    
    chapter_list = []
    
    for i, (title, content) in enumerate(chapters, 1):
        # Создаем главу
        chapter = epub.EpubHtml(
            title=title,
            file_name=f'chapter_{i:02d}.xhtml',
            lang='ru'
        )
        
        chapter.content = f'<h1>{title}</h1><p>{content.replace(chr(10), "</p><p>")}</p>'
        
        book.add_item(chapter)
        chapter_list.append(chapter)
    
    # Создаем оглавление
    book.toc = tuple(chapter_list)
    
    # Добавляем навигацию
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    
    # Устанавливаем порядок глав
    book.spine = ['nav'] + chapter_list
    
    # Сохраняем
    output_dir = Path('input')
    output_dir.mkdir(exist_ok=True)
    
    output_path = output_dir / 'test_book.epub'
    epub.write_epub(str(output_path), book)
    
    print(f"✅ Создана тестовая книга: {output_path.resolve()}")
    print(f"   Глав: {len(chapters)}")
    print(f"   Размер: {output_path.stat().st_size:,} байт")
    
    return str(output_path)


if __name__ == "__main__":
    create_test_book()



