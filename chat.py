"""Терминальный чат с локальной моделью."""

import argparse
import sqlite3

import shop
from agent import Session, render
from model import MODEL


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="shop.db", help="файл магазина или :memory:")
    parser.add_argument("--model", default=MODEL)
    args = parser.parse_args()
    db = shop.connect(args.db)
    session = Session(db, model=args.model)
    print("Поддержка магазина. /reset — новый диалог, /exit — выход.")
    try:
        while True:
            text = input("Вы > ").strip()
            if text == "/exit":
                break
            if not text:
                continue
            try:
                print("Магазин >", render(session.turn(text)))
            except (OSError, ValueError, KeyError):
                print("Не удалось получить ответ модели. Проверьте Ollama и имя модели.")
            except sqlite3.Error:
                print("Ошибка базы. Проверьте статус заказа перед повтором.")
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        db.close()


if __name__ == "__main__":
    main()
