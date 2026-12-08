import json
import csv

def save_books_to_json(
        books: list[dict],
        filename:str
) -> None:
    with open(filename, "w", encoding="utf-8") as file:
        json.dump(
            books,
            file,
            ensure_ascii=False,
            indent=2,
        )

def save_books_to_csv(
        books: list[dict],
        filename:str
) -> None:

    if not books:
        return

    filenames = list(books[0].keys())

    with open(
        filename,
        "w",
        encoding="utf-8",
        newline="",
    ) as file:
        writer = csv.DictWriter(file, fieldnames=filenames)
        writer.writeheader()
        writer.writerows(books)